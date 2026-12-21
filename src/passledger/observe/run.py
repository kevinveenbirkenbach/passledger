from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import NamedTuple

from passledger.config import PYTHONPATH, Config
from passledger.gitfs import environment
from passledger.observe.recorder import REPORT_ENV, ROOT_ENV

PLUGINS = ("-p", "passledger.observe", "-p", "no:xdist", "-p", "no:cacheprovider")
DROPPED = frozenset({"PYTEST_ADDOPTS"})
EXIT_REASONS = {1: "failed", 5: "no tests"}
OUTPUT_TAIL = 2000


class Recording(NamedTuple):
    """
    Args:
        accesses: repository-relative path to the kinds of access the test
            file's run made: `read`, `list`, `stat` or `write`.
        reasons: why the run cannot be recorded, each with a few details;
            empty when it can.
        ignored: label of each allowlisted probe to how many of its events
            the recording ignored.
        output: the end of the runner's output when the run cannot be recorded.
        globs: the globs a file discovery helper announced around a walk
            it ended, whose listings and stats they replace.
    """

    accesses: dict[str, tuple[str, ...]]
    reasons: dict[str, list[str]]
    ignored: dict[str, int]
    output: str
    globs: tuple[str, ...]


def record(config: Config, suite: str, tests: list[str]) -> dict[str, Recording]:
    """
    Args:
        config: the repository's configuration.
        suite: the suite whose runner arguments the test files run with.
        tests: repository-relative Python test files of the suite.

    Returns:
        The recording of each test file, each run by pytest in its own fresh
        interpreter, the one running passledger, with the suite's runner
        arguments plus the recorder plugin and without xdist, the cache
        provider and `PYTEST_ADDOPTS`, an empty fresh `PYTHONPYCACHEPREFIX`
        and `PYTHONDONTWRITEBYTECODE=1`, so every module loads from its source;
        `PYTHONPATH`, when set, is the configuration's root-relative form,
        since pytest runs in the root.
    """
    argv = [sys.executable, "-m", "pytest", *PLUGINS, *config.suites[suite].runner_args]
    base = {key: value for key, value in environment(config.root).items() if key not in DROPPED}
    if PYTHONPATH in base:
        base[PYTHONPATH] = dict(config.relative_env)[PYTHONPATH]
    return {test: _record(config.root, argv, base, test) for test in tests}


def _record(root: Path, argv: list[str], base: dict[str, str], test: str) -> Recording:
    with tempfile.TemporaryDirectory(prefix="passledger-observe-") as scratch:
        report = Path(scratch) / "report.json"
        cache = Path(scratch) / "pycache"
        cache.mkdir()
        env = {**base, "PYTHONPYCACHEPREFIX": str(cache), "PYTHONDONTWRITEBYTECODE": "1", ROOT_ENV: str(root), REPORT_ENV: str(report)}
        done = subprocess.run(
            [*argv, str(root / test)], cwd=root, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
        )
        return _parsed(report, done.returncode, os.fsdecode(done.stdout)[-OUTPUT_TAIL:])


def _parsed(report: Path, returncode: int, output: str) -> Recording:
    if not report.is_file():
        return Recording({}, {"no report": [f"pytest exited with {returncode} before the session ended"]}, {}, output, ())
    try:
        return _read(report, returncode, output)
    except (KeyError, TypeError, ValueError, AttributeError, RecursionError) as exc:
        return Recording({}, {"error": [f"malformed recording report: {exc!r}"[:OUTPUT_TAIL]]}, {}, output, ())


def _read(report: Path, returncode: int, output: str) -> Recording:
    data = json.loads(report.read_text(encoding="utf-8"))
    reasons: dict[str, list[str]] = data["reasons"]
    status = data["exitstatus"]
    if status:
        reasons.setdefault(EXIT_REASONS[status] if status in EXIT_REASONS else "error", []).append(f"pytest exit status {status}")
    if returncode != status:
        reasons.setdefault("error", []).append(f"pytest exited with {returncode} after exit status {status}")
    calls = sum(count for outcome, count in data["outcomes"].items() if outcome.startswith("call "))
    if calls < data["collected"]:
        reasons.setdefault("no calls", []).append(f"{calls} of {data['collected']} collected cases called")
    accesses = {path: tuple(kinds) for path, kinds in data["accesses"].items()}
    return Recording(accesses, reasons, data["ignored"], output if reasons else "", tuple(data.get("globs", ())))
