from __future__ import annotations

import os

from passledger.config import CONFIG_FILE, Config, ConfigError, inside
from passledger.fingerprint import Inputs
from passledger.gitfs import worktree_blobs, worktree_links
from passledger.imports.tree import Tree
from passledger.patterns import declared, matching, misspelled, reasoned, select, text


def _text(config: Config, path: str) -> str:
    return text(config.root / path) if inside(config.root, config.root / path) else ""


def _baseline(config: Config) -> set[str]:
    if config.baseline is None or not config.baseline.is_file():
        return set()
    try:
        lines = config.baseline.read_text(encoding="utf-8").splitlines()
    except ValueError as exc:
        raise ConfigError(f"{config.baseline} is no UTF-8 text: {exc}") from exc
    return {line.strip() for line in lines if line.strip()}


def _exempt(config: Config, path: str) -> bool:
    return config.exempt is not None and config.exempt.search(_text(config, path)) is not None


def _untested(config: Config, files: set[str]) -> tuple[list[str], set[str]]:
    findings, untested = [], set()
    for path in sorted(files):
        tests = [test for rule in config.mirrors for test in rule.expand(path)]
        if not tests:
            continue
        if _exempt(config, path):
            findings += [f"{path}: has the test {t} and an exemption; drop the exemption" for t in tests if t in files]
        elif any(t not in files for t in tests):
            untested.add(path)
    return findings, untested


def mirror_findings(config: Config, files: set[str]) -> list[str]:
    """
    Args:
        config: the repository's configuration.
        files: every path of the working tree.

    Returns:
        One line per source without its mirrored test that is neither exempt
        nor in the baseline, per source carrying both a test and the
        exemption marker, and per baseline entry that needs no entry, since
        its source has a test by now, carries the exemption marker, matches
        no mirror rule or no longer exists.
    """
    findings, untested = _untested(config, files)
    baseline = _baseline(config)
    findings += [f"{path}: no test at its mirrored path" for path in sorted(untested - baseline)]
    findings += [
        f"{os.path.relpath(config.baseline, config.root)}: {path} is listed but needs no entry: it has a test, is exempt, "
        "matches no mirror rule or no longer exists; drop the line"
        for path in sorted(baseline - untested)
    ]
    return findings


def covers_findings(config: Config, files: set[str]) -> list[str]:
    """
    Args:
        config: the repository's configuration.
        files: every path of the working tree.

    Returns:
        One line per `covers:` value of any suite's test that matches no file,
        and per line of such a test that names `covers:` but is no directive.
    """
    findings = []
    ordered = sorted(files)
    tests = select({glob for suite in config.suites.values() for glob in suite.tests}, files)
    for test in (test for test in tests if inside(config.root, config.root / test)):
        findings += [
            f"{test}:{number}: names covers: but is no directive; write a recognised prefix, covers: and its values on one line"
            for number in misspelled(config.root / test)
        ]
        for value in declared(config.root / test):
            if next(matching((value,), ordered), None) is None:
                findings.append(f"{test}: covers: {value} matches no file")
    return findings


def self_findings(config: Config, inputs: Inputs) -> list[str]:
    """
    Args:
        config: the repository's configuration.
        inputs: the inputs of the working tree.

    Returns:
        One line per test file of any suite whose `covers:` values, globs and
        expressions included, match only the test itself, which always
        counts, the links it passes and the file it reaches included, unless
        `self-exempt` matches its text, sorted by test file.
    """
    globs = {glob for suite in config.suites.values() for glob in suite.tests}
    return [
        f"{test}: covers: names only the test itself, which always counts; name the files it reads or imports"
        for test in select(globs, inputs.files)
        if inside(config.root, config.root / test)
        and (values := tuple(declared(config.root / test)))
        and (matched := set(inputs.matches(values)))
        and matched <= inputs.tree.inputs({test})
        and not (config.self_exempt is not None and config.self_exempt.search(_text(config, test)))
    ]


def _matches_nothing(values: tuple[str, ...], ordered: tuple[str, ...]) -> bool:
    return next(matching(values, ordered), None) is None


