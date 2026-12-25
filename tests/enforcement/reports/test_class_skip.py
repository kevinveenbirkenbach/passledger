import unittest

from tests.enforcement.reports import PYTHON, Suite

PASSED = '<testcase classname="tests.test_a.B" name="test_y"/><testcase classname="tests.test_b.C" name="test_z"/>'
SKIPPED = '<testcase classname="" name="{name}"><skipped type="skip" message="no tool"/></testcase>'


class ClassSkipTest(unittest.TestCase):
    def setUp(self):
        self.suite = Suite(self, PYTHON, {"tests/test_a.py": "", "tests/test_b.py": ""})

    def test_a_class_skipped_in_its_set_up_records_no_pass_for_its_file(self):
        self.suite.record(PASSED + SKIPPED.format(name="setUpClass (tests.test_a.A)"))
        self.assertEqual(self.suite.repo.select(), ["tests/test_a.py"])

    def test_a_skip_that_names_no_class_counts_for_nothing(self):
        self.suite.record(PASSED + SKIPPED.format(name="tests.test_a"))
        self.assertEqual(self.suite.repo.select(), [])
