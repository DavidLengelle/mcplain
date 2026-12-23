"""Tests of the bench script, with a simulated API"""

import hashlib
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from altcha import create_challenge

import bench

API = "http://api.test"
ANALYSIS_ID = "00000000-0000-4000-8000-000000000001"
TEST_KEY = "test only altcha key of the simulated api"
BENCH_EMAIL = "bench@mcplain.invalid"
BENCH_PASSWORD = "test only bench password 0123"


@pytest.fixture(autouse=True)
def no_real_env_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Never read the .env of the machine: point the bench at a file that does not exist"""

    monkeypatch.setattr(bench, "ENV_FILE", tmp_path / "no.env")


def challenge_answer(request: httpx.Request) -> httpx.Response:
    """Answer a fresh ALTCHA challenge of cost 1, as the API would"""

    return httpx.Response(200, json=create_challenge("PBKDF2/SHA-256", 1, hmac_secret=TEST_KEY).to_dict())


def mock_accounts(status: int = 200) -> respx.Route:
    """Mock the ALTCHA challenges and the sign-in of the counter, and return the sign-in route"""

    respx.get(f"{API}/api/altcha/challenge").mock(side_effect=challenge_answer)
    cookie = {"set-cookie": "mcplain.session_token=bench.session; Path=/; HttpOnly"}
    return respx.post(f"{API}/api/auth/sign-in/email").mock(return_value=httpx.Response(status, json={}, headers=cookie))


def bench_account(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give the bench its account through the environment"""

    monkeypatch.setenv("MCPLAIN_BENCH_EMAIL", BENCH_EMAIL)
    monkeypatch.setenv("MCPLAIN_BENCH_PASSWORD", BENCH_PASSWORD)


def view(state: str, result: dict[str, Any] | None = None, error_code: str | None = None) -> dict[str, Any]:
    """Return an API view of an analysis"""

    return {
        "id": ANALYSIS_ID,
        "state": state,
        "from_cache": False,
        "result": result,
        "error_code": error_code,
    }


def result(
    color: str,
    gray_case: str | None = None,
    rules: list[str] | None = None,
    error: str | None = None,
    version: str | None = "1.0.0",
) -> dict[str, Any]:
    """Return an analysis result with a verdict"""

    alerts = [{"rule": rule} for rule in rules or []]
    data: dict[str, Any] = {
        "status": "ok",
        "source": {"version": version},
        "servers": [
            {
                "tools": [
                    {"location_kind": "server_code", "gaps": ["unknown_type"], "description_is_dynamic": False},
                    {"location_kind": "server_code", "gaps": [], "description_is_dynamic": True},
                    {"location_kind": "test_or_example", "gaps": ["dict_call"], "description_is_dynamic": False},
                ],
                "parse_errors": [],
                "skipped_files": [{"file": "big.js"}],
                "compiled_files": [],
                "files_analyzed": 4,
            }
        ],
        "verdict": {"color": color, "gray_case": gray_case, "alerts": alerts, "reasons": ["no_alert"]},
    }
    if error is not None:
        data["status"] = "error"
        data["error"] = {"code": error, "params": {}}
    return data


def server(identifier: str = "fetch", witness: bool = False, expected: str | None = None) -> bench.Server:
    """Return a bench server"""

    return bench.Server(
        id=identifier,
        input=f"uvx {identifier}",
        language="python",
        group="popular",
        why="test",
        expected=expected,
        witness=witness,
    )


def record(identifier: str, color: str | None, outcome: str = bench.VERDICT, **extra: Any) -> dict[str, Any]:
    """Return a finished record"""

    item = bench.base_record(server(identifier))
    item.update({"outcome": outcome, "color": color, "version": "1.0.0"})
    item.update(extra)
    if color == "gray" and item["cause"] is None:
        item["cause"] = bench.gray_cause(item)
    return item


