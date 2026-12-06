from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

NOT_PASSED = {"failure", "error", "skipped"}


@dataclass
class FileResult:
    passed: bool = True
    cases: int = 0
    duration: float = 0.0


def _dotted(path: str) -> str:
    return str(PurePosixPath(path).with_suffix("")).replace("/", ".")


def _owner(case: ET.Element, parents: dict[ET.Element, ET.Element], known: list[str], root: Path) -> str | None:
    node: ET.Element | None = case
    while node is not None:
        file = node.get("file")
        if file:
            path = Path(file)
            if path.is_absolute():
                try:
                    return path.relative_to(root).as_posix()
                except ValueError:
                    return None
            return PurePosixPath(file).as_posix()
        node = parents.get(node)
    classname = case.get("classname", "")
    matches = [p for p in known if classname == _dotted(p) or classname.startswith(_dotted(p) + ".")]
    return max(matches, key=len) if matches else None


def results(reports: Iterable[Path], known: list[str], root: Path) -> dict[str, FileResult]:
    """
    Args:
        reports: JUnit XML files of one or more runners.
        known: the repository-relative test files the run was given, used to
            place a test case that names no file by its `classname`.
        root: the repository root, to relativise absolute `file` attributes.

    Returns:
        One result per test file: passed only when every case of it passed;
        a failed, errored or skipped case fails the whole file.
    """
    by_file: dict[str, FileResult] = {}
    for report in reports:
        tree = ET.parse(report)
        parents = {child: parent for parent in tree.iter() for child in parent}
        for case in tree.iter("testcase"):
            owner = _owner(case, parents, known, root)
            if owner is None:
                continue
            result = by_file.setdefault(owner, FileResult())
            result.cases += 1
            result.duration += float(case.get("time") or 0)  # nocheck: clean.default-value -- a runner that omits time adds no duration, which only orders runs
            if any(child.tag in NOT_PASSED for child in case):
                result.passed = False
    return by_file
