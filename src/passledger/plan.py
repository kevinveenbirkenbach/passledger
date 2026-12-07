from __future__ import annotations

import os
import shlex
import subprocess
from dataclasses import dataclass, field

from passledger.config import LEDGER_ENV, Config
from passledger.fingerprint import Fingerprinter, Inputs
from passledger.gitfs import (
    commit_blobs,
    commit_links,
    rev,
    through_links,
    worktree_blobs,
    worktree_links,
)
from passledger.ledger import Ledger
from passledger.patterns import select


@dataclass
class Selection:
    selected: dict[str, str] = field(default_factory=dict)
    cached: int = 0
    proven: int = 0
    total: int = 0


def candidates(config: Config, suite: str, files: set[str], scope: list[str]) -> list[str]:
    """
    Args:
        config: the repository's configuration.
        suite: a suite name of `[[tool.passledger.suite]]`.
        files: every path of the working tree.
        scope: paths or directories the caller limits the run to; empty means all.

    Returns:
        The suite's test files inside the scope, sorted.
    """
    if suite not in config.suites:
        raise KeyError(f"unknown suite {suite!r}; configured: {sorted(config.suites)}")
    tests = select(config.suites[suite], files)
    if not scope:
        return tests
    prefixes = [s.rstrip("/") for s in scope]
    return [t for t in tests if any(t == p or t.startswith(p + "/") for p in prefixes)]


def current(config: Config, suite: str, scope: list[str]) -> dict[str, str]:
    """
    Args:
        config: the repository's configuration.
        suite: the suite to fingerprint.
        scope: paths the run is limited to; empty means the whole suite.

    Returns:
        The working tree's fingerprint of every candidate test.
    """
    tracked = worktree_blobs(config.root)
    fingerprinter = _fingerprinter(config, tracked, worktree_links(config.root, tracked))
    return {test: fingerprinter.of(test) for test in candidates(config, suite, set(tracked), scope)}


def _fingerprinter(config: Config, blobs: dict[str, str], links: dict[str, str]) -> Fingerprinter:
    files = through_links(blobs, links)
    return Fingerprinter(Inputs(config, set(files), links), files, config.salt_env)


def _base(config: Config) -> Fingerprinter | None:
    sha = rev(config.root, config.base) if config.base else None
    if not sha or not config.base_proof:
        return None
    argv = [token.replace("{sha}", sha) for token in shlex.split(config.base_proof)]
    env = {**os.environ, LEDGER_ENV: str(config.ledger)}
    if subprocess.run(argv, cwd=config.root, env=env, check=False).returncode != 0:
        return None
    return _fingerprinter(config, commit_blobs(config.root, sha), commit_links(config.root, sha))


def plan(config: Config, ledger: Ledger, suite: str, scope: list[str], run_all: bool) -> Selection:
    """
    Args:
        config: the repository's configuration.
        ledger: the pass ledger.
        suite: the suite to plan.
        scope: paths the run is limited to; empty means the whole suite.
        run_all: select every candidate, as CI does.

    Returns:
        The selected test files with their fingerprints. A test is skipped
        when the ledger holds a pass for its fingerprint, or when its
        fingerprint equals the one at the configured base and the base proof
        command accepts that base commit; the command runs only when the
        ledger leaves a test to run. The base fingerprint resolves its inputs
        and symbolic links over the base commit's files, so a deleted,
        renamed or retargeted input breaks the equality.
    """
    fingerprints = current(config, suite, scope)
    selection = Selection(total=len(fingerprints))
    if run_all:
        selection.selected = fingerprints
        return selection
    passed = ledger.passed(fingerprints.values())
    selection.cached = sum(fp in passed for fp in fingerprints.values())
    pending = {test: fp for test, fp in fingerprints.items() if fp not in passed}
    base = _base(config) if pending else None
    for test, fingerprint in pending.items():
        if base is not None and base.of(test) == fingerprint:
            selection.proven += 1
        else:
            selection.selected[test] = fingerprint
    return selection
