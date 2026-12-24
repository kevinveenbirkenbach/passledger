import unittest

from tests.enforcement.reports import PYTHON, Suite

FILES = {"tests/test_a.py": "", "tests/test_b.py": ""}
PASSED = '<testcase classname="tests.test_a" name="test_x"/><testcase classname="tests.test_b" name="test_y"/>'
ERROR = '<testcase classname="tests.test_b" name="test_y"><error message="{message}">left behind</error></testcase>'
TEARDOWNS = ("failed on teardown with &quot;AssertionError: left behind&quot;", "test teardown failure")


class TeardownTest(unittest.TestCase):
    def setUp(self):
        self.suite = Suite(self, PYTHON, FILES)

    def test_an_error_in_the_teardown_of_a_wide_fixture_records_no_pass(self):
        for message in TEARDOWNS:
            with self.subTest(message):
                self.suite.record(PASSED + ERROR.format(message=message))
                self.assertEqual(self.suite.repo.select(), sorted(FILES))

    def test_an_error_in_a_setup_counts_for_its_own_file(self):
        self.suite.record(PASSED + ERROR.format(message="failed on setup with &quot;boom&quot;"))
        self.assertEqual(self.suite.repo.select(), ["tests/test_b.py"])
