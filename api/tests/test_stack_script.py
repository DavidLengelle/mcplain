"""Tests of scripts/stack-test.sh with a fake docker and a fake pnpm: the throwaway stack only, never the development one"""

import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from helpers import REPOSITORY

SCRIPT = REPOSITORY / "scripts" / "stack-test.sh"
OVERLAY = REPOSITORY / "web" / "tests" / "e2e" / "stack" / "compose.stack.yaml"
PROJECT = "mcplain-stack"
STACK_IMAGES = {"mcplain-api:stack", "mcplain-guichet:stack", "mcplain-web:stack", "mcplain-atelier:stack"}
SHELL_KEY = "sk-ant-shell-test-only-0123456789"
DOTENV_KEY = "sk-ant-dotenv-test-only-0123456789"
WEBSITE = "6cd6a0a6-8a23-40af-97ec-796ec2dda574"
SECRETS = (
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
FAKE_DOCKER = """#!PYTHON
import json, os, shutil, sys
from collections.abc import Callable
from pathlib import Path
here = Path(__file__).parent
settings = json.loads((here / "settings.json").read_text())
arguments = sys.argv[1:]
with open(here / "calls.jsonl", "a", encoding="utf-8") as calls:
    calls.write(json.dumps({
        "argv": arguments,
        "key_in_environment": "MCPLAIN_ANTHROPIC_API_KEY" in os.environ,
        "compose_variables": sorted(name for name in os.environ if name.startswith("COMPOSE_")),
    }) + "\\n")
if arguments[0] == "compose":
    env_file = arguments[arguments.index("--env-file") + 1]
    copy = here / "env-copy.txt"
    if not copy.exists():
        shutil.copy(env_file, copy)
    rest = arguments[arguments.index("--env-file") + 2:]
    if "config" in rest:
        print(json.dumps({"name": settings["name"]}))
    elif "exec" in rest and "umami" in rest:
        print("WEBSITE")
    elif "exec" in rest and "redacteur" in rest:
        sys.exit(settings["key_status"])
    sys.exit(0)
if arguments[0] == "ps":
    if "label=mcplain.dispatcher=stack" in arguments:
        print("atelier-left-over")
    elif "label=com.docker.compose.service=postgres" in arguments:
        print("development-database")
    else:
        print("container abc123 mcplain-postgres-1 postgres:18")
elif arguments[0] == "volume":
    print("volume mcplain_postgres_data")
elif arguments[:2] == ["image", "ls"]:
    print("image mcplain-api:dev sha256:aaa")
    print("image mcplain-api:stack sha256:bbb")
elif arguments[0] == "exec":
    reads = here / "reads.txt"
    count = 0
    if reads.exists():
        count = int(reads.read_text())
    reads.write_text(str(count + 1))
    if settings["development_changes"] and count > 0:
        print("signup_counts 0")
    else:
        print("signup_counts 2")
    print("admin_actions 13")
"""
FAKE_PNPM = """#!PYTHON
import json, os, sys
from collections.abc import Callable
from pathlib import Path
here = Path(__file__).parent
settings = json.loads((here / "settings.json").read_text())
env_file = os.environ.get("MCPLAIN_STACK_ENV_FILE", "")
with open(here / "calls.jsonl", "a", encoding="utf-8") as calls:
    calls.write(json.dumps({
        "pnpm": sys.argv[1:],
        "cwd": os.getcwd(),
        "project": os.environ.get("MCPLAIN_STACK_PROJECT"),
        "env_file": env_file,
        "env_file_exists": Path(env_file).is_file(),
    }) + "\\n")
sys.exit(settings["pnpm_status"])
"""


def setup(tmp_path: Path, name: str = PROJECT, key_status: int = 0, pnpm_status: int = 0, development_changes: bool = False) -> Path:
    """Copy the script into a fake repository, with a fake docker and a fake pnpm first on the PATH"""

    root = tmp_path / "repository"
    (root / "scripts").mkdir(parents=True)
    (root / "web").mkdir()
    shutil.copy(SCRIPT, root / "scripts" / SCRIPT.name)
    fake = tmp_path / "bin"
    fake.mkdir()
    settings = {"name": name, "key_status": key_status, "pnpm_status": pnpm_status, "development_changes": development_changes}
    (fake / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
    (fake / "docker").write_text(FAKE_DOCKER.replace("PYTHON", sys.executable).replace("WEBSITE", WEBSITE), encoding="utf-8")
    (fake / "pnpm").write_text(FAKE_PNPM.replace("PYTHON", sys.executable), encoding="utf-8")
    for tool in ("docker", "pnpm"):
        (fake / tool).chmod(0o755)
    return root


def run(root: Path, extra: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    """Run the copied script with the fake tools first on the PATH and a fake Anthropic key in the shell"""

    environment = {
        "PATH": f"{root.parent / 'bin'}:{os.environ['PATH']}",
        "HOME": os.environ.get("HOME", "/tmp"),
        "MCPLAIN_ANTHROPIC_API_KEY": SHELL_KEY,
    }
    if extra is not None:
        environment.update(extra)
    return subprocess.run(
        [str(root / "scripts" / SCRIPT.name), "quota"], env=environment, capture_output=True, text=True, check=False, timeout=60
    )


def calls(root: Path) -> list[dict]:
    """Read every call of the fake tools, in order"""

    path = root.parent / "bin" / "calls.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def docker_calls(root: Path) -> list[list[str]]:
    """Return the arguments of every docker call"""

    return [call["argv"] for call in calls(root) if "argv" in call]


def compose_commands(root: Path) -> list[list[str]]:
    """Return what follows the env file in every docker compose call"""

    commands = []
    for argv in docker_calls(root):
        if argv[0] == "compose":
            commands.append(argv[argv.index("--env-file") + 2 :])
    return commands


def index_of(root: Path, predicate: Callable[[dict], bool]) -> int:
    """Return the position of the first call that matches"""

    for position, call in enumerate(calls(root)):
        if predicate(call):
            return position
    return -1


@pytest.mark.parametrize("name", ["COMPOSE_PROJECT_NAME", "COMPOSE_FILE", "COMPOSE_ENV_FILES", "COMPOSE_PROFILES"])
@pytest.mark.parametrize("value", ["mcplain", ""])
def test_a_compose_variable_in_the_shell_stops_everything_before_any_docker_command(tmp_path: Path, name: str, value: str) -> None:
    """Guard A: a project or a file named by the shell could point docker compose at the development stack"""

    root = setup(tmp_path)
    done = run(root, {name: value})
    assert done.returncode == 1
    assert f"{name} is set in this shell" in done.stderr
    assert calls(root) == []


def test_every_compose_command_names_the_throwaway_project_its_files_and_its_env_file(tmp_path: Path) -> None:
    """Guard A and B: -p, both files and --env-file in every docker compose call, in an environment without the key"""

    root = setup(tmp_path)
    done = run(root)
    assert done.returncode == 0, done.stderr
    compose = [argv for argv in docker_calls(root) if argv[0] == "compose"]
    assert len(compose) >= 8
    env_files = set()
    for argv in compose:
        assert argv[:7] == ["compose", "-p", PROJECT, "-f", str(root / "compose.yaml"), "-f", str(root / OVERLAY.relative_to(REPOSITORY))]
        assert argv[7] == "--env-file"
        env_files.add(argv[8])
    assert len(env_files) == 1
    for call in calls(root):
        if "argv" in call and call["argv"][0] == "compose":
            assert call["key_in_environment"] is False
            assert call["compose_variables"] == []
    assert not Path(env_files.pop()).exists()
    assert not (root / "var" / "jobs-stack").exists()
    assert "development stack unchanged" in done.stdout


def test_the_throwaway_env_file_holds_an_empty_key_and_random_secrets(tmp_path: Path) -> None:
    """Guard B: the env file gives the writer an empty key whatever the shell holds"""

    root = setup(tmp_path)
    assert run(root).returncode == 0
    lines = (root.parent / "bin" / "env-copy.txt").read_text(encoding="utf-8").splitlines()
    values = dict(line.split("=", 1) for line in lines)
    assert values["MCPLAIN_ANTHROPIC_API_KEY"] == ""
    assert values["MCPLAIN_WEB_PORT"] == "3410"
    assert values["MCPLAIN_MAILPIT_PORT"] == "8425"
    assert values["MCPLAIN_DISPATCHER_ID"] == "stack"
    assert values["MCPLAIN_ATELIER_IMAGE"] == "mcplain-atelier:stack"
    assert values["MCPLAIN_JOBS_DIR"] == str(root / "var" / "jobs-stack")
    for secret in SECRETS:
        assert len(values[secret]) == 64
    assert "sk-ant" not in "\n".join(lines)


def test_the_writer_key_is_checked_before_the_tests_and_the_tests_get_the_throwaway_stack(tmp_path: Path) -> None:
    """Guard B: the empty key is checked inside the writer before Playwright starts"""

    root = setup(tmp_path)
    assert run(root).returncode == 0
    commands = compose_commands(root)
    assert ["exec", "-T", "redacteur", "sh", "-c", 'test -z "$MCPLAIN_ANTHROPIC_API_KEY"'] in commands
    key_check = index_of(root, lambda call: "argv" in call and "redacteur" in call["argv"])
    tests = index_of(root, lambda call: "pnpm" in call)
    assert 0 <= key_check < tests
    pnpm = calls(root)[tests]
    assert pnpm["pnpm"] == ["exec", "playwright", "test", "--config", "playwright.stack.config.ts", "quota"]
    assert pnpm["cwd"] == str(root / "web")
    assert pnpm["project"] == PROJECT
    assert pnpm["env_file_exists"] is True


def test_a_key_in_the_writer_stops_before_any_test_without_showing_it(tmp_path: Path) -> None:
    """Guard B: a writer with a key stops the run, the stack is still destroyed, and the key is never printed"""

    root = setup(tmp_path, key_status=1)
    done = run(root)
    assert done.returncode == 1
    assert "has an Anthropic key: stopped before any test" in done.stderr
    assert index_of(root, lambda call: "pnpm" in call) == -1
    assert compose_commands(root)[-1][:2] == ["--profile", "*"]
    assert "down" in compose_commands(root)[-1]
    assert SHELL_KEY not in done.stdout + done.stderr


def test_destruction_takes_the_volumes_and_only_the_stack_ateliers_and_images(tmp_path: Path) -> None:
    """Guard A: down with the volumes, ateliers by both exact labels, the four :stack images by name, nothing else"""

    root = setup(tmp_path)
    assert run(root).returncode == 0
    downs = [command for command in compose_commands(root) if "down" in command]
    assert downs == [["--profile", "*", "down", "--volumes", "--remove-orphans"]] * 2
    for command in compose_commands(root):
        assert "--rmi" not in command
    removed_images = set()
    for argv in docker_calls(root):
        assert "prune" not in argv
        if argv[:2] == ["image", "rm"]:
            removed_images.update(argv[2:])
        if argv[0] == "rm":
            assert argv == ["rm", "-f", "atelier-left-over"]
        if argv[0] == "ps" and "label=mcplain.dispatcher=stack" in argv:
            assert argv == ["ps", "-aq", "--filter", "label=mcplain.role=atelier", "--filter", "label=mcplain.dispatcher=stack"]
    assert removed_images == STACK_IMAGES


def test_nothing_is_destroyed_when_the_target_is_not_the_throwaway_project(tmp_path: Path) -> None:
    """Guard A: the project is checked before the down; another name destroys nothing and runs no test"""

    root = setup(tmp_path, name="mcplain")
    done = run(root)
    assert done.returncode == 1
    assert "the target project is not mcplain-stack: nothing destroyed" in done.stderr
    for argv in docker_calls(root):
        assert "down" not in argv
        assert argv[:2] != ["image", "rm"]
        assert argv[0] != "rm"
    assert index_of(root, lambda call: "pnpm" in call) == -1


def test_a_failing_test_keeps_its_exit_code_and_still_destroys_the_stack(tmp_path: Path) -> None:
    """The stack is destroyed after a failing test, and the exit code is the one of Playwright"""

    root = setup(tmp_path, pnpm_status=3)
    done = run(root)
    assert done.returncode == 3
    tests = index_of(root, lambda call: "pnpm" in call)
    last_down = max(position for position, call in enumerate(calls(root)) if "argv" in call and "down" in call["argv"])
    assert last_down > tests


def test_the_development_stack_is_only_read_and_a_change_fails_the_run(tmp_path: Path) -> None:
    """The row counts of the development stack are read in a read-only transaction; a change fails even a green run"""

    root = setup(tmp_path, development_changes=True)
    done = run(root)
    assert done.returncode == 1
    assert "the development stack changed" in done.stderr
    assert "rows signup_counts 2" in done.stderr
    reads = [argv for argv in docker_calls(root) if argv[0] == "exec"]
    assert len(reads) == 2
    for argv in reads:
        assert argv[:4] == ["exec", "-e", "PGOPTIONS=-c default_transaction_read_only=on", "development-database"]
        assert "SELECT 'signup_counts', count(*) FROM signup_counts" in argv[-1]


def test_compose_files_load_no_env_file() -> None:
    """Guard B: no env_file in compose.yaml nor in the overlay, so only the throwaway env file gives settings"""

    for path in (REPOSITORY / "compose.yaml", OVERLAY):
        assert re.search(r"^\s*env_file\s*:", path.read_text(encoding="utf-8"), re.MULTILINE) is None, path


def test_a_real_key_in_dotenv_never_reaches_the_throwaway_writer(tmp_path: Path) -> None:
    """Guard B, with the real docker compose: a key in .env and in the shell is ignored once --env-file is given"""

    project = tmp_path / "project"
    (project / "web" / "tests" / "e2e" / "stack").mkdir(parents=True)
    shutil.copy(REPOSITORY / "compose.yaml", project / "compose.yaml")
    shutil.copy(OVERLAY, project / "web" / "tests" / "e2e" / "stack" / "compose.stack.yaml")
    secrets = "".join(f"{secret}=test-only-{secret.lower()}\n" for secret in SECRETS)
    common = secrets + "DOCKER_GID=999\nMCPLAIN_JOBS_DIR=/tmp/jobs-stack\n"
    (project / ".env").write_text(common + f"MCPLAIN_ANTHROPIC_API_KEY={DOTENV_KEY}\nMCPLAIN_WEB_PORT=3010\n", encoding="utf-8")
    env_file = tmp_path / "stack.env"
    env_file.write_text(common + "MCPLAIN_ANTHROPIC_API_KEY=\nMCPLAIN_WEB_PORT=3410\nMCPLAIN_MAILPIT_PORT=8425\n", encoding="utf-8")
    done = subprocess.run(
        [
            "docker", "compose", "-p", PROJECT, "-f", str(project / "compose.yaml"),
            "-f", str(project / "web" / "tests" / "e2e" / "stack" / "compose.stack.yaml"),
            "--env-file", str(env_file), "--profile", "*", "config", "--format", "json",
        ],
        cwd=project,
        env={"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", "/tmp")},
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    merged = json.loads(done.stdout)
    assert merged["name"] == PROJECT
    assert merged["services"]["redacteur"]["environment"]["MCPLAIN_ANTHROPIC_API_KEY"] == ""
    assert DOTENV_KEY not in done.stdout
    assert set(merged["volumes"]) == {"postgres_data"}
    published = set()
    for name, service in merged["services"].items():
        if "build" in service:
            assert service["image"].endswith(":stack"), name
        for port in service.get("ports", []):
            published.add((name, port["host_ip"], port["published"]))
    assert published == {("web", "127.0.0.1", "3410"), ("mailpit", "127.0.0.1", "8425")}
