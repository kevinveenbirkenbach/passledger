import os
import shutil
import tempfile
from pathlib import Path
from unittest import TestCase, mock

from tests._repo import Repo
from tests.enforcement.naming import CONFIG

OPTION = "consider_namespace_packages = true\n"
FILES = {
    "src/app/__init__.py": "",
    "src/app/core/__init__.py": "import settings\n",
    "src/settings.py": "",
    "tests/app/core/test_a.py": "",
}
SELECTED = ["tests/app/core/test_a.py"]
LOADED = ["src/settings.py", "src/app/core/__init__.py", "src/app/__init__.py"]


class NamespaceOptionTest(TestCase):
    def assert_edits_select(self, files, config, selected, paths):
        repo = Repo(FILES | files, config)
        self.addCleanup(repo.close)
        for path in paths:
            with self.subTest(path):
                repo.pass_selected()
                self.assertEqual(repo.select(), [])
                repo.write({path: "X = 1\n"})
                self.assertEqual(repo.select(), selected)

    def test_a_package_named_like_the_folders_above_a_test_counts_with_its_imports(self):
        self.assert_edits_select({}, f"{CONFIG}\n[tool.pytest.ini_options]\n{OPTION}", SELECTED, LOADED)

    def test_a_folder_with_a_dot_in_its_name_counts_by_its_first_part(self):
        test = "tests/app.v2/test_a.py"
        self.assert_edits_select({test: ""}, f"{CONFIG}\n[tool.pytest.ini_options]\n{OPTION}", [test, *SELECTED], ["src/app/__init__.py"])

    def test_a_folder_whose_name_is_no_identifier_counts(self):
        test, package = "tests/my-app/core/test_a.py", "src/my-app/core/__init__.py"
        self.assert_edits_select({test: "", package: ""}, f"{CONFIG}\n[tool.pytest.ini_options]\n{OPTION}", [test], [package])

    def test_a_package_named_like_the_folder_of_the_checkout_counts(self):
        repo = Repo({"tests/unit/test_a.py": ""}, f"{CONFIG}\n[tool.pytest.ini_options]\n{OPTION}")
        self.addCleanup(repo.close)
        package = f"src/{repo.root.name}/__init__.py"
        repo.write({package: ""})
        repo.commit("package")
        repo.pass_selected()
        self.assertEqual(repo.select(), [])
        repo.write({package: "X = 1\n"})
        self.assertEqual(repo.select(), ["tests/unit/test_a.py"])

    def test_a_package_named_like_the_folder_of_another_conftest_counts(self):
        files = {"tests/other/conftest.py": "", "src/other/__init__.py": ""}
        repo = Repo(FILES | files, f"{CONFIG}\n[tool.pytest.ini_options]\n{OPTION}")
        self.addCleanup(repo.close)
        repo.pass_selected()
        self.assertEqual(repo.select(), [])
        repo.write({"src/other/__init__.py": "X = 1\n"})
        self.assertEqual(repo.select(), SELECTED)

    def test_the_option_counts_from_a_configuration_file_in_a_folder(self):
        self.assert_edits_select({"tests/pytest.ini": f"[pytest]\n{OPTION}"}, CONFIG, SELECTED, LOADED)

    def test_a_configuration_link_that_reaches_no_file_of_the_repository_counts_as_naming_the_option(self):
        repo = Repo(FILES, CONFIG)
        self.addCleanup(repo.close)
        (repo.root / "tests/pytest.ini").symlink_to(repo.root.parent / "absent" / "pytest.ini")
        repo.commit("link")
        repo.pass_selected()
        self.assertEqual(repo.select(), [])
        repo.write({"src/app/__init__.py": "X = 1\n"})
        self.assertEqual(repo.select(), SELECTED)

    def test_a_stored_configuration_file_behind_a_link_out_of_the_repository_counts_as_naming_the_option(self):
        repo = Repo(FILES | {"svc/pytest.ini": ""}, CONFIG)
        self.addCleanup(repo.close)
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        Path(outside.name, "pytest.ini").touch()
        shutil.rmtree(repo.root / "svc")
        (repo.root / "svc").symlink_to(outside.name)
        repo.write({".gitignore": ".ledger/\nbuild/\nsvc\n"})
        self.assertEqual(repo.select_after({"src/app/__init__.py": "X = 1\n"}), SELECTED)

    def test_the_option_counts_from_the_environment(self):
        with mock.patch.dict(os.environ, {"PYTEST_ADDOPTS": "-o consider_namespace_packages=true"}):
            self.assert_edits_select({}, CONFIG, SELECTED, LOADED)

    def test_the_base_proves_a_test_no_module_shares_the_name_with(self):
        base = CONFIG.replace("[tool.passledger]\n", '[tool.passledger]\nbase = "main"\nbase-proof = "true"\n')
        repo = Repo(FILES | {"tests/my-app/test_b.py": ""}, f"{base}\n[tool.pytest.ini_options]\n{OPTION}")
        self.addCleanup(repo.close)
        self.assertEqual(repo.select(), [])
        repo.write({"src/app/core/test_a.py": ""})
        self.assertEqual(repo.select(), SELECTED)

    def test_without_the_option_such_a_package_is_no_input(self):
        self.assert_edits_select({}, CONFIG, [], LOADED)
