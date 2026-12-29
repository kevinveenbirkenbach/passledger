import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from passledger.config import ConfigError, load
from tests.repo import Repo

CONFIG = """
[tool.passledger]
ledger = ".ledger/ledger.sqlite3"

[[tool.passledger.suite]]
name = "unit"
tests = ["tests/test_*.py"]
"""
BASED = CONFIG.replace("[tool.passledger]\n", '[tool.passledger]\nbase = "HEAD"\nbase-proof = "true"\n')
TABLES = {"[tool.pytest.ini_options]": "'{path}'", "[tool.pytest]": "['{path}']"}


class AbsolutePythonPathTest(unittest.TestCase):
    def setUp(self):
        self.repo = Repo({"src/app.py": "", "tests/test_a.py": "import app\n"}, CONFIG)
        self.addCleanup(self.repo.close)

    def configure(self, table, path):
        self.repo.write({"pyproject.toml": f"{CONFIG}\n{table}\npythonpath = {TABLES[table].format(path=path)}\n"})

    def test_an_absolute_entry_inside_the_repository_is_an_import_base(self):
        alias = Path(self.enterContext(tempfile.TemporaryDirectory())) / "alias"
        alias.symlink_to(self.repo.root)
        for table in TABLES:
            for root in (self.repo.root, alias):
                with self.subTest(table=table, root=root):
                    self.configure(table, root / "src")
                    self.repo.write({"src/app.py": ""})
                    self.repo.pass_selected()
                    self.repo.write({"src/app.py": "X = 1\n"})
                    self.assertEqual(self.repo.select(), ["tests/test_a.py"])

    def test_an_absolute_entry_follows_links_as_a_relative_one_does(self):
        alias = Path(self.enterContext(tempfile.TemporaryDirectory())) / "alias"
        alias.symlink_to(self.repo.root)
        self.repo.write({"lib/src/app.py": "", "lib/v1/app.py": ""})
        (self.repo.root / "link").symlink_to("lib/v1")
        cases = (
            (f"{self.repo.root}/link/../src", "link/../src", "src"),
            (f"{alias}/link", "link", "link"),
            (f"{self.repo.root}/../{self.repo.root.name}/src", "src", "src"),
        )
        for entry, root, variable in cases:
            with self.subTest(entry):
                self.configure("[tool.pytest]", entry)
                self.assertEqual(load(self.repo.root).python_roots, (".", root))
                with mock.patch.dict(os.environ, {"PYTHONPATH": entry}):
                    self.assertEqual(load(self.repo.root).relative_env[0], ("PYTHONPATH", variable))

    def test_two_dots_behind_a_link_in_pythonpath_drop_the_link_as_python_does(self):
        self.repo.write({"lib/src/app.py": "", "lib/v1/app.py": ""})
        (self.repo.root / "link").symlink_to("lib/v1")
        with mock.patch.dict(os.environ, {"PYTHONPATH": f"{self.repo.root}/link/../src"}):
            self.repo.pass_selected()
            self.repo.write({"src/app.py": "X = 1\n"})
            self.assertEqual(self.repo.select(), ["tests/test_a.py"])

    def test_the_base_proves_no_entry_through_a_link_that_led_elsewhere(self):
        proven = CONFIG.replace("[tool.passledger]\n", '[tool.passledger]\nbase = "main"\nbase-proof = "true"\n', 1)
        files = {"src/app.py": "", "lib/a.txt": "", "old/src/app.py": "", "old/deep/a.txt": "", "tests/test_a.py": "import app\n"}
        cases = ((True, "self/src", "old", "."), (False, "self/src", "old", "."), (False, "self/../src", "old/deep", "lib"))
        for variable, entry, before, after in cases:
            with self.subTest(variable=variable, entry=entry):
                repo = Repo(files, proven)
                self.addCleanup(repo.close)
                path, link = f"{repo.root}/{entry}", repo.root / "self"
                repo.write({"pyproject.toml": proven if variable else f"{proven}\n[tool.pytest]\npythonpath = ['{path}']\n"})
                link.symlink_to(before)
                repo.commit("link")
                with mock.patch.dict(os.environ, {"PYTHONPATH": path} if variable else {}):
                    self.assertEqual(repo.select(), [])
                    link.unlink()
                    link.symlink_to(after)
                    self.assertEqual(repo.select(), ["tests/test_a.py"])

    def test_the_base_proves_no_entry_through_an_outside_link_when_a_link_behind_it_moved(self):
        outside = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (outside / "lib").symlink_to(self.repo.root / "lib")
        (outside / "near").symlink_to("lib/v")
        self.repo.write({"lib/v1/app.py": "V = 1\n", "lib/v2/app.py": "V = 2\n"})
        link = self.repo.root / "lib/v"
        link.symlink_to("v1")
        for name, table, entry in ((name, table, f"{outside}/{name}") for name in ("lib/v", "near") for table in (True, False)):
            config = f"{BASED}\n[tool.pytest]\npythonpath = ['{entry}']\n" if table else BASED
            with self.subTest(name, table=table), mock.patch.dict(os.environ, {} if table else {"PYTHONPATH": entry}):
                link.unlink()
                link.symlink_to("v1")
                self.repo.write({"pyproject.toml": config})
                self.repo.commit(f"{name} {table}")
                self.assertEqual(self.repo.select(), [])
                link.unlink()
                link.symlink_to("v2")
                self.assertEqual(self.repo.select(), ["tests/test_a.py"])

    def test_the_base_proves_no_entry_when_a_link_behind_an_outside_one_leaves_the_repository(self):
        outside = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (outside / "near").symlink_to(self.repo.root / "v")
        self.repo.write({"v1/app.py": "V = 1\n", "pyproject.toml": f"{BASED}\n[tool.pytest]\npythonpath = ['{outside}/near']\n"})
        link = self.repo.root / "v"
        link.symlink_to("v1")
        self.repo.commit("link")
        self.assertEqual(self.repo.select(), [])
        link.unlink()
        link.symlink_to(outside)
        self.assertEqual(self.repo.select(), ["tests/test_a.py"])

    def test_an_entry_through_a_link_that_contains_itself_is_none(self):
        outside = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (outside / "loop").symlink_to(f"loop/../{self.repo.root.name}/src")
        self.configure("[tool.pytest]", outside / "loop")
        self.assertEqual(load(self.repo.root).python_roots, (".",))

    def test_a_link_behind_an_outside_one_in_an_option_that_moved_selects_the_test(self):
        outside = Path(self.enterContext(tempfile.TemporaryDirectory())) / "near"
        self.repo.write({"v1/pytest.ini": "", "v2/pytest.ini": ""})
        link = self.repo.root / "v"
        outside.symlink_to(link)
        link.symlink_to("v1")
        with mock.patch.dict(os.environ, {"PYTEST_ADDOPTS": f"-c {outside}/pytest.ini"}):
            self.repo.pass_selected()
            self.assertEqual(self.repo.select(), [])
            link.unlink()
            link.symlink_to("v2")
            self.assertEqual(self.repo.select(), ["tests/test_a.py"])

    def test_an_entry_by_another_name_of_the_root_keeps_its_link(self):
        self.repo.write({"lib/src/app.py": "", "lib/v1/app.py": ""})
        (self.repo.root / "link").symlink_to("lib/v1")
        other = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "other"
        shutil.copytree(self.repo.root, other, symlinks=True)
        same = os.path.samefile
        self.configure("[tool.pytest]", f"{other}/link/../src")
        with mock.patch("os.path.samefile", lambda one, two: same(*(str(path).replace(str(other), str(self.repo.root)) for path in (one, two)))):
            self.assertEqual(load(self.repo.root).python_roots, (".", "link/../src"))

    def test_a_null_byte_in_an_absolute_entry_is_named(self):
        self.repo.write({"pyproject.toml": CONFIG + '\n[tool.pytest]\npythonpath = ["/a\\u0000b"]\n'})
        with self.assertRaisesRegex(ConfigError, "pytest pythonpath must hold no null byte"):
            load(self.repo.root)

    def test_an_absolute_entry_outside_the_repository_is_none(self):
        for entry in (os.path.dirname(self.repo.root), f"{self.repo.root}/../elsewhere"):
            with self.subTest(entry):
                self.configure("[tool.pytest]", entry)
                self.assertEqual(load(self.repo.root).python_roots, (".",))
