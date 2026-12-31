import unittest

from tests._repo import Repo
from tests.enforcement.modules import CONFIG, TEST

FILES = {
    "a/ns/x.py": "",
    "a/ns/api/__init__.py": "",
    "a/ns/api/view.py": "from ..core import V\n",
    "b/ns/y.py": "V = 1\n",
    "b/ns/core/__init__.py": "V = 1\n",
}
STATEMENTS = {
    "from .y import V": ("from ns.x import V", "b/ns/y.py"),
    "from . import y": ("from ns import x", "b/ns/y.py"),
    "": ("from ns.api import view", "b/ns/core/__init__.py"),
}


class NamespacePortionsTest(unittest.TestCase):
    def test_a_relative_import_reaches_the_other_portions_of_a_namespace_package(self):
        for relative, (statement, changed) in STATEMENTS.items():
            with self.subTest(relative=relative, statement=statement):
                files = FILES | {"a/ns/x.py": f"{relative}\n", "tests/test_a.py": f"{statement}\n"}
                repo = Repo(files, CONFIG.format(extra='python-roots = [".", "a", "b"]'))
                self.addCleanup(repo.close)
                repo.pass_selected()
                self.assertEqual(repo.select(), [])
                repo.write({changed: "V = 2\n"})
                self.assertEqual(repo.select(), TEST)

    def test_a_package_with_an_initializer_has_no_other_portion(self):
        files = {"a/ns/__init__.py": "", "a/ns/x.py": "from .y import V\n", "a/ns/y.py": "V = 1\n", "b/ns/y.py": "V = 1\n"}
        repo = Repo(files | {"tests/test_a.py": "from ns.x import V\n"}, CONFIG.format(extra='python-roots = ["a", "b"]'))
        self.addCleanup(repo.close)
        repo.pass_selected()
        self.assertEqual(repo.select(), [])
        repo.write({"b/ns/y.py": "V = 2\n"})
        self.assertEqual(repo.select(), [])
