import os
import unittest
from unittest import mock

from passledger.config import load
from passledger.fingerprint import Inputs
from passledger.imports.tree import Tree
from tests.observe.fixtures import CONFIG, HEADER, search_path
from tests.repo import Repo

LINKS = """
def test_links():
    (ROOT / "build").mkdir()
    (ROOT / "build/current.yml").symlink_to("../data/a.yml")
    (ROOT / "build/out").symlink_to("../data")
    assert (ROOT / "build/current.yml").read_text()
    assert (ROOT / "build/out/b.yml").read_text()
"""


class DiskAfterTheRunTest(unittest.TestCase):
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

    def test_covers_lines_are_read_again(self):
        repo = self.repo({"tests/test_a.py": "# covers: data/a.yml\n"})
        inputs = Inputs(load(repo.root), Tree(*repo.sides("main")["worktree"]))
        before = inputs.patterns("tests/test_a.py")
        repo.write({"tests/test_a.py": "# covers: data/b.yml\n"})
        inputs.forget_disk()
        self.assertEqual((before, inputs.patterns("tests/test_a.py")), (("data/a.yml",), ("data/b.yml",)))
