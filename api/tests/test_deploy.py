"""Static tests of the production files (deploy/): the merged compose of both targets, the relays, Caddy and the scripts"""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest
from helpers import REPOSITORY
from mcplain.config import ALLOWED_HOSTS

from mcplain_api.ai_client import API_URL
from mcplain_api.facteur import FacteurSettings
from mcplain_api.launcher import atelier_options

DEPLOY = REPOSITORY / "deploy"
TARGETS: dict[str, str] = {"rehearsal": "essai.mcplain.dev", "production": "mcplain.dev"}
OVERLAY = "compose.yaml:deploy/compose.prod.yaml"
SMTP_HOST = "smtp.tem.scaleway.com"
QUAD9 = "resolver 9.9.9.9 149.112.112.112 valid=300s ipv6=off;"
CADDY_IMAGE = "caddy:2.11.9-alpine@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0"
NGINX_IMAGE = "nginx:1.30.9-alpine-slim@sha256:2192246648c6f5e77d39051cc572201eca0eb006a4bad0347eeab4768415b682"
GENERATED_SECRETS: tuple[str, ...] = (
    "POSTGRES_PASSWORD",
    "BETTER_AUTH_SECRET",
    "MCPLAIN_ALTCHA_HMAC_KEY",
    "MCPLAIN_APP_DB_PASSWORD",
    "MCPLAIN_GUICHET_DB_PASSWORD",
    "MCPLAIN_FACTEUR_DB_PASSWORD",
    "MCPLAIN_UMAMI_DB_PASSWORD",
    "MCPLAIN_UMAMI_APP_SECRET",
    "MCPLAIN_UMAMI_TWO_FACTOR_KEY",
)
HAND_SECRETS: tuple[str, ...] = ("MCPLAIN_SMTP_USER", "MCPLAIN_SMTP_PASSWORD", "MCPLAIN_ANTHROPIC_API_KEY", "GITHUB_TOKEN")
SECRET_READERS: dict[str, set[str]] = {
    "BETTER_AUTH_SECRET": {"guichet"},
    "MCPLAIN_ALTCHA_HMAC_KEY": {"api"},
    "MCPLAIN_SMTP_PASSWORD": {"facteur"},
    "MCPLAIN_ANTHROPIC_API_KEY": {"redacteur"},
    "GITHUB_TOKEN": {"dispatcher"},
    "MCPLAIN_GUICHET_DB_PASSWORD": {"guichet", "migrate"},
    "MCPLAIN_FACTEUR_DB_PASSWORD": {"facteur", "migrate"},
    "MCPLAIN_APP_DB_PASSWORD": {"api", "dispatcher", "redacteur", "migrate"},
    "POSTGRES_PASSWORD": {"postgres", "migrate"},
    "MCPLAIN_UMAMI_DB_PASSWORD": {"umami", "migrate"},
    "MCPLAIN_UMAMI_APP_SECRET": {"umami"},
    "MCPLAIN_UMAMI_TWO_FACTOR_KEY": {"umami"},
}
WAY_OUT: dict[str, str] = {"caddy": "edge", "egress-fetch": "outbound", "egress-ai": "outbound", "egress-mail": "outbound"}
DASHBOARD_NETWORKS: dict[str, str] = {"umami": "umami_admin", "mailpit": "mailpit_admin"}
INTERNAL_NETWORKS: frozenset[str] = frozenset(
    {"front", "back", "umami_db", "umami_web", "caddy_web", "egress_fetch", "egress_ai", "egress_mail"}
)


def fake_value(name: str) -> str:
    """Return a test-only value, unique to one variable, so that it can be found in the merged configuration"""

    return f"test-only-{name.lower().replace('_', '-')}-0123456789abcdef"


def env_lines(target: str) -> list[str]:
    """Return the lines of the model of one target"""

    return (DEPLOY / "env" / f"{target}.env.example").read_text(encoding="utf-8").splitlines()


def env_model(target: str) -> dict[str, str]:
    """Return the settings of the model of one target, comments left out"""

    pairs = [line.split("=", 1) for line in env_lines(target) if line and not line.startswith("#")]
    return {key: value for key, value in pairs}


