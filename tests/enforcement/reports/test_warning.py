import unittest

from tests.enforcement.reports import PHP, Suite

SUITE = '<testsuite name="NoneTest" file="{file}" tests="1" errors="0" warnings="1" failures="0" skipped="0">{case}</testsuite>'
CASES = {
    "a case that added a warning": '<testcase name="testWarn" classname="NoneTest" file="{file}"><warning type="PHPUnit\\Framework\\Warning">careful</warning></testcase>',
    "a class without a test": '<testcase name="Warning"><warning type="PHPUnit\\Framework\\Warning">No tests found in class "NoneTest".</warning></testcase>',
}
PASSED = '<testcase name="testOk" classname="NoneTest" file="{file}"/>'


class WarningTest(unittest.TestCase):
    def setUp(self):
        self.suite = Suite(self, PHP, {"tests/NoneTest.php": "<?php\n"})

    def record(self, case):
        self.suite.record(SUITE.replace("{case}", case).format(file=self.suite.repo.root / "tests/NoneTest.php"))

    def test_a_phpunit_warning_records_no_pass(self):
        for name, case in CASES.items():
            with self.subTest(name):
                self.record(PASSED + case)
                self.assertEqual(self.suite.repo.select(), ["tests/NoneTest.php"])

    def test_the_same_report_without_the_warning_records_one(self):
        self.record(PASSED)
        self.assertEqual(self.suite.repo.select(), [])
