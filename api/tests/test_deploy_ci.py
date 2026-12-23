"""Tests of the decision of deploy.sh on the CI of a commit, with fake answers of the GitHub API and no network"""

import importlib.util
import re
from collections.abc import Callable
from typing import Any

import pytest
from helpers import REPOSITORY

SPEC = importlib.util.spec_from_file_location("ci_check", REPOSITORY / "deploy" / "server" / "ci_check.py")
ci_check = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ci_check)

DOCS = "d" * 40
CODE = "c" * 40
OLD = "a" * 40
HISTORY = [DOCS, CODE, OLD]


def bench(sha: str, event: str, conclusion: str | None, day: int) -> dict[str, Any]:
    """Return one run of a workflow as GitHub writes it"""

    status = "completed"
    if conclusion is None:
        status = "in_progress"
    return {
        "id": day * 100 + len(event),
        "head_sha": sha,
        "event": event,
        "status": status,
        "conclusion": conclusion,
        "run_started_at": f"2026-12-{day:02d}T05:17:00Z",
        "html_url": f"https://github.com/DavidLengelle/mcplain/actions/runs/{day}",
    }


def jobs(**changes: str | None) -> list[dict[str, Any]]:
    """Return the jobs of the tests, all green except the changes; None removes a job, _ stands for a dash"""

    results: dict[str, str | None] = dict.fromkeys([*ci_check.REQUIRED_JOBS, "bench"], "success")
    results.update({name.replace("_", "-"): value for name, value in changes.items()})
    return [
        {"id": number, "name": name, "status": "completed", "conclusion": value}
        for number, (name, value) in enumerate(results.items())
        if value is not None
    ]


def github(
    benches: list[dict[str, Any]], test_jobs: list[dict[str, Any]] | None = None, extra: int = 0, size: int = 100
) -> Callable[[str], Any]:
    """Return a fake GitHub: one push run of the tests for any commit, the given jobs and benches, in pages of a given size"""

    listed = jobs()
    if test_jobs is not None:
        listed = test_jobs

    def fetch(path: str) -> Any:
        """Answer one page"""

        page = int(re.search(r"&page=(\d+)$|\?page=(\d+)$", path).group(1))
        if path.startswith("/workflows/tests.yml/"):
            sha = re.search(r"head_sha=([0-9a-f]{40})", path).group(1)
            assert "event=push" in path and "branch=main" in path
            key, items = "workflow_runs", [bench(sha, "push", "success", 1)]
        elif path.startswith("/runs/"):
            key, items = "jobs", listed
        else:
            assert path.startswith("/workflows/bench.yml/runs?branch=main&")
            key, items = "workflow_runs", benches
        total = len(items)
        if key == "workflow_runs" and items is benches:
            total += extra
        return {"total_count": total, key: items[(page - 1) * size : page * size]}

    return fetch


def decision(fetch: Callable[[str], Any], history: list[str] | None = None) -> tuple[int, str]:
    """Return the exit code and the whole text shown for the first commit of a history"""

    commits = HISTORY
    if history is not None:
        commits = history
    code, lines = ci_check.decide(commits[0], commits, fetch)
    return code, "\n".join(lines)


def test_a_green_commit_passes_and_names_its_proof() -> None:
    """The required jobs and the push bench of the commit are green"""

    code, text = decision(github([bench(CODE, "push", "success", 7)]), [CODE, OLD])
    assert code == ci_check.GREEN
    assert f"proof given by {CODE}" in text


@pytest.mark.parametrize("name", ci_check.REQUIRED_JOBS)
@pytest.mark.parametrize("result", ["failure", "cancelled", "skipped", None])
def test_a_required_job_missing_or_not_green_refuses(name: str, result: str | None) -> None:
    """Each required job must exist and be green"""

    changed = jobs(**{name.replace("-", "_"): result})
    code, text = decision(github([bench(DOCS, "push", "success", 7)], changed))
    assert code == ci_check.REFUSED
    assert name in text


def test_the_unit_tests_of_the_bench_never_replace_the_bench() -> None:
    """A job of the tests is called bench too: red it refuses, green it proves nothing about the real bench"""

    assert decision(github([bench(DOCS, "push", "success", 7)], jobs(bench="failure")))[0] == ci_check.REFUSED
    assert decision(github([]))[0] == ci_check.REFUSED


@pytest.mark.parametrize("result", ["failure", "cancelled", "timed_out", None])
def test_a_push_bench_that_is_not_green_refuses(result: str | None) -> None:
    """A red, cancelled or unfinished push bench of the commit refuses, even when a manual one is green later"""

    runs = [bench(DOCS, "push", result, 7), bench(DOCS, "workflow_dispatch", "success", 8), bench(CODE, "push", "success", 6)]
    assert decision(github(runs))[0] == ci_check.REFUSED


def test_a_docs_commit_on_a_code_commit_with_a_red_bench_is_refused() -> None:
    """The docs commit has no push bench: the red one of the code commit under it counts, not the green one further back"""

    runs = [bench(CODE, "push", "failure", 7), bench(OLD, "push", "success", 6)]
    code, text = decision(github(runs))
    assert code == ci_check.REFUSED
    assert CODE in text and "failure" in text


