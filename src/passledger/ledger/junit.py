from __future__ import annotations

import math
import os
import posixpath
import re
import sys
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import dropwhile
from pathlib import Path, PurePosixPath

COUNTED = {"failure", "error"}
FAILED = COUNTED | {"flakyFailure", "flakyError", "rerunFailure", "rerunError"}
NOT_PASSED = FAILED | {"skipped", "warning"}
FAILED_COUNTERS = ("failures", "errors")
SUITES = {"testsuite", "testsuites"}
STATE_ATTRIBUTES = ("status", "result")
PASSING_STATES = frozenset({"", "pass", "passed", "success", "succeeded", "ok", "run"})
COMPLETED = {"status": "run", "result": "completed"}
FIXTURE_CLASS = re.compile(r"\(([\w.]+)\)$")
FAILED_STATES = frozenset({"fail", "failed", "failure", "error", "errored"})
Placed = tuple[str, ET.Element, str]


class _Refusing(ET.TreeBuilder):
    def doctype(self, name: str, pubid: str | None, system: str | None) -> None:
        raise ET.ParseError(f"declares the document type {name!r}, which no JUnit report needs")


class _Classes:
    """
    Args:
        known: the repository-relative test files of the run.
    """

    def __init__(self, known: list[str]) -> None:
        self.planned = set(known)
        self.index: dict[str, list[str]] = {}
        for path in known:
            self.index.setdefault(_dotted(path), []).append(path)
        self.depth = max((dotted.count(".") + 1 for dotted in self.index), default=0)

    def owners(self, classname: str) -> list[str]:
        """
        Args:
            classname: the `classname` of a test case.

        Returns:
            The known files whose dotted path is that `classname` or a
            dot-separated start of it, looked up per start, so a case costs
            the depth of the deepest known file, not the number of files.
        """
        parts = classname.split(".", self.depth)
        starts = (".".join(parts[:depth]) for depth in range(1, min(len(parts), self.depth) + 1))
        return [path for start in starts for path in self.index.get(start, [])]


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
        inside = _inside(path, root)
        if inside is None:
            return None
        file = inside
    return posixpath.normpath(PurePosixPath(file).as_posix())


def _inside(path: Path, root: Path) -> str | None:
    real = Path(os.path.realpath(root))
    for base in (root, real):
        if path.is_relative_to(base):
            return path.relative_to(base).as_posix()
    resolved = Path(os.path.realpath(path))
    return resolved.relative_to(real).as_posix() if resolved.is_relative_to(real) else None


def _misrooted(owner: str | None, planned: set[str]) -> bool:
    return owner is not None and owner.startswith("../") and "/".join(dropwhile("..".__eq__, owner.split("/"))) in planned


def _file_owners(case: ET.Element, parents: dict[ET.Element, ET.Element], root: Path) -> list[str | None]:
    owners: list[str | None] = []
    node: ET.Element | None = case
    while node is not None:
        if file := node.get("file"):
            owners.append(_relative(file, root))
        node = parents.get(node)
    return owners


def _place(
    case: ET.Element, parents: dict[ET.Element, ET.Element], classes: _Classes, root: Path
) -> tuple[str | None, bool]:
    owners = _file_owners(case, parents, root)
    matches = classes.owners(case.get("classname", ""))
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
        file its `file` attributes, its `classname` or the class in brackets
        at the end of its `name`, as unittest-xml-reporting writes the
        `setUpClass` that skipped, name; one that names none, such as a
        module-level skip of pytest, counts for nothing. A failure no known
        file owns, on a test suite itself, in its failure counters (negative
        counters count as zero), on a case placed outside `known` or on a
        case whose `file`, enclosing suite `file` and `classname` name
        different files, as for an inherited test, or whose `classname` fits
        several known files, or an `error` whose message names a teardown,
        since pytest files that of a session or package fixture under the
        last case of the run, fails and marks failed every known file, a
        known file no case names included, as for a collection error, and so
        does a case of a runner rooted below the repository root, whose
        relative `file` above the root names a known file after its leading
        `..`. A rerun failure or error of Surefire, `flakyFailure`,
        `flakyError`, `rerunFailure` or `rerunError`, counts as a failure,
        and so does a `status` or `result` attribute naming one; any other
        value of either attribute than one that names a pass or a run takes
        the pass as a skip does, apart from the `result` `completed` beside
        the `status` `run`, as GoogleTest writes them for a case that ran, and so does a `warning`, with which PHPUnit
        up to 9 marks a warned case or a class without a test. A report declaring a document type is no
        JUnit XML, so no entity it declares ever reaches a result.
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
            total.duration = _sum(total.duration, result.duration)
    _fail_shared_classnames(by_file, placed)
    for path in known if unowned else ():
        result = by_file.setdefault(path, FileResult())
        result.passed, result.failed = False, True
    return by_file


