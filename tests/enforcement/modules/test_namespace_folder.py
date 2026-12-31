import shutil
import sys
import tempfile
from pathlib import Path
from unittest import TestCase, mock

from passledger.imports.entries import in_library
from tests._repo import Repo
from tests.enforcement.modules import BASE, CONFIG, TEST

GUARDED = "try:\n    {statement}\nexcept ImportError:\n    pass\n"
APPEARING = {
    "docker/Dockerfile": "import docker",
    "tests/docker/notes.txt": "import docker",
    "pkg/extras/notes.txt": "from pkg import extras",
    "ignored/out.txt": "import ignored",
}


ABOVE = {
    "acme": "import acme.core",
    "pkg/extras": "import pkg.extras.deep.more",
    "docker": "from docker.compose import up",
    "tests/plugins": "from .plugins.docker import up",
}
LACKING = "fcntl" if sys.platform == "win32" else "msvcrt"
HIDDEN = {
    "a helper another conftest puts on the path": {"tests/other/conftest.py": "", "tests/other/docker.py": ""},
    "a module beside the test, which only the default import mode finds": {"tests/docker.py": ""},
}


class NamespaceFolderTest(TestCase):
    def repository(self, statement, config, files):
        test = {"tests/test_a.py": GUARDED.format(statement=statement), ".gitignore": ".ledger/\nbuild/\nignored/\n"}
        repo = Repo(test | {"pkg/__init__.py": ""} | files, config)
        self.addCleanup(repo.close)
        return repo

    def test_a_folder_that_appears_under_an_imported_name_selects_the_test(self):
        for path, statement in APPEARING.items():
            with self.subTest(path):
                repo = self.repository(statement, CONFIG.format(extra=""), {})
                repo.pass_selected()
                self.assertEqual(repo.select(), [])
                repo.write({path: ""})
                self.assertEqual(repo.select(), TEST)

    def test_a_folder_above_the_named_module_selects_the_test_too(self):
        for path, statement in ABOVE.items():
            with self.subTest(statement):
                repo = self.repository(statement, CONFIG.format(extra=""), {"tests/__init__.py": ""})
                repo.pass_selected()
                self.assertEqual(repo.select(), [])
                repo.write({f"{path}/notes.txt": ""})
                self.assertEqual(repo.select(), TEST)

    def test_a_submodule_found_elsewhere_hides_no_folder_of_its_package(self):
        repo = self.repository("from docker import compose", CONFIG.format(extra=""), {"docker/compose/dev.yml": "", "tests/other/conftest.py": ""})
        repo.pass_selected()
        self.assertEqual(repo.select(), [])
        repo.write({"tests/other/docker/Dockerfile": ""})
        self.assertEqual(repo.select(), TEST)

    def test_a_module_of_the_name_elsewhere_hides_no_folder(self):
        for name, files in HIDDEN.items():
            with self.subTest(name):
                repo = self.repository("import docker", CONFIG.format(extra=""), files)
                repo.pass_selected()
                self.assertEqual(repo.select(), [])
                repo.write({"docker/Dockerfile": ""})
                self.assertEqual(repo.select(), TEST)

    def test_a_folder_beside_a_link_that_reaches_nothing_selects_the_test(self):
        for name in ("docker", "html"):
            with self.subTest(name):
                repo = self.repository(f"import {name}", CONFIG.format(extra=""), {})
                (repo.root / f"{name}.py").symlink_to(f"build/{name}.py")
                repo.commit("link")
                repo.pass_selected()
                self.assertEqual(repo.select(), [])
                repo.write({f"{name}/notes.txt": ""})
                self.assertEqual(repo.select(), TEST)

    def test_a_folder_a_star_import_may_load_selects_the_test(self):
        files = {"pkg/__init__.py": "__all__ = ['extras']\n", "tests/test_a.py": "from pkg import *\n"}
        repo = self.repository("", CONFIG.format(extra=""), files)
        repo.pass_selected()
        self.assertEqual(repo.select(), [])
        repo.write({"pkg/extras/notes.txt": ""})
        self.assertEqual(repo.select(), TEST)

    def test_a_folder_named_like_a_standard_module_selects_nothing(self):
        repo = self.repository("import html", BASE, {})
        repo.write({"html/index.html": ""})
        self.assertEqual(repo.select(), [])

    def test_a_folder_named_like_a_standard_module_this_python_lacks_selects_the_test(self):
        repo = self.repository(f"import {LACKING}", CONFIG.format(extra=""), {})
        repo.pass_selected()
        self.assertEqual(repo.select(), [])
        repo.write({f"{LACKING}/notes.txt": ""})
        self.assertEqual(repo.select(), TEST)

    def test_a_file_on_the_path_of_passledger_is_no_standard_module(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(sys, "path", [folder, *sys.path]):
            Path(folder, f"{LACKING}.py").write_text("")
            in_library.cache_clear()
            self.addCleanup(in_library.cache_clear)
            Path(folder, "tabnanny.py").write_text("")
            with mock.patch.dict(sys.modules):
                sys.modules.pop("tabnanny", None)
                self.assertTrue(in_library("tabnanny"))
            self.assertFalse(in_library(LACKING))

    def test_built_in_frozen_and_compiled_modules_are_in_the_library(self):
        for name in ("sys", "os", "_json", "html", "tabnanny"):
            with self.subTest(name):
                self.assertTrue(in_library(name))

    def test_a_folder_that_disappears_selects_the_test(self):
        repo = self.repository("import plugins", CONFIG.format(extra=""), {"plugins/notes.txt": ""})
        repo.pass_selected()
        shutil.move(repo.root / "plugins", repo.root / "addons")
        self.assertEqual(repo.select(), TEST)

    def test_the_base_proves_the_test_only_while_the_folder_is_the_same(self):
        repo = self.repository("import docker, plugins", BASE, {"plugins/notes.txt": ""})
        self.assertEqual(repo.select(), [])
        repo.write({"docker/Dockerfile": ""})
        self.assertEqual(repo.select(), TEST)

    def test_a_file_added_to_such_a_folder_selects_nothing(self):
        repo = self.repository("import plugins", CONFIG.format(extra=""), {"plugins/notes.txt": ""})
        repo.pass_selected()
        repo.write({"plugins/more.txt": "", "other/notes.txt": ""})
        self.assertEqual(repo.select(), [])

    def test_a_file_named_like_the_folder_attribute_still_counts_by_its_content(self):
        covers = "import plugins\n# covers: plugins/**\n"
        repo = self.repository("import plugins", CONFIG.format(extra=""), {"plugins/__path__": "one\n", "tests/test_a.py": covers})
        repo.pass_selected()
        self.assertEqual(repo.select(), [])
        repo.write({"plugins/__path__": "two\n"})
        self.assertEqual(repo.select(), TEST)
