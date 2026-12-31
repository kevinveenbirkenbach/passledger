from __future__ import annotations

import os
from collections import Counter
from pathlib import Path, PurePosixPath
from typing import NamedTuple

from passledger.config import Config, inside
from passledger.fingerprint import Inputs, Needs
from passledger.gitfs import worktree_blobs, worktree_links
from passledger.imports.tree import Tree
from passledger.observe.propose import Proposer, Requirement, reduced, rendered
from passledger.observe.run import Recording, record
from passledger.patterns import reasoned
from passledger.plan import candidates

EVERY_FILE = ("**",)


class Result(NamedTuple):
    """
    Args:
        test: a repository-relative test file.
        reasons: why its run cannot be recorded, each with a few details;
            empty when it can.
        values: the covers values its recording proposes; under a check, the
            values of the directive that would fix its inputs, or nothing
            when they hold every read.
        outside: under a check, the proposed values its inputs do not cover.
    """

    test: str
    reasons: dict[str, list[str]]
    values: tuple[str, ...]
    outside: tuple[str, ...]


class Observation(NamedTuple):
    """
    Args:
        results: one per observed test file, in path order.
        ignored: label of each allowlisted probe to how many of its events
            the recordings ignored.
        passed_over: the Python test files of the scope left unobserved:
            those whose inputs are narrower than every file or whose covers
            line gives a reason, or under a check those whose inputs select
            every file, which no read can leave.
    """

    results: list[Result]
    ignored: Counter[str]
    passed_over: tuple[str, ...]


def observe(config: Config, suite: str, scope: list[str], check: bool) -> Observation:
    """
    Args:
        config: the repository's configuration.
        suite: the suite to observe.
        scope: paths the run is limited to; empty means the whole suite.
        check: check the test files with narrower inputs instead of
            proposing for those whose inputs select every file.

    Returns:
        A recording of every chosen Python test file of the suite, turned
        into covers values, the globs its file discovery helpers announced
        among them: a proposal for a test file whose effective
        inputs, its covers values or else its default rule, select every
        file and whose covers line gives no reason, or under a check whether a recorded read lies outside the
        inputs a test file declares; a test file whose recording proposes
        nothing beyond its own inputs is proposed the repository modules its
        own imports name, its package `__init__.py` files only when it names
        nothing else, and its own path only when it imports no repository
        file, which `lint` then fails unless `self-exempt` matches it.
    """
    tracked = worktree_blobs(config.root)
    inputs = Inputs(config, Tree(tracked, worktree_links(config.root, tracked), config.root, True))
    tests = [test for test in candidates(config, suite, inputs.files, scope) if test.endswith(".py") and inside(config.root, config.root / test)]
    chosen = [test for test in tests if _chosen(inputs, test, check)]
    recordings = record(config, suite, chosen)
    inputs.forget_disk()
    proposer = Proposer(inputs, recordings.values())
    results = [_result(proposer, test, recording, check) for test, recording in recordings.items()]
    ignored = sum((Counter(recording.ignored) for recording in recordings.values()), Counter())
    return Observation(results, ignored, tuple(test for test in tests if test not in recordings))


def _chosen(inputs: Inputs, test: str, check: bool) -> bool:
    every = inputs.selects_every(inputs.patterns(test))
    if check:
        return not every
    return every and not reasoned(inputs.config.root / test)


def _result(proposer: Proposer, test: str, recording: Recording, check: bool) -> Result:
    reasons = recording.reasons or proposer.reasons(recording.accesses)
    if reasons:
        return Result(test, reasons, EVERY_FILE if check else (), ())
    needs = proposer.inputs.of(test)
    requirements = proposer.requirements(recording.accesses, set(needs.own))
    if check:
        return _checked(proposer, test, requirements, recording.globs, needs)
    values = proposer.proposal(requirements, recording.globs) or rendered({(path, False) for path in _imported(proposer.inputs, test)})
    return Result(test, {}, tuple(values if values else rendered({(test, False)})), ())