@pytest.fixture(autouse=True)
def fingerprint_key(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Give every test the same secret key, and never the private key file of the machine"""

    monkeypatch.setenv(bench.KEY_ENV, "test-key")
    monkeypatch.setattr(bench, "KEY_FILE", tmp_path / "missing.key")


def no_sleep(seconds: float) -> None:
    """Do not wait in tests"""


def test_the_list_follows_its_criteria() -> None:
    servers = bench.load_servers()
    assert 45 <= len(servers) <= 60
    javascript = [item for item in servers if item.language == "javascript"]
    python = [item for item in servers if item.language == "python"]
    assert 0.55 <= len(javascript) / (len(javascript) + len(python)) <= 0.65
    witnesses = {item.id: item.expected for item in servers if item.witness}
    assert witnesses == {"fetch": "orange", "filesystem": "orange", "github-go": "gray"}
    assert all(item.input.startswith(("npx -y ", "uvx ")) for item in servers if item.language != "go")
    assert all(item.why for item in servers)


def test_duplicate_ids_are_refused(tmp_path: Path) -> None:
    entry = '[[server]]\nid = "a"\ninput = "uvx a"\nlanguage = "python"\ngroup = "popular"\nwhy = "x"\n'
    path = tmp_path / "servers.toml"
    path.write_text(entry + entry, encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        bench.load_servers(path)


def test_a_witness_needs_an_expected_color(tmp_path: Path) -> None:
    path = tmp_path / "servers.toml"
    path.write_text(
        '[[server]]\nid = "a"\ninput = "uvx a"\nlanguage = "python"\ngroup = "witness"\nwhy = "x"\nwitness = true\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="witness"):
        bench.load_servers(path)


def test_engine_version_is_read_from_the_repository() -> None:
    assert bench.engine_version().count(".") == 2


@respx.mock
def test_an_analysis_is_followed_until_its_end() -> None:
    respx.post(f"{API}/api/analyses").mock(return_value=httpx.Response(202, json={"id": ANALYSIS_ID, "state": "queued"}))
    respx.get(f"{API}/api/analyses/{ANALYSIS_ID}").mock(
        side_effect=[
            httpx.Response(200, json=view("queued")),
            httpx.Response(200, json=view("analyzing")),
            httpx.Response(200, json=view("done", result("orange", rules=["O01", "O08", "O01"]))),
        ]
    )
    with httpx.Client(base_url=API) as client:
        item = bench.analyze_one(client, server(), poll=0, sleep=no_sleep)
    assert item["outcome"] == bench.VERDICT
    assert item["color"] == "orange"
    assert item["rules"] == ["O01", "O08"]
    assert item["version"] == "1.0.0"
    assert item["analysis_id"] == ANALYSIS_ID
    assert item["duration_seconds"] is not None
    assert item["details"]["tools"] == 2
    assert item["details"]["tools_with_gaps"] == 1
    assert item["details"]["gaps"] == {"unknown_type": 1}
    assert item["details"]["dynamic_descriptions"] == 1
    assert item["details"]["skipped_files"] == 1


@respx.mock
def test_a_registry_outage_is_a_failure_apart() -> None:
    respx.post(f"{API}/api/analyses").mock(return_value=httpx.Response(202, json={"id": ANALYSIS_ID}))
    respx.get(f"{API}/api/analyses/{ANALYSIS_ID}").mock(
        return_value=httpx.Response(200, json=view("failed", result("gray", "error", error="fetch.network_error")))
    )
    with httpx.Client(base_url=API) as client:
        item = bench.analyze_one(client, server(), poll=0, sleep=no_sleep)
    assert item["outcome"] == bench.NETWORK_FAILURE
    assert item["error_code"] == "fetch.network_error"
    assert item["cause"] is None


@respx.mock
def test_a_package_that_does_not_exist_is_a_failure_apart() -> None:
    respx.post(f"{API}/api/analyses").mock(return_value=httpx.Response(202, json={"id": ANALYSIS_ID}))
    respx.get(f"{API}/api/analyses/{ANALYSIS_ID}").mock(
        return_value=httpx.Response(200, json=view("failed", result("gray", "error", error="fetch.pypi_not_found")))
    )
    with httpx.Client(base_url=API) as client:
        item = bench.analyze_one(client, server(), poll=0, sleep=no_sleep)
    assert item["outcome"] == bench.INPUT_FAILURE


@respx.mock
def test_an_atelier_timeout_is_a_gray_of_the_engine_with_its_code() -> None:
    respx.post(f"{API}/api/analyses").mock(return_value=httpx.Response(202, json={"id": ANALYSIS_ID}))
    respx.get(f"{API}/api/analyses/{ANALYSIS_ID}").mock(
        return_value=httpx.Response(200, json=view("failed", result("gray", "timeout", error="job.atelier_timeout")))
    )
    with httpx.Client(base_url=API) as client:
        item = bench.analyze_one(client, server(), poll=0, sleep=no_sleep)
    assert item["outcome"] == bench.VERDICT
    assert item["cause"] == "timeout (job.atelier_timeout)"


@respx.mock
def test_a_refused_input_and_a_full_queue_are_failures_apart() -> None:
    route = respx.post(f"{API}/api/analyses")
    route.mock(return_value=httpx.Response(400, json={"error": {"code": "input.invalid_npm_name", "params": {}}}))
    with httpx.Client(base_url=API) as client:
        refused = bench.analyze_one(client, server(), poll=0, sleep=no_sleep)
        route.mock(return_value=httpx.Response(503, json={"error": {"code": "api.queue_full", "params": {}}}))
        full = bench.analyze_one(client, server(), poll=0, sleep=no_sleep)
        route.mock(return_value=httpx.Response(502, text="bad gateway"))
        broken = bench.analyze_one(client, server(), poll=0, sleep=no_sleep)
    assert (refused["outcome"], refused["error_code"]) == (bench.INPUT_FAILURE, "input.invalid_npm_name")
    assert (full["outcome"], full["error_code"]) == (bench.NETWORK_FAILURE, "api.queue_full")
    assert (broken["outcome"], broken["error_code"]) == (bench.NETWORK_FAILURE, "http.502")


@respx.mock
def test_an_api_that_does_not_answer_is_a_failure_apart() -> None:
    respx.post(f"{API}/api/analyses").mock(side_effect=httpx.ConnectError("refused"))
    with httpx.Client(base_url=API) as client:
        item = bench.analyze_one(client, server(), poll=0, sleep=no_sleep)
    assert (item["outcome"], item["error_code"]) == (bench.NETWORK_FAILURE, "bench.api_unreachable")


@respx.mock
def test_polling_errors_stop_after_a_few_tries() -> None:
    respx.post(f"{API}/api/analyses").mock(return_value=httpx.Response(202, json={"id": ANALYSIS_ID}))
    route = respx.get(f"{API}/api/analyses/{ANALYSIS_ID}").mock(return_value=httpx.Response(500))
    with httpx.Client(base_url=API) as client:
        item = bench.analyze_one(client, server(), poll=0, sleep=no_sleep)
    assert item["outcome"] == bench.NETWORK_FAILURE
    assert route.call_count == bench.MAX_POLL_ERRORS


@respx.mock
def test_an_analysis_that_never_ends_is_stopped_by_the_bench() -> None:
    respx.post(f"{API}/api/analyses").mock(return_value=httpx.Response(202, json={"id": ANALYSIS_ID}))
    respx.get(f"{API}/api/analyses/{ANALYSIS_ID}").mock(return_value=httpx.Response(200, json=view("queued")))
    ticks = iter(range(100))
    with httpx.Client(base_url=API) as client:
        item = bench.analyze_one(client, server(), timeout=5, poll=0, sleep=no_sleep, clock=lambda: next(ticks))
    assert (item["outcome"], item["error_code"]) == (bench.BENCH_TIMEOUT, "bench.timeout")


def test_the_summary_counts_clear_verdicts_on_analyzable_servers_only() -> None:
    records = [
        record("a", "green"),
        record("b", "orange"),
        record("c", "gray", gray_case="incomplete_tracking"),
        record("d", "gray", gray_case="incomplete_tracking"),
        record("e", "gray", gray_case="no_tools_found"),
        record("go", "gray", gray_case="unsupported_language"),
        record("down", None, outcome=bench.NETWORK_FAILURE, error_code="fetch.network_error"),
    ]
    summary = bench.summarize(records)
    assert summary["counts"] == {"green": 1, "orange": 1, "red": 0, "gray": 4}
    assert summary["analyzable"] == 5
    assert summary["clear"] == 2
    assert summary["clear_percent"] == 40.0
    assert summary["gray_causes"][0] == {"cause": "incomplete_tracking", "count": 2}
    assert {item["cause"] for item in summary["gray_causes"]} == {
        "incomplete_tracking",
        "no_tools_found",
        "unsupported_language",
    }
    assert summary["failures"] == [{"id": "down", "outcome": bench.NETWORK_FAILURE, "error_code": "fetch.network_error"}]


def test_an_empty_run_has_no_clear_verdict() -> None:
    assert bench.summarize([])["clear_percent"] == 0.0


def test_a_color_change_fails_and_a_new_version_does_not() -> None:
    baseline = {"servers": {"a": {"color": "green", "version": "1.0.0"}, "b": {"color": "orange", "version": "0.9.0"}}}
    comparison = bench.compare([record("a", "gray", gray_case="no_tools_found"), record("b", "orange")], baseline)
    assert comparison["color_changes"] == [{"id": "a", "before": "green", "after": "gray"}]
    assert comparison["version_changes"] == [{"id": "b", "before": "0.9.0", "after": "1.0.0"}]
    assert comparison["failed"] is True
    calm = bench.compare([record("b", "orange")], baseline)
    assert calm["failed"] is False
    assert calm["removed"] == ["a"]


def test_a_witness_with_the_wrong_color_fails_even_without_baseline() -> None:
    wrong = record("fetch", "gray", gray_case="no_tools_found", witness=True, expected="orange")
    comparison = bench.compare([wrong], None)
    assert comparison["witness_failures"] == [{"id": "fetch", "expected": "orange", "after": "gray"}]
    assert comparison["failed"] is True


def test_a_failure_apart_is_not_a_color_change() -> None:
    baseline = {"servers": {"a": {"color": "green", "version": "1.0.0"}}}
    down = record("a", None, outcome=bench.NETWORK_FAILURE, error_code="fetch.timeout")
    witness = record("fetch", None, outcome=bench.NETWORK_FAILURE, witness=True, expected="orange")
    comparison = bench.compare([down, witness], baseline)
    assert comparison["failed"] is False
    assert comparison["unverified"] == ["a", "fetch"]


def test_the_summary_never_names_a_red_server() -> None:
    baseline = {"servers": {"secret-name": {"color": "green", "version": "1.0.0"}}}
    records = [record("secret-name", "red", rules=["R05"]), record("b", "orange"), record("other-secret", "red")]
    run = bench.build_run(records, baseline, "0.3.0", "2026-10-29T10:00:00+00:00")
    markdown = bench.render_markdown(run)
    assert "secret-name" not in markdown
    assert "other-secret" not in markdown
    assert f"| red #1 ({bench.fingerprint('secret-name')}) | masked | red |" in markdown
    assert "2 red verdict(s), names masked" in markdown
    assert "The bench fails" in markdown
    assert "secret-name" not in bench.progress_line(records[0])
    assert bench.fingerprint("secret-name") in bench.progress_line(records[0])
    unlisted = bench.render_markdown(bench.build_run(records, {"servers": {}}, "0.3.0", "2026-10-29"))
    assert "secret-name" not in unlisted
    first = bench.fingerprint("secret-name")
    second = bench.fingerprint("other-secret")
    assert f"Not in the baseline: b, red #1 ({first}), red #2 ({second})" in unlisted


def test_the_summary_never_shows_what_the_public_baseline_says_of_a_red_server() -> None:
    baseline = {"servers": {"secret-name": {"color": "green", "version": "8.8.8"}, "b": {"color": "gray", "version": "0.9.0"}}}
    secret = record("secret-name", "red", version="9.9.9", witness=True, expected="orange")
    markdown = bench.render_markdown(bench.build_run([secret, record("b", "orange")], baseline, "0.8.1", "2026-12-23"))
    label = f"red #1 ({bench.fingerprint('secret-name')})"
    assert "8.8.8" not in markdown
    assert "9.9.9" not in markdown
    assert f"| {label} | masked | masked |" in markdown
    assert markdown.count(f"| {label} | masked | red |") == 2
    assert "| b | gray | orange |" in markdown
    assert "| b | 0.9.0 | 1.0.0 |" in markdown


def test_a_red_on_a_real_package_fails_the_check_even_when_it_is_new() -> None:
    comparison = bench.compare([record("secret-name", "red")], {"servers": {}})
    assert comparison["reds"] == 1
    assert comparison["failed"] is True


def test_the_masked_results_never_hold_the_name_of_a_red_server() -> None:
    baseline = {"servers": {"secret-name": {"color": "green", "version": "1.0.0"}}}
    records = [
        record("secret-name", "red", input="npx -y secret-name", version="9.9.9"),
        record("down", None, outcome=bench.NETWORK_FAILURE, error_code="fetch.timeout"),
        record("b", "orange"),
    ]
    masked = bench.mask_run(bench.build_run(records, baseline, "0.4.0", "2026-11-03"))
    text = json.dumps(masked)
    assert "secret-name" not in text
    assert "9.9.9" not in text
    label = f"red #1 ({bench.fingerprint('secret-name')})"
    assert [item["id"] for item in masked["records"]] == ["down", "b", label]
    assert masked["comparison"]["color_changes"] == [{"id": label, "before": "green", "after": "red"}]
    assert masked["comparison"]["version_changes"] == [{"id": label, "before": None, "after": None}]


def test_the_summary_lists_gray_causes_and_failures() -> None:
    records = [
        record("a", "gray", gray_case="timeout", error_code="job.atelier_timeout"),
        record("down", None, outcome=bench.NETWORK_FAILURE, error_code="fetch.network_error"),
    ]
    markdown = bench.render_markdown(bench.build_run(records, None, "0.3.0", "2026-10-29"))
    assert "| timeout (job.atelier_timeout) | 1 |" in markdown
    assert "| down | network_failure | fetch.network_error |" in markdown
    assert "No baseline" in markdown
    assert "List changes" not in markdown


def test_the_baseline_leaves_out_red_verdicts_only() -> None:
    records = [
        record("secret-name", "red"),
        record("slow", "gray", gray_case="timeout", error_code="job.atelier_timeout"),
        record("a", "gray", gray_case="no_tools_found"),
    ]
    baseline = bench.make_baseline(bench.build_run(records, None, "0.4.0", "2026-11-03"), "results.json")
    assert list(baseline["servers"]) == ["slow", "a"]
    assert baseline["reds_left_out"] == 1
    assert "secret-name" not in json.dumps(baseline)


def test_the_baseline_keeps_the_color_of_each_analyzed_server() -> None:
    records = [record("a", "orange"), record("down", None, outcome=bench.NETWORK_FAILURE)]
    baseline = bench.make_baseline(bench.build_run(records, None, "0.3.0", "2026-10-29"), "results.json")
    assert baseline["servers"] == {"a": {"color": "orange", "gray_case": None, "version": "1.0.0"}}
    assert baseline["engine_version"] == "0.3.0"


def test_two_runs_are_compared_side_by_side() -> None:
    before = bench.build_run([record("a", "gray", gray_case="no_tools_found"), record("b", "orange")], None, "0.2.1", "d")
    after = bench.build_run([record("a", "green"), record("b", "orange")], None, "0.3.0", "d")
    table = bench.render_comparison(before, after)
    assert "| gray | 1 | 0 |" in table
    assert "| a | gray: no_tools_found | green |" in table
    assert "| b |" not in table


def test_two_runs_side_by_side_never_show_the_other_color_of_a_red_server() -> None:
    before = bench.build_run([record("secret-name", "green"), record("b", "gray", gray_case="timeout")], None, "0.8.0", "d")
    after = bench.build_run([record("secret-name", "red"), record("b", "orange")], None, "0.8.1", "d")
    table = bench.render_comparison(before, after)
    assert "secret-name" not in table
    assert f"| red #1 ({bench.fingerprint('secret-name')}) | masked | red |" in table
    assert "| b | gray: timeout | orange |" in table


@respx.mock
def test_the_run_command_writes_results_and_summary_and_fails_on_a_wrong_witness(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bench_account(monkeypatch)
    mock_accounts()
    servers = tmp_path / "servers.toml"
    servers.write_text(
        '[[server]]\nid = "fetch"\ninput = "uvx mcp-server-fetch"\nlanguage = "python"\ngroup = "witness"\n'
        'why = "x"\nexpected = "orange"\nwitness = true\n',
        encoding="utf-8",
    )
    respx.post(f"{API}/api/analyses").mock(return_value=httpx.Response(202, json={"id": ANALYSIS_ID}))
    respx.get(f"{API}/api/analyses/{ANALYSIS_ID}").mock(
        return_value=httpx.Response(200, json=view("done", result("gray", "no_tools_found")))
    )
    output = tmp_path / "results.json"
    summary = tmp_path / "summary.md"
    arguments = [
        "run",
        "--site",
        API,
        "--servers",
        str(servers),
        "--baseline",
        str(tmp_path / "missing.json"),
        "--output",
        str(output),
        "--summary",
        str(summary),
    ]
    assert bench.main(arguments) == 0
    assert bench.main([*arguments, "--check"]) == 1
    run = json.loads(output.read_text(encoding="utf-8"))
    assert run["records"][0]["cause"] == "no_tools_found"
    assert run["comparison"]["witness_failures"][0]["id"] == "fetch"
    assert "Witnesses with a wrong color" in summary.read_text(encoding="utf-8")


def test_the_baseline_command_writes_the_file(tmp_path: Path) -> None:
    results = tmp_path / "results.json"
    bench.write_json(results, bench.build_run([record("a", "orange")], None, "0.3.0", "2026-10-29"))
    target = tmp_path / "baseline.json"
    assert bench.main(["baseline", str(results), "--baseline", str(target)]) == 0
    assert json.loads(target.read_text(encoding="utf-8"))["servers"]["a"]["color"] == "orange"
    assert bench.main(["baseline", str(tmp_path / "none.json"), "--baseline", str(target)]) == 2


def test_the_summary_command_prints_a_results_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    results = tmp_path / "results.json"
    bench.write_json(results, bench.build_run([record("secret-name", "red")], None, "0.2.1", "2026-10-29"))
    assert bench.main(["summary", str(results)]) == 0
    printed = capsys.readouterr().out
    assert "| 0 | 0 | 1 | 0 | 0 |" in printed
    assert "secret-name" not in printed
    assert bench.main(["summary", str(tmp_path / "none.json")]) == 2


@respx.mock
def test_the_ci_run_masks_a_red_server_and_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bench_account(monkeypatch)
    mock_accounts()
    servers = tmp_path / "servers.toml"
    servers.write_text(
        '[[server]]\nid = "secret-name"\ninput = "uvx secret-name"\nlanguage = "python"\ngroup = "popular"\nwhy = "x"\n',
        encoding="utf-8",
    )
    respx.post(f"{API}/api/analyses").mock(return_value=httpx.Response(202, json={"id": ANALYSIS_ID}))
    respx.get(f"{API}/api/analyses/{ANALYSIS_ID}").mock(
        return_value=httpx.Response(200, json=view("done", result("red", rules=["R05"])))
    )
    output = tmp_path / "results.json"
    summary = tmp_path / "summary.md"
    arguments = ["run", "--site", API, "--servers", str(servers), "--baseline", str(tmp_path / "none.json")]
    arguments += ["--output", str(output), "--summary", str(summary), "--mask-red", "--check"]
    assert bench.main(arguments) == 1
    assert "secret-name" not in output.read_text(encoding="utf-8")
    assert "secret-name" not in summary.read_text(encoding="utf-8")
    assert bench.fingerprint("secret-name") in output.read_text(encoding="utf-8")


def test_without_a_key_a_red_server_has_no_fingerprint(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(bench.KEY_ENV)
    assert bench.fingerprint("secret-name") is None
    assert bench.red_labels([record("secret-name", "red")]) == {"secret-name": "red #1"}


def test_the_fingerprint_needs_the_secret_key() -> None:
    plain = hashlib.sha256(b"secret-name").hexdigest()[: bench.FINGERPRINT_LENGTH]
    keyed = bench.fingerprint("secret-name")
    assert keyed is not None and keyed != plain
    assert len(keyed) == bench.FINGERPRINT_LENGTH


def test_red_servers_come_last_so_their_place_tells_nothing() -> None:
    baseline = {"servers": {name: {"color": "green", "version": "1.0.0"} for name in ("a-secret", "b", "c")}}
    records = [record("a-secret", "red"), record("b", "orange"), record("c", "gray", gray_case="no_tools_found")]
    run = bench.build_run(records, baseline, "0.4.0", "2026-11-03")
    masked = bench.mask_run(run)
    assert [item["id"] for item in masked["records"]][:2] == ["b", "c"]
    assert [item["id"] for item in masked["comparison"]["color_changes"]][-1].startswith("red #1")
    rows = [line for line in bench.render_markdown(run).splitlines() if line.startswith("| ") and line.count("|") == 4]
    assert rows[-1].startswith("| red #1")
    assert bench.shown_names(["a-secret", "b"], bench.red_labels(records)).startswith("b, red #1")


VERIFIED = {"servers": {"checked": {"color": "red", "gray_case": None, "version": "1.0.0", "verified": True, "rules": ["R10"]}}}


def test_a_verified_red_is_named_and_does_not_fail() -> None:
    """A red that David checked by hand (verified, same red rules) is named in the summary and passes the check"""

    records = [record("checked", "red", rules=["O08", "R10"]), record("secret-name", "red", rules=["R05"]), record("b", "orange")]
    run = bench.build_run(records, VERIFIED, "0.5.1", "2026-11-04")
    assert run["comparison"]["verified_reds"] == ["checked"]
    assert run["comparison"]["reds"] == 1
    markdown = bench.render_markdown(run)
    assert "| checked | R10 |" in markdown
    assert "secret-name" not in markdown
    assert "checked" in bench.progress_line(records[0], VERIFIED)
    assert "secret-name" not in bench.progress_line(records[1], VERIFIED)
    alone = bench.build_run([records[0], records[2]], VERIFIED, "0.5.1", "2026-11-04")
    assert alone["comparison"]["failed"] is False
    masked = bench.mask_run(alone)
    assert [item["id"] for item in masked["records"]] == ["checked", "b"]
    assert masked["records"][0]["input"] == "uvx checked"


def test_a_red_that_is_not_verified_stays_masked() -> None:
    """Without verified, or verified false, the red stays masked and fails, as before"""

    for entry in ({"color": "red", "rules": ["R10"]}, {"color": "red", "verified": False, "rules": ["R10"]}, {"color": "red", "verified": "true", "rules": ["R10"]}):
        run = bench.build_run([record("checked", "red", rules=["R10"])], {"servers": {"checked": entry}}, "0.5.1", "2026-11-04")
        assert run["comparison"]["verified_reds"] == []
        assert run["comparison"]["failed"] is True
        assert "checked" not in bench.render_markdown(run)
        assert "checked" not in json.dumps(bench.mask_run(run))


def test_a_verified_red_with_another_red_rule_is_masked_again() -> None:
    """A new red rule on a verified server needs a new check: masked, and the bench fails"""

    run = bench.build_run([record("checked", "red", rules=["R10", "R04"])], VERIFIED, "0.5.1", "2026-11-04")
    assert run["comparison"]["verified_reds"] == []
    assert run["comparison"]["failed"] is True
    assert "checked" not in bench.render_markdown(run)


def test_the_baseline_keeps_a_red_marked_with_verify_and_carries_it_over() -> None:
    """baseline --verify writes the red with verified and its red rules; a later baseline keeps it, others stay out"""

    records = [record("checked", "red", rules=["O08", "R10"]), record("secret-name", "red", rules=["R05"]), record("b", "orange")]
    run = bench.build_run(records, None, "0.5.1", "2026-11-04")
    baseline = bench.make_baseline(run, "results.json", None, {"checked"})
    assert baseline["servers"]["checked"] == {"color": "red", "gray_case": None, "version": "1.0.0", "verified": True, "rules": ["R10"]}
    assert baseline["reds_left_out"] == 1
    assert "secret-name" not in json.dumps(baseline)
    again = bench.make_baseline(bench.build_run(records, baseline, "0.5.1", "2026-11-05"), "results.json", baseline)
    assert again["servers"]["checked"]["verified"] is True
    changed = [record("checked", "red", rules=["R04", "R10"])]
    later = bench.make_baseline(bench.build_run(changed, baseline, "0.5.1", "2026-11-06"), "results.json", baseline)
    assert "checked" not in later["servers"]


def test_the_baseline_command_verifies_only_a_red_of_the_run(tmp_path: Path) -> None:
    """--verify names a red of the results file; any other name is refused"""

    results = tmp_path / "results.json"
    bench.write_json(results, bench.build_run([record("checked", "red", rules=["R10"]), record("a", "orange")], None, "0.5.1", "2026-11-04"))
    target = tmp_path / "baseline.json"
    assert bench.main(["baseline", str(results), "--baseline", str(target), "--verify", "a"]) == 2
    assert not target.exists()
    assert bench.main(["baseline", str(results), "--baseline", str(target), "--verify", "checked"]) == 0
    written = json.loads(target.read_text(encoding="utf-8"))
    assert written["servers"]["checked"]["verified"] is True
    assert written["reds_left_out"] == 0


@respx.mock
def test_each_analysis_sends_a_fresh_altcha_solution() -> None:
    route = respx.post(f"{API}/api/analyses").mock(return_value=httpx.Response(202, json={"id": ANALYSIS_ID}))
    respx.get(f"{API}/api/analyses/{ANALYSIS_ID}").mock(return_value=httpx.Response(200, json=view("done", result("orange"))))
    mock_accounts()
    with httpx.Client(base_url=API) as client:
        for _ in range(2):
            bench.analyze_one(client, server(), poll=0, sleep=no_sleep, altcha=lambda: bench.solve_altcha(client))
    payloads = [call.request.headers["x-altcha"] for call in route.calls]
    assert len(payloads) == 2 and payloads[0] != payloads[1]


@respx.mock
def test_an_unsolved_altcha_and_a_used_up_quota_are_failures_apart() -> None:
    route = respx.post(f"{API}/api/analyses").mock(return_value=httpx.Response(202, json={"id": ANALYSIS_ID}))
    respx.get(f"{API}/api/analyses/{ANALYSIS_ID}").mock(return_value=httpx.Response(200, json=view("quota_exhausted")))
    with httpx.Client(base_url=API) as client:
        unsolved = bench.analyze_one(client, server(), poll=0, sleep=no_sleep, altcha=lambda: None)
        assert route.call_count == 0
        exhausted = bench.analyze_one(client, server(), poll=0, sleep=no_sleep, altcha=lambda: "PAYLOAD")
    assert (unsolved["outcome"], unsolved["error_code"]) == (bench.NETWORK_FAILURE, "bench.altcha_unsolved")
    assert (exhausted["outcome"], exhausted["error_code"]) == (bench.NETWORK_FAILURE, "quota_exhausted")


@respx.mock
def test_the_bench_signs_in_through_the_counter_with_altcha_and_its_origin() -> None:
    sign_in = mock_accounts()
    with httpx.Client(base_url=API) as client:
        assert bench.sign_in(client, BENCH_EMAIL, BENCH_PASSWORD, API)
        assert client.cookies.get("mcplain.session_token") == "bench.session"
    request = sign_in.calls[0].request
    assert json.loads(request.content) == {"email": BENCH_EMAIL, "password": BENCH_PASSWORD}
    assert request.headers["Origin"] == API
    assert request.headers["x-altcha"]


@respx.mock
def test_a_bench_that_cannot_sign_in_stops_before_any_analysis() -> None:
    mock_accounts(status=401)
    route = respx.post(f"{API}/api/analyses")
    with pytest.raises(bench.BenchSignInError):
        bench.run_bench([server()], API, BENCH_EMAIL, "wrong")
    assert route.call_count == 0


def test_the_bench_reads_its_account_from_the_environment_then_from_env(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("MCPLAIN_BENCH_EMAIL=file@mcplain.invalid\nMCPLAIN_BENCH_PASSWORD=from file\nOTHER=x\nMCPLAIN_WEB_PORT=3010\n", encoding="utf-8")
    values = bench.env_values({"MCPLAIN_BENCH_EMAIL": "env@mcplain.invalid"}, env_file)
    assert values == {"MCPLAIN_BENCH_EMAIL": "env@mcplain.invalid", "MCPLAIN_BENCH_PASSWORD": "from file", "MCPLAIN_WEB_PORT": "3010"}
    assert bench.default_site(values) == "http://localhost:3010"
    assert bench.default_site({}) == "http://localhost:3000"


def test_without_a_bench_account_the_run_command_says_what_to_do(
    tmp_path: Path, capsys: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("MCPLAIN_BENCH_EMAIL", raising=False)
    monkeypatch.delenv("MCPLAIN_BENCH_PASSWORD", raising=False)
    servers = tmp_path / "servers.toml"
    servers.write_text('[[server]]\nid = "a"\ninput = "uvx a"\nlanguage = "python"\ngroup = "popular"\nwhy = "x"\n', encoding="utf-8")
    assert bench.main(["run", "--site", API, "--servers", str(servers), "--baseline", str(tmp_path / "none.json")]) == 2
    assert "make-bench-account.sh" in capsys.readouterr().err
