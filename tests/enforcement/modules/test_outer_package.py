import unittest

from tests._repo import Repo
from tests.enforcement.modules import ANYWHERE

INSIDE = "def test_a():\n    import helpers\n\n    assert helpers.X == 1\n"
FILES = {"svc/tests/__init__.py": "", "svc/tests/unit/test_a.py": INSIDE, "svc/helpers.py": "X = 1\n"}
SELECTED = ["svc/tests/unit/test_a.py"]


class OuterPackageTest(unittest.TestCase):
    def assert_edit_selects(self, files, path, selected):
        repo = Repo(FILES | files, ANYWHERE)
        self.addCleanup(repo.close)
        self.assertEqual(repo.select_after({path: "X = 2\n"}), selected)

    def test_a_module_beside_a_package_above_the_folder_of_the_test_counts(self):
        self.assert_edit_selects({}, "svc/helpers.py", SELECTED)

    def test_a_new_module_beside_such_a_package_counts(self):
        optional = "def test_a():\n    try:\n        import plugins\n    except ImportError:\n        pass\n"
        self.assert_edit_selects({"svc/tests/unit/test_a.py": optional}, "svc/plugins.py", SELECTED)

    def test_without_such_a_package_it_is_no_input(self):
        repo = Repo({path: text for path, text in FILES.items() if not path.endswith("__init__.py")}, ANYWHERE)
        self.addCleanup(repo.close)
        repo.pass_selected()
        repo.write({"svc/helpers.py": "X = 2\n"})
        self.assertEqual(repo.select(), [])