def _report(report: Path, known: list[str], root: Path) -> tuple[dict[str, FileResult], list[Placed], bool]:
    try:
        tree = ET.parse(report, ET.XMLParser(target=_Refusing()))
    except (ET.ParseError, LookupError, ValueError) as exc:
        raise ET.ParseError(f"{report} is no JUnit XML: {exc}") from exc
    by_file, placed, orphan_failure = _cases(tree, _Classes(known), root)
    return by_file, placed, orphan_failure or _failed_suites(tree)


def _cases(tree: ET.ElementTree, classes: _Classes, root: Path) -> tuple[dict[str, FileResult], list[Placed], bool]:
    parents = {child: parent for parent in tree.iter() for child in parent}
    planned = classes.planned
    by_file: dict[str, FileResult] = {}
    placed: list[Placed] = []
    orphan_failure = False
    for case in tree.iter("testcase"):
        outcome = _outcome(case)
        owner, split = _place(case, parents, classes, root)
        stray = split or owner not in planned
        orphan_failure |= _orphan(owner, planned, stray, outcome) or _torn_down(case)
        if owner in planned:
            placed.append((owner, case, outcome))
            _tally(by_file.setdefault(owner, FileResult()), case, outcome)
        if stray and outcome == "skipped":
            for other in _named_by(case, parents, classes, root):
                by_file.setdefault(other, FileResult()).passed = False
    return by_file, placed, orphan_failure


def _orphan(owner: str | None, planned: set[str], stray: bool, outcome: str) -> bool:
    return (stray and outcome == "failed") or _misrooted(owner, planned)


def _torn_down(case: ET.Element) -> bool:
    return any("teardown" in child.get("message", "").lower() for child in case if child.tag == "error")


def _tally(result: FileResult, case: ET.Element, outcome: str) -> None:
    result.cases += 1
    result.duration = _sum(result.duration, _duration(case))
    result.passed = result.passed and outcome == "passed"
    result.failed = result.failed or outcome == "failed"


def _sum(total: float, more: float) -> float:
    return min(total + more, sys.float_info.max)


def _named_by(case: ET.Element, parents: dict[ET.Element, ET.Element], classes: _Classes, root: Path) -> set[str]:
    named = [case.get("classname", ""), *FIXTURE_CLASS.findall(case.get("name", ""))]
    return set(_file_owners(case, parents, root)).union(*map(classes.owners, named)) & classes.planned


def _outcome(case: ET.Element) -> str:
    tags = {child.tag for child in case}
    states = {name: value for name in STATE_ATTRIBUTES if (value := (case.get(name) or "").strip().lower())}
    if tags & FAILED or FAILED_STATES.intersection(states.values()):
        return "failed"
    ran = states == COMPLETED or PASSING_STATES.issuperset(states.values())
    return "passed" if ran and not tags & NOT_PASSED else "skipped"


def _fail_shared_classnames(by_file: dict[str, FileResult], placed: list[Placed]) -> None:
    classes: dict[str, set[str]] = {}
    for owner, case, _ in placed:
        classes.setdefault(case.get("classname", ""), set()).add(owner)
    for outcome in ("skipped", "failed"):
        named = {case.get("classname", "") for _, case, got in placed if got == outcome} - {""}
        for owner in {owner for classname in named for owner in classes[classname]}:
            by_file[owner].passed = False
            by_file[owner].failed = by_file[owner].failed or outcome == "failed"


def _failed_suites(tree: ET.ElementTree) -> bool:
    failing: dict[ET.Element, int] = {}
    for node in reversed(list(tree.iter())):
        own = sum(child.tag in COUNTED for child in node) if node.tag == "testcase" else 0
        failing[node] = own + sum(failing[child] for child in node)
        if node.tag in SUITES and _failed_suite(node, failing[node]):
            return True
    return False


def _failed_suite(suite: ET.Element, failing: int) -> bool:
    if any(child.tag in FAILED for child in suite):
        return True
    return sum(_count(suite.get(name)) for name in FAILED_COUNTERS) > failing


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
