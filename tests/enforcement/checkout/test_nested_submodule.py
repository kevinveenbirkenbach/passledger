import shutil
import unittest
from unittest import mock

from tests.repo import CONFIG, Repo

BASE = CONFIG.replace("python-roots", 'base = "main"\nbase-proof = "true"\npython-roots')
FILES = {"conftest.py": "", "tests/test_a.py": "# covers: vendor/**\n"}
TEST = ["tests/test_a.py"]


class NestedSubmoduleTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.dict("os.environ", GIT_ALLOW_PROTOCOL="file"))
        inner, outer = (Repo({"s.txt": "one\n"}, CONFIG) for _ in range(2))
        self.repo = Repo(FILES, BASE)
        for repo in (inner, outer, self.repo):
            self.addCleanup(repo.close)
        self.inner = inner
        self.first = inner.git("rev-parse", "HEAD")
        inner.write({"s.txt": "two\n"})
        inner.commit("second")
        outer.git("submodule", "add", "-q", str(inner.root), "inner")
        outer.commit("submodule")
        self.repo.git("submodule", "add", "-q", str(outer.root), "vendor/outer")
        self.repo.commit("submodule")

    def test_a_submodule_missing_inside_a_submodule_selects_the_test(self):
        self.assertEqual(self.repo.select(), TEST)
        self.repo.git("submodule", "update", "-q", "--init", "--recursive")
        self.assertEqual(self.repo.select(), [])

    def test_a_submodule_inside_a_submodule_at_another_commit_selects_the_test(self):
        self.repo.git("submodule", "update", "-q", "--init", "--recursive")
        self.repo.pass_selected()
        self.assertEqual(self.repo.select(), [])
        head = self.repo.root / ".git/modules/vendor/outer/modules/inner/HEAD"
        head.write_text(f"{self.first}\n", encoding="utf-8")
        self.assertEqual(self.repo.select(), TEST)

    def test_a_nested_repository_whose_tree_git_cannot_read_fails(self):
        plain = Repo({"s.txt": "one\n"}, CONFIG)
        self.addCleanup(plain.close)
        nested = self.repo.root / "vendor/plain"
        shutil.copytree(plain.root, nested)
        tree = plain.git("rev-parse", "HEAD^{tree}")
        (nested / ".git/objects" / tree[:2] / tree[2:]).unlink()
        code, _, err = self.repo.run("select", "--suite", "unit")
        self.assertEqual(code, 2)
        self.assertIn(str(nested), err)

    def test_a_link_in_place_of_a_submodule_inside_a_submodule_is_never_followed(self):
        self.repo.git("submodule", "update", "-q", "--init", "--recursive")
        self.repo.pass_selected()
        inner = self.repo.root / "vendor/outer/inner"
        inner.rename(self.repo.root / ".git/moved")
        inner.symlink_to(self.inner.root)
        self.assertEqual(self.repo.select(), TEST)
