from __future__ import annotations

import os
import time
import unittest

from tests._repo import Repo

CONFIG = """
[tool.passledger]
ledger = ".ledger/ledger.sqlite3"

[[tool.passledger.suite]]
name = "unit"
tests = ["{tests}"]
"""
GOOGLETEST = CONFIG.format(tests="tests/*_test.cc")
PHP = CONFIG.format(tests="tests/*Test.php")
PYTHON = CONFIG.format(tests="tests/test_*.py")


class Suite:
    """
    Args:
        case: the test case that owns the fixture repository.
        config: its `pyproject.toml`.
        files: its files.
    """

    def __init__(self, case: unittest.TestCase, config: str, files: dict[str, str]) -> None:
        self.case = case
        self.repo = Repo(files, config)
        case.addCleanup(self.repo.close)

    def record(self, cases: str) -> None:
        plan, report = self.repo.root / "build" / "plan.json", self.repo.root / "build" / "unit.xml"
        self.repo.select("--plan", str(plan))
        report.write_text(f"<testsuites><testsuite>{cases}</testsuite></testsuites>", encoding="utf-8")
        later = time.time_ns() + 10**9
        os.utime(report, ns=(later, later))
        code, _, err = self.repo.run("record", "--suite", "unit", "--plan", str(plan), str(report))
        self.case.assertEqual(code, 0, err)
