import shutil
import tempfile
import unittest
from pathlib import Path

from passledger.config import load
from tests._repo import Repo

BASED = """
[tool.passledger]
ledger = ".ledger/ledger.sqlite3"
base = "main"
base-proof = "true"

[[tool.passledger.suite]]
name = "unit"
tests = ["tests/test_*.py"]
"""
FILES = {
    "old/deep/a.txt": "",
    "old/return/src/app.py": "V = 1\n",
    "old/src/app.py": "V = 1\n",
    "new/src/app.py": "V = 2\n",
    "v1/src/app.py": "V = 1\n",
    "v2/src/app.py": "V = 2\n",
    "tests/test_a.py": "import app\n",
}
WITHOUT_IMPORT = "def test_a():\n    assert True\n"


class ReturningPathTest(unittest.TestCase):
    def setUp(self):
        self.outside = Path(self.enterContext(tempfile.TemporaryDirectory(dir=Path(tempfile.gettempdir()).resolve())))
        (self.outside / "deep").mkdir()
        self.source = FILES["tests/test_a.py"]

    def layout(self, entry: str) -> Repo:
        """
        Args:
            entry: the `pythonpath` entry, with `{root}`, `{name}` and `{outside}` in it.

        Returns:
            A repository with that entry, beside a folder whose links `return`
            and `back` lead into `new` and to the link `v` of the repository.
        """
        repo = Repo({**FILES, "tests/test_a.py": self.source}, BASED)
        self.addCleanup(repo.close)
        for name, target in (("return", "new"), ("back", "v")):
            link = self.outside / name
            link.unlink(missing_ok=True)
            link.symlink_to(f"../{repo.root.name}/{target}")
        path = entry.format(root=repo.root.resolve(), name=repo.root.name, outside=self.outside.name)
        repo.write({"pyproject.toml": f"{BASED}\n[tool.pytest]\npythonpath = ['{path}']\n", f"old/{repo.root.name}/src/app.py": "V = 1\n", "src/app.py": "V = 2\n"})
        return repo

    def assert_moving_selects(self, entry: str, name: str, before: str, after: str) -> Repo:
        repo = self.layout(entry)
        link = repo.root / name
        link.symlink_to(before)
        repo.commit("link")
        self.assertEqual(repo.select(), [])
        link.unlink()
        link.symlink_to(after)
        self.assertEqual(repo.select(), ["tests/test_a.py"])
        return repo

    def test_the_base_proves_no_entry_whose_link_leaves_the_repository_now(self):
        entries = ("out/../return/src", "out/../src", "out/../{name}/src")
        for entry in (*entries, *(f"{{root}}/{entry}" for entry in entries)):
            with self.subTest(entry):
                self.assert_moving_selects(entry, "out", "old/deep", f"../{self.outside.name}/deep")

    def test_the_base_proves_no_entry_that_comes_back_through_a_moved_link(self):
        for entry in ("../{outside}/back/src", "{root}/../{outside}/back/src"):
            for after in ("v2", f"../{self.outside.name}"):
                with self.subTest(entry, after=after):
                    self.assert_moving_selects(entry, "v", "v1", after)

    def test_the_base_proves_no_relative_entry_whose_link_leads_outside_now(self):
        for self.source in (FILES["tests/test_a.py"], WITHOUT_IMPORT):
            with self.subTest(self.source):
                self.assert_moving_selects("v/src", "v", "v1", f"../{self.outside.name}")

    def assert_a_pass_counts_until_the_link_moves(self, entry: str, name: str, before: str, after: str) -> None:
        self.source = WITHOUT_IMPORT
        repo = self.assert_moving_selects(entry, name, "old", before)
        repo.pass_selected()
        self.assertEqual(repo.select(), [])
        (repo.root / name).unlink()
        (repo.root / name).symlink_to(after)
        self.assertEqual(repo.select(), ["tests/test_a.py"])

    def test_a_pass_of_a_test_without_an_import_counts_until_the_link_moves(self):
        out = f"../{self.outside.name}"
        for before, after in ((out, f"{out}/deep"), ("v1", "v2"), ("v1", out), (out, "v1")):
            for name in ("v", "v.c", "v.py"):
                with self.subTest(name, before=before, after=after):
                    self.assert_a_pass_counts_until_the_link_moves(f"{name}/src", name, before, after)

    def test_a_link_to_a_file_outside_is_never_parsed(self):
        (self.outside / "app.zip").write_bytes(b"PK\x03\x04\x00")
        (self.outside / "app.py").write_text("V = (\n")
        for target in ("app.zip", "app.py"):
            with self.subTest(target):
                self.assert_a_pass_counts_until_the_link_moves("v", "v", f"../{self.outside.name}/{target}", "v1")

    def test_a_file_behind_an_entry_is_no_input_of_a_test_without_an_import(self):
        self.source = WITHOUT_IMPORT
        repo = self.layout("v/src")
        (repo.root / "v").symlink_to("v1")
        repo.commit("link")
        repo.write({"v1/src/app.py": "V = 3\n"})
        self.assertEqual(repo.select(), [])

    def test_the_module_behind_a_returning_entry_is_an_input(self):
        repo = self.assert_moving_selects("{root}/out/../return/src", "out", "old/deep", f"../{self.outside.name}/deep")
        repo.pass_selected()
        self.assertEqual(repo.select(), [])
        repo.write({"new/src/app.py": "V = 3\n"})
        self.assertEqual(repo.select(), ["tests/test_a.py"])

    def test_a_folder_an_entry_leaves_the_repository_through_is_an_input(self):
        entries = ("gate/../../{name}/src", "{root}/gate/../../{name}/src", "gate/../../{outside}/back/src", "gate/../../{outside}/home/src")
        for entry in entries:
            with self.subTest(entry):
                repo = self.layout(entry)
                home = self.outside / "home"
                home.unlink(missing_ok=True)
                home.symlink_to(repo.root.resolve())
                (repo.root / "v").symlink_to("v1")
                repo.write({"gate/keep.txt": ""})
                repo.commit("gate")
                self.assertEqual(repo.select(), [])
                shutil.rmtree(repo.root / "gate")
                self.assertEqual(repo.select(), ["tests/test_a.py"])

    def test_the_target_of_the_last_link_python_follows_is_an_input(self):
        repo = self.layout("../{outside}/link1")
        for number in range(1, 40):
            (self.outside / f"link{number}").symlink_to(f"link{number + 1}")
        (self.outside / "link40").symlink_to(f"../{repo.root.name}/src")
        repo.commit("links")
        self.assertEqual(repo.select(), [])
        repo.write({"src/app.py": "V = 3\n"})
        self.assertEqual(repo.select(), ["tests/test_a.py"])

    def test_an_entry_without_a_link_is_shortened(self):
        for entry in ("{root}/../{name}/src", "../{name}/src", "{root}/../{name}/../{name}/src"):
            with self.subTest(entry):
                self.assertEqual(load(self.layout(entry).root).python_roots, (".", "src"))
