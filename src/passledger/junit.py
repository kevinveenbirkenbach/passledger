from __future__ import annotations

import math
import os
import posixpath
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import dropwhile
from pathlib import Path, PurePosixPath

NOT_PASSED = {"failure", "error", "skipped"}
FAILED = {"failure", "error"}
FAILED_COUNTERS = ("failures", "errors")
SUITES = {"testsuite", "testsuites"}
Placed = tuple[str, ET.Element, str]


@dataclass
class FileResult:
    passed: bool = True
    failed: bool = False
    cases: int = 0
    duration: float = 0.0


def _dotted(path: str) -> str:
    return str(PurePosixPath(path).with_suffix("")).replace("/", ".")


def _relative(file: str, root: Path) -> str | None:
    path = Path(file)
    if path.is_absolute():
        real = root.resolve()
        pairs = [(path, root), (path, real), (Path(os.path.realpath(path)), real)]
        inside = [(candidate, base) for candidate, base in pairs if candidate.is_relative_to(base)]
        if not inside:
            return None
        candidate, base = inside[0]
        file = candidate.relative_to(base).as_posix()
    return posixpath.normpath(PurePosixPath(file).as_posix())


def _misrooted(case: ET.Element, owner: str | None, planned: set[str]) -> bool:
    if case.get("classname", "").startswith("."):
        return True
    return owner is not None and owner.startswith("../") and "/".join(dropwhile("..".__eq__, owner.split("/"))) in planned


def _file_owners(case: ET.Element, parents: dict[ET.Element, ET.Element], root: Path) -> list[str | None]:
    owners: list[str | None] = []
    node: ET.Element | None = case
    while node is not None:
        if file := node.get("file"):
            owners.append(_relative(file, root))
        node = parents.get(node)
    return owners


def _class_owners(case: ET.Element, known: list[str]) -> list[str]:
    classname = case.get("classname", "")
    return [p for p in known if classname == _dotted(p) or classname.startswith(_dotted(p) + ".")]


def _place(
    case: ET.Element, parents: dict[ET.Element, ET.Element], known: list[str], root: Path
) -> tuple[str | None, bool]:
    owners = _file_owners(case, parents, root)
    matches = _class_owners(case, known)
    by_class = max(matches, key=len) if matches else None
    ambiguous = len(matches) > 1
    if not owners:
        return (None if ambiguous else by_class), ambiguous
    owner, *enclosing = owners
    return owner, ambiguous or by_class not in (None, owner) or any(other != owner for other in enclosing)


def results(reports: Iterable[Path], known: list[str], root: Path) -> dict[str, FileResult]:
    """
    Args:
        reports: JUnit XML files of one or more runners.
        known: the repository-relative test files the run was given, used to
            place a test case that names no file by its `classname`.
        root: the repository root, to relativise absolute `file` attributes.

    Returns:
        One result per known test file: passed only when every case of it
        passed; a failed, errored or skipped case takes the pass from the
        whole file and from every file holding a case of the same
        `classname` in any report given, as an inherited test filed under
        its base file shares the child's classname, and a failed or errored
        one also marks those files failed. A passing case without `file`
        whose `classname` fits several known files counts for none of them,
        and a skipped case no single known file owns, such as an inherited
        test filed under its base file, takes the pass from every known
        file its `file` attributes or `classname` name; one that names none,
        such as a module-level skip, counts for nothing. A failure no known
        file owns, on a test suite itself, in its failure counters (negative
        counters count as zero), on a case placed outside `known` or on a
        case whose `file`, enclosing suite `file` and `classname` name
        different files, as for an inherited test, or whose `classname` fits
        several known files, fails and marks failed every known file, a
        known file no case names included, as for a collection error, and so
        does a case of a runner rooted below the repository root: a relative
        `file` above the root that names a known file after its leading
        `..`, or a `classname` starting with a dot, as pytest writes one for
        a file above its root.
    """
    by_file: dict[str, FileResult] = {}
    placed: list[Placed] = []
    unowned = False
    for report in reports:
        found, cases, failed = _report(report, known, root)
        placed += cases
        unowned = unowned or failed
        for path, result in found.items():
            total = by_file.setdefault(path, FileResult())
            total.passed = total.passed and result.passed
            total.failed = total.failed or result.failed
            total.cases += result.cases
            total.duration += result.duration
    _fail_shared_classnames(by_file, placed)
    for path in known if unowned else ():
        result = by_file.setdefault(path, FileResult())
        result.passed, result.failed = False, True
    return by_file


