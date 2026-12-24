import unittest

from tests.enforcement.reports import GOOGLETEST, Suite

CASE = '<testcase name="Adds" file="{file}" line="3" status="{status}" result="{result}" time="0." classname="Calc">{child}</testcase>'
KEPT = {
    "a failure": ("run", "completed", '<failure message="boom" type=""/>'),
    "an error": ("run", "completed", '<error message="boom"/>'),
    "a skip": ("run", "completed", '<skipped message=""/>'),
    "a skip by result": ("run", "skipped", ""),
    "a disabled case": ("notrun", "suppressed", ""),
    "a completed case that did not run": ("notrun", "completed", ""),
    "the two values swapped": ("completed", "run", ""),
}


class GoogleTestTest(unittest.TestCase):
    def setUp(self):
        self.suite = Suite(self, GOOGLETEST, {"tests/calc_test.cc": "TEST(Calc, Adds) {}\n"})

    def record(self, status, result, child):
        self.suite.record(CASE.format(file="tests/calc_test.cc", status=status, result=result, child=child))

    def test_a_case_that_ran_to_its_end_records_a_pass(self):
        self.record("run", "completed", "")
        self.assertEqual(self.suite.repo.select(), [])

    def test_a_case_that_failed_or_did_not_run_records_none(self):
        for name, values in KEPT.items():
            with self.subTest(name):
                self.record(*values)
                self.assertEqual(self.suite.repo.select(), ["tests/calc_test.cc"])
