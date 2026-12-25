from __future__ import annotations

import os

from passledger.config import CONFIG_FILE, Config, ConfigError, inside
from passledger.fingerprint import Inputs
from passledger.gitfs import worktree_blobs, worktree_links
from passledger.imports.tree import Tree
from passledger.patterns import matching, select, text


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


def suite_tests(config: Config, inputs: Inputs) -> list[str]:
    """
    Args:
        config: the repository's configuration.
        inputs: the inputs of the working tree.

    Returns:
        The test files of any suite that reach a file inside the repository, sorted.
    """
    globs = {glob for suite in config.suites.values() for glob in suite.tests}
    return [test for test in select(globs, inputs.files) if inside(config.root, config.root / test)]


def covers_findings(inputs: Inputs, tests: list[str]) -> list[str]:
    """
    Args:
        inputs: the inputs of the working tree.
        tests: the files `suite_tests` lists.

    Returns:
        One line per `covers:` value of any suite's test that matches no file,
        and per line of such a test that names `covers:` but is no directive.
    """
    findings = []
    for test in tests:
        findings += [
            f"{test}:{number}: names covers: but is no directive; write a recognised prefix, covers: and its values on one line"
            for number in inputs.covers(test).misspelled
        ]
        for value in inputs.covers(test).values():
            if not inputs.matches((value,)):
                findings.append(f"{test}: covers: {value} matches no file")
    return findings


def self_findings(config: Config, inputs: Inputs, tests: list[str]) -> list[str]:
    """
    Args:
        config: the repository's configuration.
        inputs: the inputs of the working tree.
        tests: the files `suite_tests` lists.

    Returns:
        One line per test file of any suite whose `covers:` values, globs and
        expressions included, match only the test itself, which always
        counts, the links it passes and the file it reaches included, unless
        `self-exempt` matches its text, sorted by test file.
    """
    return [
        f"{test}: covers: names only the test itself, which always counts; name the files it reads or imports"
        for test in tests
        if (values := tuple(inputs.covers(test).values()))
        and (matched := set(inputs.matches(values)))
        and matched <= inputs.tree.inputs({test})
        and not (config.self_exempt is not None and config.self_exempt.search(_text(config, test)))
    ]


def _matches_nothing(values: tuple[str, ...], ordered: tuple[str, ...]) -> bool:
    return next(matching(values, ordered), None) is None


def default_findings(inputs: Inputs, tests: list[str]) -> list[str]:
    """
    Args:
        inputs: the inputs of the working tree.
        tests: the files `suite_tests` lists.

    Returns:
        One line per test file of any suite without `covers:` whose first
        matching default rule fills in inputs that match no file, judged
        once per distinct set of inputs by a check that stops at the first
        match, sorted by test file.
    """
    defaults = {test: values for test in tests if not inputs.covers(test).values() and (values := inputs.patterns(test))}
    empty = {values: _matches_nothing(values, inputs.ordered) for values in set(defaults.values())}
    return [
        f"{test}: its default rule's inputs {' '.join(values)} match no file; fix the rule or declare covers:"
        for test, values in defaults.items()
        if empty[values]
    ]


def require_findings(config: Config, inputs: Inputs, tests: list[str]) -> list[str]:
    """
    Args:
        config: the repository's configuration.
        inputs: the inputs of the working tree.
        tests: the test files of every suite, sorted.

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
        for test in select(globs, tests)
        if inputs.selects_every(inputs.patterns(test)) and not inputs.covers(test).reasoned()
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
    tests = suite_tests(config, inputs)
    found += covers_findings(inputs, tests) + self_findings(config, inputs, tests)
    return found + default_findings(inputs, tests) + require_findings(config, inputs, tests)
