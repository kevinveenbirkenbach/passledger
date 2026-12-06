import tempfile
import unittest
from pathlib import Path

from passledger.junit import results

REPORT = """<testsuites>
  <testsuite name="pytest">
    <testcase classname="tests.test_a" name="t1" time="1.0"/>
    <testcase classname="tests.test_a.Case" name="t2" time="2.0"/>
    <testcase classname="tests.test_b" name="t1" time="1.0"><skipped/></testcase>
  </testsuite>
  <testsuite name="php" file="{root}/tests/XTest.php">
    <testcase name="t" time="0.5"><failure/></testcase>
  </testsuite>
  <testsuite name="node">
    <testcase name="t" file="tests/y.test.js" time="0.25"/>
    <testcase classname="unknown" name="t"/>
  </testsuite>
</testsuites>
"""


class JunitTest(unittest.TestCase):
    def test_cases_are_folded_per_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report = root / "r.xml"
            report.write_text(REPORT.format(root=root), encoding="utf-8")
            known = ["tests/test_a.py", "tests/test_b.py", "tests/XTest.php", "tests/y.test.js"]
            by_file = results([report], known, root)
        summary = {path: (r.passed, r.cases, r.duration) for path, r in by_file.items()}
        self.assertEqual(
            summary,
            {
                "tests/test_a.py": (True, 2, 3.0),
                "tests/test_b.py": (False, 1, 1.0),
                "tests/XTest.php": (False, 1, 0.5),
                "tests/y.test.js": (True, 1, 0.25),
            },
        )
