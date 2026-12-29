from __future__ import annotations

import shlex
import subprocess
from dataclasses import dataclass, field

from passledger.config import LEDGER_ENV, Config, ConfigError
from passledger.fingerprint import ALWAYS, Fingerprinter, Inputs
from passledger.gitfs import (
    commit_blobs,
    commit_links,
    environment,
    rev,
    worktree_blobs,
    worktree_links,
)
from passledger.imports.tree import Tree
from passledger.ledger import Ledger
from passledger.patterns import select

SUITE_ENV = "PASSLEDGER_SUITE"
STDERR = 2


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
        raise ConfigError(f"unknown suite {suite!r}; configured: {sorted(config.suites)}")
    tests = select(config.suites[suite].tests, files)
    if not scope or "." in scope:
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
    fingerprinter = _fingerprinter(config, suite, Tree(tracked, worktree_links(config.root, tracked), config.root, True))
    return {test: fingerprinter.of(test) for test in candidates(config, suite, set(tracked), scope)}


def _fingerprinter(config: Config, suite: str, tree: Tree) -> Fingerprinter:
    return Fingerprinter(Inputs(config, tree), tree.blobs, config.salt_env, suite)


def _proves(config: Config, suite: str, sha: str) -> bool:
    try:
        tokens = shlex.split(config.base_proof)
    except ValueError as exc:
        raise ConfigError(f"base-proof is no command line: {exc}") from exc
    argv = [token.replace("{sha}", sha).replace("{suite}", suite) for token in tokens]
    if not argv:
        raise ConfigError("base-proof names no command")
    env = {**environment(config.root), LEDGER_ENV: str(config.ledger), SUITE_ENV: suite}
    try:
        proof = subprocess.run(argv, cwd=config.root, env=env, stdin=subprocess.DEVNULL, stdout=STDERR, check=False)
        return proof.returncode == 0
    except (OSError, ValueError) as exc:
        raise ConfigError(f"base-proof cannot run {argv[0]!r}: {exc}") from exc


def _base(config: Config, suite: str) -> Fingerprinter | None:
    try:
        sha = rev(config.root, config.base) if config.base else None
    except ValueError as exc:
        raise ConfigError(f"git cannot read the base {config.base!r}: {exc}") from exc
    if not sha or not config.base_proof or not _proves(config, suite, sha):
        return None
    return _fingerprinter(config, suite, Tree(commit_blobs(config.root, sha), commit_links(config.root, sha), config.root, False))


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
        command accepts that base commit, unless the ledger saw the test fail
        under that fingerprint; the command runs only when the ledger leaves
        such a test to run that is not one passledger always runs. The base fingerprint resolves its inputs and
        symbolic links over the base commit's files, so a deleted, renamed or
        retargeted input breaks the equality.
    """
    fingerprints = current(config, suite, scope)
    selection = Selection(total=len(fingerprints))
    if run_all:
        selection.selected = fingerprints
        return selection
    passed = ledger.passed(fingerprints.values())
    selection.cached = sum(fp in passed for fp in fingerprints.values())
    pending = {test: fp for test, fp in fingerprints.items() if fp not in passed}
    _prove(config, suite, pending, ledger.failed(pending.values()), selection)
    return selection


def _prove(config: Config, suite: str, pending: dict[str, str], failed: set[str], selection: Selection) -> None:
    provable = {fingerprint for fingerprint in pending.values() if not fingerprint.startswith(ALWAYS)} - failed
    base = _base(config, suite) if provable else None
    for test, fingerprint in pending.items():
        if base is not None and fingerprint in provable and base.of(test) == fingerprint:
            selection.proven += 1
        else:
            selection.selected[test] = fingerprint
