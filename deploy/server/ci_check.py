"""Decide whether the CI allows a deploy of one commit, from the public GitHub API: called by deploy.sh only

Usage: git rev-list --first-parent <sha> | python3 -I deploy/server/ci_check.py <sha>
Exit code: 0 green, 3 a scheduled or manual bench is red (deploy.sh asks for a word), anything else refuses.
"""

import json
import sys
import urllib.request
from collections.abc import Callable
from http.client import HTTPException
from typing import Any

API = "https://api.github.com/repos/DavidLengelle/mcplain/actions"
REQUIRED_JOBS: tuple[str, ...] = ("engine", "api", "web", "auth", "postgres-roles", "atelier-image")
GREEN = 0
REFUSED = 1
RED_SCHEDULE = 3
Fetch = Callable[[str], Any]


class Refused(Exception):
    """The CI does not prove that the commit may be deployed"""


def github(path: str) -> Any:
    """Read one page of the public GitHub API, without any token"""

    request = urllib.request.Request(API + path, headers={"Accept": "application/vnd.github+json", "User-Agent": "deploy"})
    with urllib.request.urlopen(request, timeout=30) as answer:
        return json.load(answer)


def read_all(fetch: Fetch, path: str, key: str) -> list[dict[str, Any]]:
    """Read every page of a list, and refuse it unless the total announced by GitHub was really read"""

    items: list[dict[str, Any]] = []
    page = 1
    while True:
        answer = fetch(f"{path}per_page=100&page={page}")
        total = answer["total_count"]
        items.extend(answer[key])
        if len(items) >= total or not answer[key]:
            break
        page += 1
    if len({item["id"] for item in items}) != total or len(items) != total:
        raise Refused(f"incomplete answer of GitHub: {len(items)} read, {total} announced ({key})")
    return items


def is_green(run: dict[str, Any]) -> bool:
    """Tell whether a run or a job is finished and successful"""

    return run["status"] == "completed" and run["conclusion"] == "success"


def state(run: dict[str, Any]) -> str:
    """Return the conclusion of a finished run, or its status"""

    return str(run["conclusion"] or run["status"])


def latest(runs: list[dict[str, Any]]) -> dict[str, Any]:
    """Return the run that started last"""

    return max(runs, key=lambda run: run["run_started_at"])


def check_tests(sha: str, fetch: Fetch) -> str:
    """Refuse unless the tests of the push of this commit on main hold every required job and nothing red"""

    path = f"/workflows/tests.yml/runs?branch=main&event=push&head_sha={sha}&"
    runs = [run for run in read_all(fetch, path, "workflow_runs") if run["head_sha"] == sha and run["event"] == "push"]
    if not runs:
        raise Refused("no run of the tests for this commit: only the last commit of a push to main has one")
    jobs = read_all(fetch, f"/runs/{latest(runs)['id']}/jobs?", "jobs")
    names = {job["name"] for job in jobs}
    missing = [name for name in REQUIRED_JOBS if name not in names]
    red = [f"{job['name']} ({state(job)})" for job in jobs if not is_green(job)]
    if missing or red:
        raise Refused(f"tests: missing {', '.join(missing) or 'none'}; not green {', '.join(red) or 'none'}")
    return f"tests: {len(jobs)} jobs green, the {len(REQUIRED_JOBS)} required ones included"


def check_bench(ancestors: list[str], fetch: Fetch) -> tuple[int, list[str]]:
    """Refuse unless the nearest commit with a push bench is green, then look at the scheduled and manual ones since it"""

    runs = read_all(fetch, "/workflows/bench.yml/runs?branch=main&", "workflow_runs")
    pushed = [run for run in runs if run["event"] == "push"]
    benched = {run["head_sha"] for run in pushed}
    proof = next((commit for commit in ancestors if commit in benched), None)
    if proof is None:
        raise Refused("no push bench on this commit nor on any commit before it")
    run = latest([run for run in pushed if run["head_sha"] == proof])
    if not is_green(run):
        raise Refused(f"push bench of {proof}: {state(run)}")
    lines = [f"push bench: green, proof given by {proof} ({run['run_started_at']})"]
    if proof != ancestors[0]:
        lines.append("this commit has no push bench of its own: the proof comes from the nearest commit before it that has one")
    since = ancestors[: ancestors.index(proof) + 1]
    others = [run for run in runs if run["event"] in ("schedule", "workflow_dispatch") and run["head_sha"] in since]
    others.sort(key=lambda run: run["run_started_at"])
    lines.extend(f"{run['event']} bench of {run['run_started_at']}: {state(run)}" for run in others)
    finished = [run for run in others if run["status"] == "completed"]
    if not finished or is_green(finished[-1]):
        return GREEN, lines
    last = finished[-1]
    lines.extend(
        [
            "=" * 72,
            f"WARNING: the last {last['event']} bench is NOT green ({state(last)}), on {last['run_started_at']}",
            "The latest versions of the listed packages may have changed, or the engine may be wrong. Read it first:",
            str(last["html_url"]),
            "=" * 72,
        ]
    )
    return RED_SCHEDULE, lines


def decide(sha: str, ancestors: list[str], fetch: Fetch) -> tuple[int, list[str]]:
    """Return the exit code and the lines to show; any doubt or unreadable answer refuses"""

    try:
        if not ancestors or ancestors[0] != sha:
            raise Refused("the history given on the standard input does not start with this commit")
        tests = check_tests(sha, fetch)
        code, lines = check_bench(ancestors, fetch)
    except Refused as error:
        return REFUSED, [f"refused: {error}"]
    except (OSError, HTTPException, ValueError, LookupError, TypeError, AttributeError) as error:
        return REFUSED, [f"refused: GitHub does not answer or its answer is unreadable ({type(error).__name__})"]
    return code, [tests, *lines]


def main() -> int:
    """Read the commit and its history, print the decision and return the exit code"""

    if len(sys.argv) != 2:
        print("ci-check: usage: git rev-list --first-parent <sha> | ci_check.py <sha>", file=sys.stderr)
        return REFUSED
    code, lines = decide(sys.argv[1], sys.stdin.read().split(), github)
    for line in lines:
        print(f"ci-check: {line}", file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
