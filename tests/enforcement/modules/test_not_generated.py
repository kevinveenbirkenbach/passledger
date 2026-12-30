import unittest

from tests._repo import Repo
from tests.enforcement.modules import BASE, CONFIG, TEST

IGNORED = {".gitignore": ".ledger/\nbuild/\n_version.py\n"}
PACKAGE = IGNORED | {"tests/test_a.py": "import pkg\n", "space/pkg/__init__.py": "", "pkg/stubs/__init__.pyi": "", "pkg/folder/a.py": "", "pkg/sub.py": "V = 1\n"}
FOLDERS = {"proto/helpers.py": "", "docker/Dockerfile": ""}
IMPORTS = ("from pkg._version import V", "from ._version import V", "import pkg._version", "from .gen._version import V", "from space.pkg._version import V", "from pkg.stubs import V")
FOUND = ("from pkg.sub import V", "from .sub import V", "from pkg import V", "import os.path", "import absent", "from xml.dom.minidom import parse", "from pkg.sub.moves import x", "from pkg.folder import a")


class NotGeneratedTest(unittest.TestCase):
    def repository(self, statement, config):
        repo = Repo(PACKAGE | {"pkg/__init__.py": f"{statement}\n"}, config)
        self.addCleanup(repo.close)
        return repo

    def test_the_base_never_proves_a_test_whose_generated_module_is_missing(self):
        for statement in IMPORTS:
            with self.subTest(statement):
                self.assertEqual(self.repository(statement, BASE).select(), TEST)

    def test_a_missing_module_of_a_folder_without_an_initializer_counts_where_the_folder_holds_python(self):
        cases = {"from proto.user_pb2 import V": TEST, "import proto.user_pb2": TEST, "from docker.errors import E": []}
        for statement, selected in cases.items():
            with self.subTest(statement):
                repo = Repo(PACKAGE | FOLDERS | {"pkg/__init__.py": f"{statement}\n"}, BASE)
                self.addCleanup(repo.close)
                self.assertEqual(repo.select(), selected)

    def test_a_module_of_the_name_in_another_package_of_that_name_does_not_stand_in(self):
        repo = self.repository("from pkg.made import V", BASE)
        repo.write({"tests/other/conftest.py": "", "tests/other/pkg/__init__.py": "", "tests/other/pkg/made.py": "V = 1\n"})
        repo.commit("another package")
        self.assertEqual(repo.select(), TEST)

    def test_the_base_proves_a_test_whose_imports_are_found_or_are_no_repository_modules(self):
        for statement in FOUND:
            with self.subTest(statement):
                self.assertEqual(self.repository(statement, BASE).select(), [])

    def test_a_package_in_a_root_does_not_stand_in_for_a_folder_of_its_name_beside_the_test(self):
        files = {"pytest.ini": "[pytest]\n", "src/pkg/__init__.py": "", "src/pkg/gen.py": "V = 1\n", "tests/pkg/helper.py": "", ".gitignore": ".ledger/\nbuild/\ntests/pkg/gen.py\n", "tests/test_a.py": "from pkg.gen import V\n"}
        for named in ("", 'python-roots = ["src"]\n'):
            with self.subTest(named):
                repo = Repo(files, BASE.replace("[[tool", f"{named}[[tool", 1) + '[tool.pytest.ini_options]\npythonpath = ["src"]\n')
                self.addCleanup(repo.close)
                self.assertEqual(repo.select(), TEST)

    def test_the_base_proves_a_test_of_an_installed_package_with_the_name_of_a_folder_in_the_root(self):
        config = BASE.replace("[[tool", 'python-roots = ["src"]\n[[tool', 1)
        repo = Repo({"alembic/env.py": "", "src/app.py": "", "tests/test_a.py": "from alembic.config import Config\n"}, config)
        self.addCleanup(repo.close)
        self.assertEqual(repo.select(), [])

    def test_an_edit_in_a_package_git_ignores_selects_the_test(self):
        repo = Repo({".gitignore": ".ledger/\nbuild/\ngen/\n", "tests/test_a.py": "from gen.api import V\n"}, CONFIG.format(extra=""))
        self.addCleanup(repo.close)
        repo.write({"gen/__init__.py": "", "gen/api.py": "V = 1\n"})
        repo.pass_selected()
        self.assertEqual(repo.select(), [])
        repo.write({"gen/api.py": "V = 2\n"})
        self.assertEqual(repo.select(), TEST)

    def test_a_pass_without_the_module_stands_until_it_appears(self):
        repo = self.repository(IMPORTS[0], CONFIG.format(extra=""))
        repo.pass_selected()
        self.assertEqual(repo.select(), [])
        repo.write({"pkg/_version.py": "V = 1\n"})
        self.assertEqual(repo.select(), TEST)
