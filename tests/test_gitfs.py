import tempfile
import unittest
from pathlib import Path

from passledger.gitfs import Tree, worktree_blobs
from tests.repo import CONFIG, Repo

LINKS = {
    "lib": "util",
    "util/alias.py": "../real/impl.py",
    "x": "deep/er",
    "helper.py": "x/../impl.py",
    "loop": ".",
    "out": "../elsewhere",
    "abs": "/etc/passwd",
    "a": "b",
    "b/c": "../a",
    "home": "/srv/repo/real/impl.py",
    "up": "../repo/./impl.py",
    "away": "/srv/repo/../other/impl.py",
}
FILES = ["util/mod.py", "real/impl.py", "deep/er/keep.txt", "deep/impl.py", "impl.py", "b/keep.txt", *LINKS]


class TreeTest(unittest.TestCase):
    def setUp(self):
        self.tree = Tree(dict.fromkeys(FILES, "blob"), LINKS, Path("/srv/repo"))

    def test_resolve_follows_links_component_by_component(self):
        cases = {
            "lib/mod.py": ("util/mod.py", ("lib",)),
            "lib/alias.py": ("real/impl.py", ("lib", "util/alias.py")),
            "helper.py": ("deep/impl.py", ("helper.py", "x")),
            "home": ("real/impl.py", ("home",)),
            "up": ("impl.py", ("up",)),
        }
        for path, expected in cases.items():
            with self.subTest(path):
                self.assertEqual(self.tree.resolve(path), expected)

    def test_resolve_stops_where_the_kernel_stops(self):
        for path in ("out/file.py", "abs", "away", "a/c/c/c/c/c/c/c/c/c/c/c/c/c/c/c/c/c/c/c/c/c/keep.txt"):
            with self.subTest(path):
                self.assertIsNone(self.tree.resolve(path)[0])

    def test_resolve_comes_back_through_an_alias_of_the_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp, "repo")
            repo.mkdir()
            Path(tmp, "alias").symlink_to(repo)
            tree = Tree(dict.fromkeys(["src/real.py", "helpers.py"], "blob"), {"helpers.py": f"{tmp}/alias/src/real.py"}, repo)
            self.assertEqual(tree.resolve("helpers.py"), ("src/real.py", ("helpers.py",)))

    def test_inputs_hold_the_links_passed_and_the_file_reached(self):
        self.assertEqual(self.tree.inputs({"lib/alias.py"}), {"lib", "util/alias.py", "real/impl.py"})

    def test_inputs_of_a_directory_link_follow_the_links_beneath(self):
        self.assertEqual(self.tree.inputs({"lib"}), {"lib", "util/mod.py", "util/alias.py", "real/impl.py"})

    def test_inputs_through_a_cycle_take_every_path_once(self):
        self.assertEqual(self.tree.inputs({"a"}), {"a", "b/c", "b/keep.txt"})
        self.assertEqual(self.tree.inputs({"loop"}), set(FILES))


class WorktreeBlobsTest(unittest.TestCase):
    def test_names_git_would_unquote_hash_their_own_content(self):
        repo = Repo({"a.py": "A = 1\n"}, CONFIG)
        self.addCleanup(repo.close)
        names = ["\"a.py\"", "a.py\r", "-a.py"]
        repo.write({name: "B = 2\n" for name in names})
        blobs = worktree_blobs(repo.root)
        for name in names:
            with self.subTest(name):
                self.assertNotEqual(blobs[name], blobs["a.py"])
