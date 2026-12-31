import unittest

from tests._repo import Repo
from tests.enforcement.modules import CONFIG, TEST


class PackageBesideTest(unittest.TestCase):
    def assert_new_file_selects(self, path, selected):
        repo = Repo({"tests/conftest.py": "", "tests/test_a.py": ""}, CONFIG.format(extra=""))
        self.addCleanup(repo.close)
        self.assertEqual(repo.select_after({path: ""}), selected)

    def test_a_new_package_named_like_the_test_beside_it_counts(self):
        self.assert_new_file_selects("tests/test_a/__init__.py", TEST)

    def test_a_new_package_named_like_a_conftest_beside_it_counts(self):
        self.assert_new_file_selects("tests/conftest/__init__.py", TEST)

    def test_a_new_folder_of_that_name_without_an_initializer_is_no_input(self):
        self.assert_new_file_selects("tests/test_a/data.txt", [])