def _checked(proposer: Proposer, test: str, requirements: set[Requirement], globs: tuple[str, ...], needs: Needs) -> Result:
    outside = proposer.uncovered(requirements, needs)
    loose = proposer.unheld(globs, needs)
    fix = tuple(proposer.fix(needs, outside, loose)) if outside or loose else ()
    return Result(test, {}, fix, tuple(sorted({*rendered(reduced(outside)), *loose})))


def _imported(inputs: Inputs, test: str) -> set[str]:
    own = inputs.tree.inputs({test})
    sources = {(path, target) for path in inputs.graph.imported(test) if (target := _stored(inputs, path, own))}
    modules = {target for path, target in sources if PurePosixPath(path).name != "__init__.py"}
    return modules or {target for _, target in sources}


def _stored(inputs: Inputs, path: str, own: set[str]) -> str | None:
    target = inputs.tree.resolve(path)[0] if path.endswith(".py") else None
    return target if target is not None and target in inputs.files and target not in own else None


def proposed(observation: Observation) -> list[Result]:
    """
    Args:
        observation: what `observe` found while proposing.

    Returns:
        The results whose proposal is narrower than every file, the ones
        `--write` declares.
    """
    return [result for result in observation.results if not result.reasons and result.values != EVERY_FILE]


def writable(root: Path, observation: Observation) -> dict[Path, tuple[str, ...]]:
    """
    Args:
        root: the repository root.
        observation: what `observe` found while proposing.

    Returns:
        The values `--write` declares, by file: one that several observed
        test paths reach through links takes the values of all of them, and
        none while one of them has no narrower proposal or was passed over.
    """
    narrower = proposed(observation)
    values: dict[Path, set[str]] = {}
    for result in narrower:
        values.setdefault(Path(os.path.realpath(root / result.test)), set()).update(result.values)
    unobserved = [result.test for result in observation.results if result not in narrower]
    kept = {Path(os.path.realpath(root / test)) for test in (*unobserved, *observation.passed_over)}
    return {path: tuple(sorted(found)) for path, found in values.items() if path not in kept}


def lines(observation: Observation, check: bool) -> list[str]:
    """
    Args:
        observation: what `observe` found.
        check: whether it checked rather than proposed.

    Returns:
        One line per proposal or unrecordable test file, or under a check per
        test file that fails it, ending in the directive that would fix it.
    """
    found = []
    for result in observation.results:
        if check and not result.values:
            continue
        line = f"{result.test}: {_finding(result, check)}"
        found.append(f"{line}; fix: # covers: {' '.join(result.values)}" if check else line)
    return found


def _finding(result: Result, check: bool) -> str:
    if result.reasons:
        details = "; ".join(f"{reason} ({items[0]})" for reason, items in sorted(result.reasons.items()))
        return f"unrecordable: {details}"
    if check:
        return f"reads outside its inputs: {' '.join(result.outside)}"
    return f"covers: {' '.join(result.values)}"


def summary(observation: Observation, suite: str, check: bool) -> str:
    """
    Args:
        observation: what `observe` found.
        suite: the suite it observed.
        check: whether it checked rather than proposed.

    Returns:
        The counts of the run, every ignored probe with its events included.
    """
    results = observation.results
    unrecordable = sum(1 for result in results if result.reasons)
    if check:
        outside = sum(1 for result in results if result.outside)
        head = f"checked {len(results)} test files: {outside} read outside their inputs, {unrecordable} unrecordable"
    else:
        head = f"observed {len(results)} test files: {len(proposed(observation))} narrower proposals, {unrecordable} unrecordable"
    probes = ", ".join(f"{label} {count}" for label, count in sorted(observation.ignored.items()))
    ignored = f"{sum(observation.ignored.values())} ignored probe events" + (f" ({probes})" if probes else "")
    return f"passledger: {suite}: {head}, {len(observation.passed_over)} passed over; {ignored}"
