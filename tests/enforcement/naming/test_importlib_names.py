import unittest

from tests._repo import Repo
from tests.enforcement.naming import CONFIG

IMPORTLIB = f"""{CONFIG}
[tool.pytest.ini_options]
addopts = "--import-mode=importlib"
"""

FILES = {
    "src/app.py": "",
    "tests/helper.py": "",
    "tests/unit/test_a.py": "from tests.helper import X\n",
}
SELECTED = ["tests/unit/test_a.py"]


class ImportlibNamesTest(unittest.TestCase):
    def repository(self, files):
        repo = Repo(FILES | files, IMPORTLIB)
        self.addCleanup(repo.close)
        repo.pass_selected()
        self.assertEqual(repo.select(), [])
        return repo

    def test_a_module_named_from_the_root_counts_without_the_root_as_import_root(self):
        repo = self.repository({})
        repo.write({"tests/helper.py": "X = 1\n"})
        self.assertEqual(repo.select(), SELECTED)

    def test_a_module_of_that_name_in_an_import_of_a_source_counts(self):
        repo = self.repository({"src/app.py": "import tests.helper\n", "tests/unit/test_a.py": "import app\n"})
        repo.write({"tests/helper.py": "X = 1\n"})
        self.assertEqual(repo.select(), SELECTED)

    def test_a_new_module_of_that_name_counts(self):
        repo = self.repository({"tests/unit/test_a.py": "try:\n    import tests.extra\nexcept ImportError:\n    pass\n"})
        repo.write({"tests/extra.py": ""})
        self.assertEqual(repo.select(), SELECTED)

    def test_a_module_named_from_a_folder_with_its_own_pytest_configuration_counts(self):
        nested = {f"svc/{path}": text for path, text in FILES.items()} | {"svc/pytest.ini": "[pytest]\naddopts = --import-mode=importlib\n"}
        repo = Repo(nested, IMPORTLIB.replace('"tests/**', '"svc/tests/**'))
        self.addCleanup(repo.close)
        self.assertEqual(repo.select_after({"svc/tests/helper.py": "X = 1\n"}), ["svc/tests/unit/test_a.py"])

    def test_a_module_beside_that_folder_stays_no_input(self):
        repo = self.repository({"tests/unit/test_a.py": "try:\n    import helper\nexcept ImportError:\n    pass\n"})
        repo.write({"helper.py": "", "tests/helper.py": "X = 1\n"})
        self.assertEqual(repo.select(), [])

    def test_a_module_of_another_folder_in_the_root_counts(self):
        repo = Repo({"tests/helper.py": "", "spec/test_a.py": "from tests.helper import X\n", "src/app.py": ""}, IMPORTLIB.replace('"tests/**/', '"spec/'))
        self.addCleanup(repo.close)
        self.assertEqual(repo.select_after({"tests/helper.py": "X = 1\n"}), ["spec/test_a.py"])


class LibraryNameTest(unittest.TestCase):
    def assert_selected(self, test, files, change, selected):
        repo = Repo({"src/app.py": "", test: "from platform import plugins\n", **files}, IMPORTLIB.replace('"tests/**', '"**'))
        self.addCleanup(repo.close)
        self.assertEqual(repo.select_after(change), selected)

    def test_a_module_the_library_gets_from_the_folder_of_the_test_counts(self):
        test = "http/tests/test_a.py"
        self.assert_selected(test, {"http/client.py": ""}, {"http/client.py": "X = 1\n"}, [test])

    def test_a_new_module_in_a_folder_below_it_counts(self):
        test = "email/tests/test_a.py"
        self.assert_selected(test, {}, {"email/mime/text.py": ""}, [test])

    def test_a_module_the_library_has_none_of_stays_no_input(self):
        self.assert_selected("http/tests/test_a.py", {"http/notes.py": "", "test/test_json.py": ""}, {"http/notes.py": "X = 1\n"}, [])

    def test_a_source_python_cannot_load_stays_no_input(self):
        self.assert_selected("email/tests/test_a.py", {"email/mime/text.pyx": ""}, {"email/mime/text.pyx": "X = 1\n"}, [])

    def test_a_new_folder_in_one_named_like_a_library_module_counts(self):
        test = "platform/tests/test_a.py"
        self.assert_selected(test, {}, {"platform/plugins/notes.txt": ""}, [test])
