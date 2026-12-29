import functools
import os
import shutil
import subprocess
import unittest
from unittest import mock

from passledger import gitfs
from tests.repo import CONFIG, GIT_ENV, LOCAL_GIT_ENV, Repo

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

    def git(self, place, *args, sent=None):
        env = {key: value for key, value in os.environ.items() if key not in LOCAL_GIT_ENV} | GIT_ENV
        return subprocess.run(["git", *args], cwd=place, env=env, input=sent, capture_output=True, text=True, check=True).stdout.strip()

    def heads_read(self):
        with mock.patch("passledger.gitfs._head", wraps=gitfs._head) as head:
            self.repo.select()
        return [call.args[0] for call in head.call_args_list]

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

    def test_a_repository_recorded_beneath_a_recorded_one_is_read_once(self):
        nested = self.repo.root / "vendor/plain"
        for place in (nested, nested / "x", nested / "x/x"):
            place.mkdir()
            git = functools.partial(self.git, place)
            git("init", "-q", "-b", "main")
            gitlink = f"160000 commit {self.first}\tx\0"
            beneath = git("mktree", "-z", "--missing", sent=gitlink)
            tree = git("mktree", "-z", "--missing", sent=f"{gitlink}040000 tree {beneath}\tx\0")
            git("update-ref", "HEAD", git("commit-tree", "-m", "crafted", tree))
        self.assertEqual(self.heads_read().count(nested / "x/x"), 1)

    def test_a_repository_recorded_by_a_path_from_the_root_of_the_disk_is_never_read(self):
        nested = self.repo.root / "vendor/plain"
        nested.mkdir()
        self.git(nested, "init", "-q", "-b", "main")
        crafted = nested / "crafted"
        crafted.write_bytes(b"160000 " + os.fsencode(self.inner.root) + b"\0" + bytes.fromhex(self.first))
        tree = self.git(nested, "hash-object", "-t", "tree", "--literally", "-w", str(crafted))
        self.git(nested, "update-ref", "HEAD", self.git(nested, "commit-tree", "-m", "crafted", tree))
        read = self.heads_read()
        self.assertIn(nested, read)
        self.assertNotIn(self.inner.root, read)

    def test_a_link_in_place_of_a_submodule_inside_a_submodule_is_never_followed(self):
        self.repo.git("submodule", "update", "-q", "--init", "--recursive")
        self.repo.pass_selected()
        inner = self.repo.root / "vendor/outer/inner"
        inner.rename(self.repo.root / ".git/moved")
        inner.symlink_to(self.inner.root)
        self.assertEqual(self.repo.select(), TEST)