def test_a_docs_commit_on_a_green_code_commit_passes_and_names_the_code_commit() -> None:
    """The proof comes from the nearest ancestor with a push bench, and the text says which one"""

    runs = [bench(CODE, "push", "success", 7), bench(OLD, "push", "failure", 6)]
    code, text = decision(github(runs))
    assert code == ci_check.GREEN
    assert f"proof given by {CODE}" in text and "no push bench of its own" in text


def test_no_push_bench_in_the_whole_history_refuses() -> None:
    """A green scheduled bench, or the push bench of an unrelated commit, is no proof"""

    runs = [bench(DOCS, "schedule", "success", 14), bench("f" * 40, "push", "success", 7)]
    code, text = decision(github(runs))
    assert code == ci_check.REFUSED
    assert "no push bench" in text


@pytest.mark.parametrize("event", ["schedule", "workflow_dispatch"])
@pytest.mark.parametrize("commit", [DOCS, CODE])
def test_a_red_scheduled_or_manual_bench_asks_with_its_date(event: str, commit: str) -> None:
    """The bench of Monday may be red because of a package: a warning with its date, and a separate exit code"""

    runs = [bench(CODE, "push", "success", 7), bench(commit, event, "failure", 14)]
    code, text = decision(github(runs))
    assert code == ci_check.RED_SCHEDULE
    assert "WARNING" in text and event in text and "2026-12-14" in text


def test_only_the_last_finished_scheduled_bench_asks_but_every_one_is_shown() -> None:
    """A red one followed by a green one is shown, not asked; a running one hides nothing"""

    base = [bench(DOCS, "push", "success", 7), bench(DOCS, "schedule", "failure", 14)]
    code, text = decision(github([*base, bench(DOCS, "schedule", "success", 21)]))
    assert code == ci_check.GREEN
    assert "2026-12-14T05:17:00Z: failure" in text
    code, text = decision(github([*base, bench(DOCS, "schedule", None, 21)]))
    assert code == ci_check.RED_SCHEDULE
    assert "in_progress" in text


def test_a_scheduled_bench_from_before_the_proof_no_longer_counts() -> None:
    """A red Monday followed by a fix with a green push bench does not ask anything"""

    runs = [bench(CODE, "push", "success", 15), bench(OLD, "schedule", "failure", 14)]
    assert decision(github(runs))[0] == ci_check.GREEN


def test_dependabot_is_never_read() -> None:
    """Only two workflows are asked for, on main; a red pull request bench of Dependabot changes nothing"""

    seen: list[str] = []
    answers = github([bench(DOCS, "push", "success", 7), bench(DOCS, "pull_request", "failure", 14)])

    def spy(path: str) -> Any:
        """Note the path, then answer"""

        seen.append(path)
        return answers(path)

    assert decision(spy)[0] == ci_check.GREEN
    assert len(seen) == 3
    assert all("tests.yml" in path or "bench.yml" in path or path.startswith("/runs/") for path in seen)


def test_every_page_is_read() -> None:
    """The proof may be on the last page"""

    runs = [bench(DOCS, "schedule", "success", day) for day in range(8, 28)] + [bench(CODE, "push", "failure", 7)]
    code, text = decision(github(runs, size=5))
    assert code == ci_check.REFUSED
    assert "push bench" in text and CODE in text


def test_a_total_that_does_not_match_refuses() -> None:
    """GitHub announces more runs than it gives: a red one may be missing"""

    code, text = decision(github([bench(DOCS, "push", "success", 7)], extra=1))
    assert code == ci_check.REFUSED
    assert "1 read, 2 announced" in text


def test_a_run_given_twice_does_not_complete_the_total() -> None:
    """The same run on two pages hides another one: refused"""

    run = bench(DOCS, "push", "success", 7)
    assert decision(github([run, run]))[0] == ci_check.REFUSED


@pytest.mark.parametrize("answer", [None, [], {}, "x", {"total_count": 1}, {"total_count": "1", "workflow_runs": []}, {"message": "limit"}])
def test_an_unreadable_answer_refuses(answer: Any) -> None:
    """Anything but the expected JSON refuses, without a traceback"""

    code, text = decision(lambda path: answer)
    assert code == ci_check.REFUSED
    assert "refused" in text


@pytest.mark.parametrize("error", [OSError("no network"), TimeoutError(), ValueError("not JSON")])
def test_an_unreachable_github_refuses(error: Exception) -> None:
    """A network error, a timeout or a body that is not JSON refuses"""

    def fetch(path: str) -> Any:
        """Fail like the network"""

        raise error

    assert decision(fetch)[0] == ci_check.REFUSED


def test_a_history_of_another_commit_refuses() -> None:
    """The history on the standard input must start with the commit to deploy"""

    fetch = github([bench(CODE, "push", "success", 7)])
    assert ci_check.decide(DOCS, [CODE, OLD], fetch)[0] == ci_check.REFUSED
    assert ci_check.decide(DOCS, [], fetch)[0] == ci_check.REFUSED


def test_the_required_jobs_exist_in_the_tests_workflow() -> None:
    """A renamed job would block every deploy: the names follow tests.yml, and the bench listens to main"""

    text = (REPOSITORY / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
    for name in ci_check.REQUIRED_JOBS:
        assert f"\n  {name}:\n" in text, name
