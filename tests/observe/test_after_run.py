import os
from pathlib import Path
from unittest import TestCase, mock

from passledger.config import load
from passledger.fingerprint import Inputs
from passledger.imports.tree import Tree
from tests._repo import Repo
from tests.observe._fixtures import CONFIG, HEADER, search_path

LINKS = """
def test_links():
    (ROOT / "build").mkdir()
    (ROOT / "build/current.yml").symlink_to("../data/a.yml")
    (ROOT / "build/out").symlink_to("../data")
    assert (ROOT / "build/current.yml").read_text()
    assert (ROOT / "build/out/b.yml").read_text()
"""

READ = '    assert (ROOT / "build/out/pointer.yml").read_text()\n    (ROOT / "build/current.yml").unlink()\n    (ROOT / "build/out").unlink()\n'
GONE = {READ: "", READ + '    (ROOT / "build/out").symlink_to("../tests")\n': " tests/**"}
SAMPLES = Path(__file__).parent / "samples"
MOVED = SAMPLES / "_moved_link.py"
REPLACED = SAMPLES / "_replaced_folder.py"
BESIDE_LINK = SAMPLES / "_replaced_beside_link.py"


class DiskAfterTheRunTest(TestCase):
    def repo(self, files):
        repo = Repo({"data/a.yml": "a: 1\n", "data/b.yml": "b: 1\n", **files}, CONFIG)
        self.addCleanup(repo.close)
        return repo

    def test_a_link_the_observed_test_makes_beside_a_path_asked_for_before_is_followed(self):
        repo = self.repo({"tests/test_links.py": HEADER + LINKS})
        (repo.root / "page.html").symlink_to("build/page.html")
        (repo.root / "report.html").symlink_to("build/out/report.html")
        repo.commit("links to files a build makes")
        with mock.patch.dict(os.environ, {"PYTHONPATH": search_path()}):
            self.assertEqual(repo.run("observe", "--suite", "unit")[1], "tests/test_links.py: covers: data/a.yml data/b.yml\n")

    def test_a_file_read_through_a_link_that_is_gone_after_the_run_is_an_input(self):
        for change, wider in GONE.items():
            with self.subTest(change):
                repo = self.repo({".gitignore": ".ledger/\nbuild/\n__pycache__/\n", "tests/test_links.py": HEADER + LINKS + change})
                (repo.root / "data/pointer.yml").symlink_to("b.yml")
                repo.commit("stored link")
                with mock.patch.dict(os.environ, {"PYTHONPATH": search_path()}):
                    self.assertEqual(repo.run("observe", "--suite", "unit")[1], f"tests/test_links.py: covers: data/a.yml data/b.yml data/pointer.yml{wider}\n")

    def test_a_file_read_past_a_folder_that_is_a_link_after_the_run_is_an_input(self):
        repo = self.repo({".gitignore": ".ledger/\nbuild/\n__pycache__/\n", "lib/deep/er/keep.txt": "", "tests/test_step.py": REPLACED.read_text()})
        with mock.patch.dict(os.environ, {"PYTHONPATH": search_path()}):
            proposed = repo.run("observe", "--suite", "unit")[1].split()
        self.assertLessEqual({"data/a.yml", "data/b.yml"}, set(proposed))

    def test_a_file_read_past_such_a_folder_and_a_link_is_an_input(self):
        repo = self.repo({"data/c.yml": "c: 1\n", ".gitignore": ".ledger/\nbuild/\n__pycache__/\n", "lib/deep/er/keep.txt": "", "tests/test_step.py": BESIDE_LINK.read_text()})
        (repo.root / "data/pointer.yml").symlink_to("b.yml")
        repo.commit("stored link")
        with mock.patch.dict(os.environ, {"PYTHONPATH": search_path()}):
            proposed = repo.run("observe", "--suite", "unit")[1].split()
        self.assertLessEqual({"data/a.yml", "data/b.yml", "data/c.yml", "data/pointer.yml"}, set(proposed))

    def assert_observed(self, header, argv, expected):
        repo = self.repo({"other/a.yml": "o: 1\n", "tests/test_link.py": header + MOVED.read_text()})
        (repo.root / "report.yml").symlink_to("build/out/a.yml")
        repo.commit("link into a build folder")
        (repo.root / "build").mkdir()
        (repo.root / "build/out").symlink_to("../data")
        with mock.patch.dict(os.environ, {"PYTHONPATH": search_path()}):
            self.assertEqual(repo.run("observe", "--suite", "unit", *argv)[:2], (0, expected))

    def test_a_stored_link_counts_where_it_leads_after_the_run(self):
        self.assert_observed("", (), "tests/test_link.py: covers: other/a.yml report.yml\n")

    def test_a_covers_line_counts_what_its_link_reaches_after_the_run(self):
        self.assert_observed("# covers: report.yml\n", ("--check",), "")

    def test_covers_lines_are_read_again(self):
        repo = self.repo({"tests/test_a.py": "# covers: data/a.yml\n"})
        inputs = Inputs(load(repo.root), Tree(*repo.sides("main")["worktree"]))
        before = inputs.patterns("tests/test_a.py")
        repo.write({"tests/test_a.py": "# covers: data/b.yml\n"})
        inputs.forget_disk()
        self.assertEqual((before, inputs.patterns("tests/test_a.py")), (("data/a.yml",), ("data/b.yml",)))