def _defaults(config: Config, inputs: Inputs) -> dict[str, tuple[str, ...]]:
    globs = {glob for suite in config.suites.values() for glob in suite.tests}
    tests = (test for test in select(globs, inputs.files) if inside(config.root, config.root / test) and not declared(config.root / test))
    return {test: values for test in tests if (values := inputs.patterns(test))}


def default_findings(config: Config, inputs: Inputs) -> list[str]:
    """
    Args:
        config: the repository's configuration.
        inputs: the inputs of the working tree.

    Returns:
        One line per test file of any suite without `covers:` whose first
        matching default rule fills in inputs that match no file, judged
        once per distinct set of inputs by a check that stops at the first
        match, sorted by test file.
    """
    defaults = _defaults(config, inputs)
    empty = {values: _matches_nothing(values, inputs.ordered) for values in set(defaults.values())}
    return [
        f"{test}: its default rule's inputs {' '.join(values)} match no file; fix the rule or declare covers:"
        for test, values in defaults.items()
        if empty[values]
    ]


def require_findings(config: Config, inputs: Inputs) -> list[str]:
    """
    Args:
        config: the repository's configuration.
        inputs: the inputs of the working tree.

    Returns:
        One line per test file of a suite with `require-covers` whose
        effective inputs, its covers values or else its default rule, select
        every file, unless a covers line of it gives a reason; a mirrored
        source, the import closure and the global inputs never make them
        narrower.
    """
    globs = {glob for suite in config.suites.values() if suite.require_covers for glob in suite.tests}
    return [
        f"{test}: its inputs select every file; declare the files it reads in covers:, or covers: ** reason: <why>"
        for test in select(globs, inputs.files)
        if inside(config.root, config.root / test) and inputs.selects_every(inputs.patterns(test)) and not reasoned(config.root / test)
    ]


def root_findings(config: Config, inputs: Inputs) -> list[str]:
    """
    Args:
        config: the repository's configuration.
        inputs: the inputs of the working tree.

    Returns:
        One line per `python-roots` entry of the configuration beneath whose
        directory, reached as written through links and `..` steps the way
        the kernel follows them, neither the working tree nor the disk holds
        a file, as for a misspelt root or a `..` after a missing directory,
        from which no import would resolve; a git-ignored generated module on
        disk counts, as imports load it.
    """
    return [
        f"{CONFIG_FILE}: python-roots entry {entry} holds no file; fix the entry"
        for entry in config.declared_roots
        if not _holds_files(inputs.tree, entry)
    ]


def global_findings(config: Config, inputs: Inputs) -> list[str]:
    """
    Args:
        config: the repository's configuration.
        inputs: the inputs of the working tree.

    Returns:
        One line per `global` value that matches no file, as one a rename
        leaves behind, since no change to the file it was meant for would
        select a test.
    """
    return [
        f"{CONFIG_FILE}: global value {value} matches no file; fix or drop the value"
        for value in config.global_inputs
        if _matches_nothing((value,), inputs.ordered)
    ]


def _holds_files(tree: Tree, entry: str) -> bool:
    if tree.beneath(entry):
        return True
    real, _ = tree.resolve(entry)
    return real is not None and tree.disk and any(files for _, _, files in os.walk(tree.root / real))


def findings(config: Config) -> list[str]:
    """
    Args:
        config: the repository's configuration.

    Returns:
        Every finding of `lint` over the working tree, one line each in the
        form `<path>: <message>` or `<path>:<line>: <message>`, the path
        relative to the repository root: the `python-roots` and the `global`
        findings, the mirror findings sorted by source, then the covers
        findings per test file, then the self-only covers, the default rule
        and the `require-covers` findings, each sorted by test file.
    """
    tracked = worktree_blobs(config.root)
    inputs = Inputs(config, Tree(tracked, worktree_links(config.root, tracked), config.root, True))
    found = root_findings(config, inputs) + global_findings(config, inputs) + mirror_findings(config, inputs.files)
    found += covers_findings(config, inputs.files) + self_findings(config, inputs)
    return found + default_findings(config, inputs) + require_findings(config, inputs)
