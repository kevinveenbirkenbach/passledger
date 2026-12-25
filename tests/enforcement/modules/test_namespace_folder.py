import shutil
import unittest

from tests.enforcement.modules import BASE, CONFIG, TEST
from tests.repo import Repo

GUARDED = "try:\n    {statement}\nexcept ImportError:\n    pass\n"
APPEARING = {
    "docker/Dockerfile": "import docker",
    "tests/docker/notes.txt": "import docker",
    "pkg/extras/notes.txt": "from pkg import extras",
    "ignored/out.txt": "import ignored",
}


HIDDEN = {
    "a helper another conftest puts on the path": {"tests/other/conftest.py": "", "tests/other/docker.py": ""},
    "a module beside the test, which only the default import mode finds": {"tests/docker.py": ""},
}


class NamespaceFolderTest(unittest.TestCase):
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

    def test_a_module_of_the_name_elsewhere_hides_no_folder(self):
        for name, files in HIDDEN.items():
            with self.subTest(name):
                repo = self.repository("import docker", CONFIG.format(extra=""), files)
                repo.pass_selected()
                self.assertEqual(repo.select(), [])
                repo.write({"docker/Dockerfile": ""})
                self.assertEqual(repo.select(), TEST)

    def test_a_folder_beside_a_link_that_reaches_nothing_selects_the_test(self):
        repo = self.repository("import docker", CONFIG.format(extra=""), {})
        (repo.root / "docker.py").symlink_to("build/docker.py")
        repo.commit("link")
        repo.pass_selected()
        self.assertEqual(repo.select(), [])
        repo.write({"docker/Dockerfile": ""})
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