def merged(target: str, tmp_path: Path, extra: dict[str, str] | None = None) -> dict[str, Any]:
    """Return the configuration docker compose builds for one target, with test-only secrets in place of the real ones"""

    if shutil.which("docker") is None:
        pytest.skip("the docker command is needed to merge the compose files")
    values = env_model(target)
    values["DOCKER_GID"] = "999"
    for name in (*GENERATED_SECRETS, *HAND_SECRETS):
        values[name] = fake_value(name)
    if extra is not None:
        values.update(extra)
    env_file = tmp_path / f"{target}.env"
    env_file.write_text("".join(f"{key}={value}\n" for key, value in values.items()), encoding="utf-8")
    done = subprocess.run(
        ["docker", "compose", "--project-directory", str(REPOSITORY), "--env-file", str(env_file), "config", "--format", "json"],
        env={"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", "/tmp")},
        cwd=REPOSITORY,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.fixture(scope="module", params=sorted(TARGETS))
def target(request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory) -> tuple[str, dict[str, Any]]:
    """Return the name of a target and its merged configuration"""

    return request.param, merged(request.param, tmp_path_factory.mktemp(request.param))


def services(config: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Return the services of a merged configuration"""

    return config["services"]


def test_each_target_has_its_services(target: tuple[str, dict[str, Any]]) -> None:
    """Rehearsal: Mailpit and no mail relay; production: the mail relay and no Mailpit; Caddy and two relays in both"""

    name, config = target
    present = set(services(config))
    assert {"caddy", "egress-fetch", "egress-ai", "web", "api", "guichet", "dispatcher", "redacteur", "facteur"} <= present
    if name == "rehearsal":
        assert "mailpit" in present and "egress-mail" not in present
    else:
        assert "egress-mail" in present and "mailpit" not in present


def test_only_caddy_publishes_ports_and_only_80_and_443(target: tuple[str, dict[str, Any]]) -> None:
    """Caddy publishes 80 and 443 over TCP; the dashboards of Umami and Mailpit stay on 127.0.0.1; nothing else is published"""

    _, config = target
    for name, service in services(config).items():
        ports = service.get("ports", [])
        if name == "caddy":
            assert sorted((port["target"], port["published"], port.get("protocol", "tcp")) for port in ports) == [
                (80, "80", "tcp"),
                (443, "443", "tcp"),
            ]
        elif name in DASHBOARD_NETWORKS:
            assert ports and all(port.get("host_ip") == "127.0.0.1" for port in ports), name
        else:
            assert ports == [], name


def test_each_secret_reaches_its_services_only(target: tuple[str, dict[str, Any]]) -> None:
    """The Anthropic key reaches the writer only, the SMTP password the postman only, and so on for every secret"""

    _, config = target
    for secret, readers in SECRET_READERS.items():
        found = {
            name
            for name, service in services(config).items()
            if any(fake_value(secret) in str(value) for value in (service.get("environment") or {}).values())
        }
        assert found == readers, secret


def test_the_docker_socket_stays_in_the_dispatcher(target: tuple[str, dict[str, Any]]) -> None:
    """Only the dispatcher mounts the Docker socket; Caddy and the relays mount their read-only configuration only"""

    _, config = target
    holders = {
        name
        for name, service in services(config).items()
        for volume in service.get("volumes", [])
        if "docker.sock" in str(volume.get("source"))
    }
    assert holders == {"dispatcher"}
    for name in ("caddy", "egress-fetch", "egress-ai", "egress-mail"):
        for volume in services(config).get(name, {}).get("volumes", []):
            assert volume["type"] == "volume" or volume.get("read_only") is True, name


def test_only_the_relays_caddy_and_the_dashboards_have_a_way_out(target: tuple[str, dict[str, Any]]) -> None:
    """front, back, umami_web and the relay networks are internal; only Caddy, the relays and the two dashboards are elsewhere"""

    _, config = target
    networks = config["networks"]
    for name in INTERNAL_NETWORKS:
        assert networks[name].get("internal") is True, name
    allowed = {**WAY_OUT, **DASHBOARD_NETWORKS}
    for name, service in services(config).items():
        outside = {network for network in service.get("networks", {}) if network not in INTERNAL_NETWORKS}
        if name in allowed:
            assert outside == {allowed[name]}, name
        else:
            assert outside == set(), name


def test_each_relay_has_one_client_only(target: tuple[str, dict[str, Any]]) -> None:
    """The dispatcher, the writer and the postman each reach their own relay; the website reaches Caddy, no relay"""

    _, config = target
    members: dict[str, set[str]] = {}
    for name, service in services(config).items():
        for network in service.get("networks", {}):
            members.setdefault(network, set()).add(name)
    assert members["egress_fetch"] == {"dispatcher", "egress-fetch"}
    assert members["egress_ai"] == {"redacteur", "egress-ai"}
    assert members["egress_mail"] - {"egress-mail"} == {"facteur"}
    assert members["caddy_web"] == {"caddy", "web"}
    assert set(services(config)["web"]["networks"]) == {"front", "umami_web", "caddy_web"}


def aliases(config: dict[str, Any], relay: str, network: str) -> set[str]:
    """Return the DNS names a relay holds on the network of its client"""

    return set(services(config)[relay]["networks"][network]["aliases"])


def mapped_names(conf: str) -> set[str]:
    """Return the names an SNI relay lets through, read from its map"""

    block = conf.split("map $ssl_preread_server_name $destination {", 1)[1].split("}", 1)[0]
    names = set()
    for line in block.strip().splitlines():
        name, destination = line.strip().rstrip(";").split()
        if name != "default":
            assert destination == f"{name}:443"
            names.add(name)
    return names


def test_the_relays_let_through_the_lists_of_the_code_only(target: tuple[str, dict[str, Any]]) -> None:
    """The fetch relay is ALLOWED_HOSTS, the AI relay the host of API_URL, the mail relay the SMTP host of Scaleway"""

    name, config = target
    fetch = (DEPLOY / "egress" / "fetch.conf").read_text(encoding="utf-8")
    ai = (DEPLOY / "egress" / "ai.conf").read_text(encoding="utf-8")
    mail = (DEPLOY / "egress" / "mail.conf").read_text(encoding="utf-8")
    assert aliases(config, "egress-fetch", "egress_fetch") == set(ALLOWED_HOSTS) == mapped_names(fetch)
    assert aliases(config, "egress-ai", "egress_ai") == {urlsplit(API_URL).hostname} == mapped_names(ai)
    assert 'default "";' in fetch and 'default "";' in ai
    assert f"set $destination {SMTP_HOST}:587;" in mail and "listen 587;" in mail
    if name == "production":
        assert aliases(config, "egress-mail", "egress_mail") == {SMTP_HOST}
    for conf in (fetch, ai, mail):
        assert QUAD9 in conf
        assert "daemon off;" in conf and "access_log" not in conf
    for relay in ("egress-fetch", "egress-ai", "egress-mail"):
        service = services(config).get(relay)
        if service is not None:
            assert service["image"] == NGINX_IMAGE
            assert service["read_only"] is True and service["cap_drop"] == ["ALL"] and service["user"] == "101:101"


def test_settings_forced_by_the_overlay(target: tuple[str, dict[str, Any]]) -> None:
    """Two relays before the website, no bench role, no CREATEDB, and every public address from MCPLAIN_DOMAIN"""

    name, config = target
    url = f"https://{TARGETS[name]}"
    environment = {service: (data.get("environment") or {}) for service, data in services(config).items()}
    for service in ("api", "guichet", "web"):
        assert environment[service]["MCPLAIN_TRUSTED_PROXY_HOPS"] == "2", service
    for service in ("api", "guichet", "facteur"):
        assert environment[service]["MCPLAIN_PUBLIC_URL"] == url, service
    assert environment["api"]["MCPLAIN_CORS_ORIGINS"] == url
    assert environment["api"]["MCPLAIN_ALLOW_BENCH_ROLE"] == "false"
    assert environment["migrate"]["MCPLAIN_APP_CREATEDB"] == "false"
    assert environment["facteur"]["MCPLAIN_SMTP_FROM"] == f"MCPlain <no-reply@{TARGETS[name]}>"
    assert environment["caddy"]["MCPLAIN_DOMAIN"] == TARGETS[name]


def test_a_bench_role_in_env_file_never_reaches_production(tmp_path: Path) -> None:
    """Even with MCPLAIN_ALLOW_BENCH_ROLE=true in .env, the API of the production stack gets false"""

    config = merged("production", tmp_path, {"MCPLAIN_ALLOW_BENCH_ROLE": "true"})
    assert services(config)["api"]["environment"]["MCPLAIN_ALLOW_BENCH_ROLE"] == "false"


def test_the_production_postman_speaks_starttls_to_scaleway_only(tmp_path: Path) -> None:
    """In production the postman has STARTTLS on port 587 of Scaleway, and its settings refuse to start without it"""

    environment = services(merged("production", tmp_path))["facteur"]["environment"]
    assert (environment["MCPLAIN_SMTP_HOST"], environment["MCPLAIN_SMTP_PORT"]) == (SMTP_HOST, "587")
    assert environment["MCPLAIN_SMTP_STARTTLS"] == "true"
    settings = FacteurSettings(_env_file=None, database_url="sqlite://", **{
        "smtp_host": environment["MCPLAIN_SMTP_HOST"],
        "smtp_port": environment["MCPLAIN_SMTP_PORT"],
        "smtp_user": environment["MCPLAIN_SMTP_USER"],
        "smtp_password": environment["MCPLAIN_SMTP_PASSWORD"],
        "smtp_starttls": environment["MCPLAIN_SMTP_STARTTLS"],
    })
    assert settings.smtp_starttls is True
    with pytest.raises(ValueError):
        FacteurSettings(_env_file=None, database_url="sqlite://", smtp_user="someone", smtp_password="x", smtp_starttls=False)


def test_every_permanent_service_restarts_after_a_reboot(target: tuple[str, dict[str, Any]]) -> None:
    """Every service but the one-shot migrate comes back by itself after the automatic reboot of 04:30"""

    _, config = target
    for name, service in services(config).items():
        if name == "migrate":
            assert service["restart"] == "no"
        else:
            assert service.get("restart") in {"unless-stopped", "always"}, name


def test_every_image_from_elsewhere_is_pinned_by_digest(target: tuple[str, dict[str, Any]]) -> None:
    """The images that are not built here carry their sha256; Caddy and the relays are the pinned versions"""

    _, config = target
    for name, service in services(config).items():
        image = service["image"]
        if not image.startswith("mcplain-"):
            assert "@sha256:" in image, name
    assert services(config)["caddy"]["image"] == CADDY_IMAGE


def test_the_closed_containers_of_the_overlay(target: tuple[str, dict[str, Any]]) -> None:
    """Caddy and the relays are read-only, without any capability (Docker lets a container listen on 80 and 443), no new privilege"""

    _, config = target
    for name in ("caddy", "egress-fetch", "egress-ai", "egress-mail"):
        service = services(config).get(name)
        if service is None:
            continue
        assert service["read_only"] is True, name
        assert service["cap_drop"] == ["ALL"], name
        assert "cap_add" not in service, name
        assert "no-new-privileges:true" in service["security_opt"], name


def test_the_atelier_keeps_no_network() -> None:
    """The atelier stays without any network; the production overlay never names it"""

    assert atelier_options(Path("/tmp/job"), "main")["network_mode"] == "none"
    assert "atelier" not in (DEPLOY / "compose.prod.yaml").read_text(encoding="utf-8")


def test_no_deploy_file_is_ignored_by_git() -> None:
    """Every file of deploy/ reaches the repository, even against a global ignore rule such as env/"""

    found = [path for path in sorted(DEPLOY.rglob("*")) if path.is_file() and "__pycache__" not in path.parts]
    files = [str(path.relative_to(REPOSITORY)) for path in found]
    assert files
    ignored = subprocess.run(
        ["git", "check-ignore", "--verbose", *files], cwd=REPOSITORY, capture_output=True, text=True, check=False
    )
    assert ignored.returncode == 1, ignored.stdout


def test_the_env_models_hold_no_secret() -> None:
    """The two models give no value to a secret, never allow the bench role, and turn the overlay on"""

    for name, domain in TARGETS.items():
        model = env_model(name)
        for secret in GENERATED_SECRETS:
            assert secret not in model, (name, secret)
        for secret in HAND_SECRETS:
            assert model.get(secret, "") == "", (name, secret)
        assert model["COMPOSE_FILE"] == OVERLAY
        assert model["MCPLAIN_DOMAIN"] == domain
        assert model["MCPLAIN_ALLOW_BENCH_ROLE"] == "false"
        assert model["DOCKER_GID"] == ""
        assert model["MCPLAIN_ACME_CA"] == "https://acme-v02.api.letsencrypt.org/directory", name
    assert env_model("rehearsal")["COMPOSE_PROFILES"] == "dev"
    assert env_model("production")["COMPOSE_PROFILES"] == "smtp"
    assert (env_model("production")["MCPLAIN_SMTP_HOST"], env_model("production")["MCPLAIN_SMTP_STARTTLS"]) == (SMTP_HOST, "true")


def test_the_caddyfile_relays_to_the_website_only() -> None:
    """One site, one destination (web:3000), no admin endpoint, no trusted relay, no access log, addresses filtered"""

    text = (DEPLOY / "Caddyfile").read_text(encoding="utf-8")
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    assert re.findall(r"reverse_proxy\s+(\S+)", code) == ["web:3000"]
    assert "admin off" in code
    assert "trusted_proxies" not in code
    assert "protocols h1 h2" in code
    assert "request>remote_ip delete" in code and "request>client_ip delete" in code
    assert code.count("log ") == 1 and "log default" in code
    assert "{$MCPLAIN_DOMAIN} {" in code


def test_the_scripts_stop_at_the_first_error() -> None:
    """Every script of deploy/ is bash with set -euo pipefail, is executable, and parses"""

    scripts = sorted(DEPLOY.rglob("*.sh"))
    assert len(scripts) == 6
    for script in scripts:
        text = script.read_text(encoding="utf-8")
        assert text.startswith("#!/usr/bin/env bash\n"), script.name
        assert "\nset -euo pipefail\n" in text, script.name
        assert os.access(script, os.X_OK), script.name
        assert subprocess.run(["bash", "-n", str(script)], check=False).returncode == 0, script.name


def test_deploy_saves_before_it_changes_anything_and_asks_first() -> None:
    """deploy.sh checks the CI, asks bench-red for a red scheduled bench, asks yes, then backs up before it changes anything"""

    text = (DEPLOY / "server" / "deploy.sh").read_text(encoding="utf-8")
    steps = (
        "ci_check.py",
        '[ "$ANSWER" = "bench-red" ]',
        '[ "$ANSWER" = "yes" ]',
        'backup.sh" predeploy',
        "checkout --quiet",
        "compose build",
        "up -d --wait",
    )
    order = [text.index(step) for step in steps]
    assert order == sorted(order)
    assert 'elif [ "$CI" -ne 0 ]; then\n    fail ' in text
    assert "MCPLAIN_ALLOW_BENCH_ROLE must be false" in text and "NTPSynchronized" in text and "apparmor" in text


def test_deploy_always_checks_the_certificate_and_waits_for_it_once() -> None:
    """The .dev browsers accept no test certificate: no --insecure; only the first health check is tried again, for 3 minutes"""

    text = (DEPLOY / "server" / "deploy.sh").read_text(encoding="utf-8")
    assert "insecure" not in text and "staging" not in text
    assert text.count("until ") == 1 and "SECONDS + 180" in text
    assert "Check that the DNS of $DOMAIN" in text and "docker compose logs caddy" in text


def test_one_address_never_mixes_the_host_keys_of_the_rehearsal_and_of_the_production() -> None:
    """Both names use the same server in turn: each keeps its own entry in known_hosts_mcplain"""

    text = (DEPLOY / "pc" / "ssh-config.example").read_text(encoding="utf-8")
    for host in ("mcplain-essai", "mcplain-prod"):
        block = text.split(f"\nHost {host}\n", 1)[1].split("\nHost ", 1)[0]
        assert f"HostKeyAlias {host}" in block, host
        assert "HostName " in block, host


def test_init_secrets_for_a_server_adds_no_bench_account(tmp_path: Path) -> None:
    """--production fills the secrets, adds neither the bench account nor the dev profile, and refuses the bench role"""

    if shutil.which("openssl") is None:
        pytest.skip("openssl is needed by init-secrets.sh")
    root = tmp_path / "repository"
    (root / "scripts").mkdir(parents=True)
    shutil.copy(REPOSITORY / "scripts" / "init-secrets.sh", root / "scripts" / "init-secrets.sh")
    shutil.copy(DEPLOY / "env" / "production.env.example", root / ".env")
    script = ["sh", str(root / "scripts" / "init-secrets.sh"), "--production"]
    done = subprocess.run(script, capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    written = (root / ".env").read_text(encoding="utf-8")
    for secret in GENERATED_SECRETS:
        assert re.search(rf"^{secret}=[0-9a-f]{{64}}$", written, re.MULTILINE), secret
        value = re.search(rf"^{secret}=(.*)$", written, re.MULTILINE).group(1)
        assert value not in done.stdout + done.stderr
    assert "BENCH_EMAIL" not in written and "BENCH_PASSWORD" not in written
    assert "COMPOSE_PROFILES=dev" not in written
    assert written.count("MCPLAIN_ALLOW_BENCH_ROLE=") == 1 and "MCPLAIN_ALLOW_BENCH_ROLE=false" in written
    assert oct((root / ".env").stat().st_mode & 0o777) == "0o600"
    (root / ".env").write_text(written.replace("MCPLAIN_ALLOW_BENCH_ROLE=false", "MCPLAIN_ALLOW_BENCH_ROLE=true"), encoding="utf-8")
    refused = subprocess.run(script, capture_output=True, text=True, check=False)
    assert refused.returncode == 1
    assert "must be false" in refused.stderr


@pytest.mark.docker
@pytest.mark.parametrize("domain", sorted(TARGETS.values()))
def test_caddy_validates_the_caddyfile_in_its_pinned_image(domain: str) -> None:
    """caddy validate accepts the Caddyfile for both domains, in the pinned container, without network"""

    done = subprocess.run(
        [
            "docker", "run", "--rm", "--network", "none", "-e", f"MCPLAIN_DOMAIN={domain}",
            "-e", "MCPLAIN_ACME_CA=https://acme-staging-v02.api.letsencrypt.org/directory",
            "-v", f"{DEPLOY / 'Caddyfile'}:/etc/caddy/Caddyfile:ro", CADDY_IMAGE,
            "caddy", "validate", "--config", "/etc/caddy/Caddyfile", "--adapter", "caddyfile",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert "Valid configuration" in done.stdout + done.stderr


@pytest.mark.docker
@pytest.mark.parametrize("relay", ["fetch", "ai", "mail"])
def test_nginx_accepts_each_relay_in_its_pinned_image(relay: str) -> None:
    """nginx -t accepts each relay, read-only and as the nginx user, as in the overlay"""

    done = subprocess.run(
        [
            "docker", "run", "--rm", "--network", "none", "--read-only", "--tmpfs", "/tmp", "--tmpfs", "/var/cache/nginx",
            "--user", "101:101", "-v", f"{DEPLOY / 'egress' / (relay + '.conf')}:/etc/mcplain/egress.conf:ro",
            "--entrypoint", "nginx", NGINX_IMAGE, "-t", "-c", "/etc/mcplain/egress.conf",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
