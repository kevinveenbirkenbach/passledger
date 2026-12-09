from __future__ import annotations

import math
import posixpath
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

NOT_PASSED = {"failure", "error", "skipped"}
FAILED = {"failure", "error"}
FAILED_COUNTERS = ("failures", "errors")
SUITES = {"testsuite", "testsuites"}
Placed = tuple[str, ET.Element, bool]


@dataclass
class FileResult:
    passed: bool = True
    cases: int = 0
    duration: float = 0.0


def _dotted(path: str) -> str:
    return str(PurePosixPath(path).with_suffix("")).replace("/", ".")


def _relative(file: str, root: Path) -> str | None:
    path = Path(file)
    if path.is_absolute():
        bases = [base for base in (root, root.resolve()) if path.is_relative_to(base)]
        if not bases:
            return None
        file = path.relative_to(bases[0]).as_posix()
    return posixpath.normpath(PurePosixPath(file).as_posix())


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
        passed; a failed, errored or skipped case fails the whole file and
        every file holding a case of the same `classname` in any report
        given, as an inherited test filed under its base file shares the
        child's classname. A passing case without `file` whose `classname`
        fits several known files counts for none of them. A failure no known
        file owns, on a test suite itself, in its failure counters (negative
        counters count as zero), on a case placed outside `known` or on a
        case whose `file`, enclosing suite `file` and `classname` name
        different files, as for an inherited test, or whose `classname` fits
        several known files, fails every known file, a known file no case
        names included, as for a collection error.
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
            total.cases += result.cases
            total.duration += result.duration
    _fail_shared_classnames(by_file, placed)
    for path in known if unowned else ():
        by_file.setdefault(path, FileResult()).passed = False
    return by_file


def _report(report: Path, known: list[str], root: Path) -> tuple[dict[str, FileResult], list[Placed], bool]:
    tree = ET.parse(report)
    by_file, placed, orphan_failure = _cases(tree, known, root)
    return by_file, placed, orphan_failure or any(_failed_suite(suite) for suite in tree.iter() if suite.tag in SUITES)


def _cases(tree: ET.ElementTree, known: list[str], root: Path) -> tuple[dict[str, FileResult], list[Placed], bool]:
    parents = {child: parent for parent in tree.iter() for child in parent}
    planned = set(known)
    by_file: dict[str, FileResult] = {}
    placed: list[Placed] = []
    orphan_failure = False
    for case in tree.iter("testcase"):
        failed = any(child.tag in NOT_PASSED for child in case)
        owner, split = _place(case, parents, known, root)
        orphan_failure = orphan_failure or (failed and (split or owner not in planned))
        if owner in planned:
            placed.append((owner, case, failed))
            result = by_file.setdefault(owner, FileResult())
            result.cases += 1
            result.duration += _duration(case)
            result.passed = result.passed and not failed
    return by_file, placed, orphan_failure


def _fail_shared_classnames(by_file: dict[str, FileResult], placed: list[Placed]) -> None:
    classes: dict[str, set[str]] = {}
    for owner, case, _ in placed:
        classes.setdefault(case.get("classname", ""), set()).add(owner)
    failing = {case.get("classname", "") for _, case, failed in placed if failed} - {""}
    for owner in {owner for classname in failing for owner in classes[classname]}:
        by_file[owner].passed = False


def _failed_suite(suite: ET.Element) -> bool:
    if any(child.tag in FAILED for child in suite):
        return True
    counted = sum(_count(suite.get(name)) for name in FAILED_COUNTERS)
    failing = sum(1 for case in suite.iter("testcase") if any(child.tag in FAILED for child in case))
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