def _report(report: Path, known: list[str], root: Path) -> tuple[dict[str, FileResult], list[Placed], bool]:
    try:
        tree = ET.parse(report)
    except (ET.ParseError, LookupError, ValueError) as exc:
        raise ET.ParseError(f"{report} is no JUnit XML: {exc}") from exc
    by_file, placed, orphan_failure = _cases(tree, known, root)
    return by_file, placed, orphan_failure or any(_failed_suite(suite) for suite in tree.iter() if suite.tag in SUITES)


def _cases(tree: ET.ElementTree, known: list[str], root: Path) -> tuple[dict[str, FileResult], list[Placed], bool]:
    parents = {child: parent for parent in tree.iter() for child in parent}
    planned = set(known)
    by_file: dict[str, FileResult] = {}
    placed: list[Placed] = []
    orphan_failure = False
    for case in tree.iter("testcase"):
        outcome = _outcome(case)
        owner, split = _place(case, parents, known, root)
        stray = split or owner not in planned
        orphan_failure |= _orphan(case, owner, planned, stray, outcome)
        if owner in planned:
            placed.append((owner, case, outcome))
            _tally(by_file.setdefault(owner, FileResult()), case, outcome)
        if stray and outcome == "skipped":
            for other in _named_by(case, parents, known, root):
                by_file.setdefault(other, FileResult()).passed = False
    return by_file, placed, orphan_failure


def _orphan(case: ET.Element, owner: str | None, planned: set[str], stray: bool, outcome: str) -> bool:
    return (stray and outcome == "failed") or _misrooted(case, owner, planned)


def _tally(result: FileResult, case: ET.Element, outcome: str) -> None:
    result.cases += 1
    result.duration += _duration(case)
    result.passed = result.passed and outcome == "passed"
    result.failed = result.failed or outcome == "failed"


def _named_by(case: ET.Element, parents: dict[ET.Element, ET.Element], known: list[str], root: Path) -> set[str]:
    return (set(_file_owners(case, parents, root)) | set(_class_owners(case, known))) & set(known)


def _outcome(case: ET.Element) -> str:
    tags = {child.tag for child in case}
    if tags & FAILED:
        return "failed"
    return "skipped" if tags & NOT_PASSED else "passed"


def _fail_shared_classnames(by_file: dict[str, FileResult], placed: list[Placed]) -> None:
    classes: dict[str, set[str]] = {}
    for owner, case, _ in placed:
        classes.setdefault(case.get("classname", ""), set()).add(owner)
    for outcome in ("skipped", "failed"):
        named = {case.get("classname", "") for _, case, got in placed if got == outcome} - {""}
        for owner in {owner for classname in named for owner in classes[classname]}:
            by_file[owner].passed = False
            by_file[owner].failed = by_file[owner].failed or outcome == "failed"


def _failed_suite(suite: ET.Element) -> bool:
    if any(child.tag in FAILED for child in suite):
        return True
    counted = sum(_count(suite.get(name)) for name in FAILED_COUNTERS)
    failing = sum(1 for case in suite.iter("testcase") for child in case if child.tag in FAILED)
    return counted > failing


def _count(value: str | None) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _duration(case: ET.Element) -> float:
    try:
        value = float(case.get("time"))
    except (TypeError, ValueError):
        return 0.0
    return value if math.isfinite(value) and value > 0 else 0.0
