import unittest

from tests._repo import Repo
from tests.enforcement.modules import ANYWHERE

TESTS = {"tests/app/__init__.py": "", "tests/app/core/__init__.py": ""}
CODE = {"app/__init__.py": "", "app/util.py": "", "app/core/__init__.py": "import app.dep\n", "app/dep.py": ""}
TEST = "tests/app/core/unit/test_x.py"


class TwinPackageTest(unittest.TestCase):
    def assert_selects(self, files, change, selected):
        repo = Repo({"conftest.py": "", TEST: "import app.util\n", **CODE, **files}, ANYWHERE)
        self.addCleanup(repo.close)
        self.assertEqual(repo.select_after(change), selected)

    def test_a_package_of_the_code_named_like_one_above_the_test_counts(self):
        self.assert_selects(TESTS, {"app/core/__init__.py": "X = 1\n"}, [TEST])

    def test_what_that_package_imports_counts(self):
        self.assert_selects(TESTS, {"app/dep.py": "X = 1\n"}, [TEST])

    def test_a_folder_above_the_test_that_is_no_package_names_nothing(self):
        self.assert_selects({"tests/app/__init__.py": ""}, {"app/core/__init__.py": "X = 1\n"}, [])

    def test_a_bare_folder_of_the_code_named_like_one_above_the_test_counts(self):
        self.assert_selects({**TESTS, "tests/app/core/unit/__init__.py": ""}, {"app/core/unit/notes.txt": ""}, [TEST])

    def test_the_code_counts_from_the_repository_root_without_a_conftest_there(self):
        repo = Repo({TEST: "import app.util\n", **CODE, **TESTS}, ANYWHERE.replace("[[tool", 'python-roots = ["src"]\n[[tool', 1))
        self.addCleanup(repo.close)
        self.assertEqual(repo.select_after({"app/core/__init__.py": "X = 1\n"}), [TEST])

    def test_a_folder_whose_initializer_is_a_dead_link_starts_the_name_too(self):
        test = "tests/out/app/core/unit/test_x.py"
        repo = Repo({"conftest.py": "", test: "import app.util\n", **CODE, "tests/out/app/__init__.py": "", "tests/out/app/core/__init__.py": ""}, ANYWHERE)
        self.addCleanup(repo.close)
        (repo.root / "tests/out/__init__.py").symlink_to("missing.py")
        repo.commit("link")
        self.assertEqual(repo.select_after({"app/core/__init__.py": "X = 1\n"}), [test])

    def test_a_link_of_the_code_to_the_test_counts(self):
        test = "tests/app/core/test_x.py"
        repo = Repo({"conftest.py": "import app.util\n", test: "", **CODE, **TESTS}, ANYWHERE)
        self.addCleanup(repo.close)
        link = repo.root / "app/core/test_x.py"
        link.symlink_to("../../tests/app/core/test_x.py")
        repo.commit("link")
        repo.pass_selected()
        self.assertEqual(repo.select(), [])
        link.unlink()
        self.assertEqual(repo.select(), [test])

    def test_a_folder_named_like_the_initializer_beside_it_counts(self):
        self.assert_selects({"tests/a-b/__init__.py": "", "tests/a-b/test_b.py": ""}, {"tests/a-b/__init__/__init__.py": ""}, ["tests/a-b/test_b.py"])
