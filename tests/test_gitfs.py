import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from passledger.gitfs import (
    HASH_BATCH,
    HASH_BYTES,
    batches,
    ignored_paths,
    rev,
    toplevel,
    worktree_blobs,
)
from passledger.imports.tree import Tree
from tests.repo import CONFIG, GIT_ENV, LOCAL_GIT_ENV, Repo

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
        self.tree = Tree(dict.fromkeys(FILES, "blob"), LINKS, Path("/srv/repo"), True)

    def test_a_path_no_system_call_takes_is_no_link(self):
        self.assertEqual(self.tree.resolve("a\0b"), ("a\0b", ()))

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
        for path in ("out/file.py", "abs", "away", "impl.py/../impl.py", "missing/../impl.py", "a/c/c/c/c/c/c/c/c/c/c/c/c/c/c/c/c/c/c/c/c/c/keep.txt"):
            with self.subTest(path):
                self.assertIsNone(self.tree.resolve(path)[0])

    def test_resolve_comes_back_through_an_alias_of_the_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp, "repo")
            repo.mkdir()
            Path(tmp, "alias").symlink_to(repo)
            tree = Tree(dict.fromkeys(["src/real.py", "helpers.py"], "blob"), {"helpers.py": f"{tmp}/alias/src/real.py"}, repo, True)
            self.assertEqual(tree.resolve("helpers.py"), ("src/real.py", ("helpers.py",)))

    def test_coming_back_in_follows_the_tree_links_not_the_disk(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp, "repo")
            (repo / "v2").mkdir(parents=True)
            (repo / "lib").symlink_to("v2")
            Path(tmp, "alias").symlink_to(repo)
            links = {"lib": "v1", "helpers.py": f"{tmp}/alias/lib/x.py"}
            tree = Tree(dict.fromkeys(["v1/x.py", "v2/x.py", *links], "blob"), links, repo, True)
            self.assertEqual(tree.resolve("helpers.py"), ("v1/x.py", ("helpers.py", "lib")))

    def test_dot_dot_outside_after_no_directory_stops(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp, "repo")
            repo.mkdir()
            Path(tmp, "file").touch()
            for target in ("missing", "file"):
                with self.subTest(target):
                    links = {"helpers.py": f"{tmp}/{target}/../repo/src/real.py"}
                    tree = Tree(dict.fromkeys(["src/real.py", "helpers.py"], "blob"), links, repo, True)
                    self.assertIsNone(tree.resolve("helpers.py")[0])

    def test_dot_dot_after_a_directory_without_tree_files_goes_on(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "build").mkdir()
            links = {"data": "build/../fixtures"}
            for disk, expected in ((True, {"data", "fixtures/x.json"}), (False, {"data"})):
                with self.subTest(disk=disk):
                    tree = Tree(dict.fromkeys(["fixtures/x.json", *links], "blob"), links, Path(tmp), disk)
                    self.assertEqual(tree.inputs({"data"}), expected)

    def test_a_link_loop_outside_the_tree_stops(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "one").symlink_to(Path(tmp, "two"))
            Path(tmp, "two").symlink_to(Path(tmp, "one"))
            tree = Tree({"helpers.py": "blob"}, {"helpers.py": f"{tmp}/one/x.py"}, Path(tmp, "repo"), True)
            self.assertIsNone(tree.resolve("helpers.py")[0])

    def test_dot_dot_after_a_link_on_disk_the_tree_lacks_goes_where_the_link_leads(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "build").symlink_to("deep/er")
            files = dict.fromkeys(["deep/impl.py", "deep/er/keep.txt", "impl.py"], "blob")
            for disk, expected in ((True, "deep/impl.py"), (False, None)):
                with self.subTest(disk=disk):
                    self.assertEqual(Tree(files, {}, Path(tmp), disk).resolve("build/../impl.py"), (expected, ()))

    def test_inputs_hold_the_links_passed_and_the_file_reached(self):
        self.assertEqual(self.tree.inputs({"lib/alias.py"}), {"lib", "util/alias.py", "real/impl.py"})

    def test_inputs_of_a_directory_link_follow_the_links_beneath(self):
        self.assertEqual(self.tree.inputs({"lib"}), {"lib", "util/mod.py", "util/alias.py", "real/impl.py"})

    def test_inputs_through_a_cycle_take_every_path_once(self):
        self.assertEqual(self.tree.inputs({"a"}), {"a", "b/c", "b/keep.txt"})
        self.assertEqual(self.tree.inputs({"loop"}), set(FILES))


class WorktreeBlobsTest(unittest.TestCase):
    def test_a_submodule_counts_by_its_checked_out_commit(self):
        repo = Repo({"a.py": "A = 1\n"}, CONFIG)
        self.addCleanup(repo.close)
        sub = Repo({"s.txt": "one\n"}, CONFIG)
        self.addCleanup(sub.close)
        first = sub.git("rev-parse", "HEAD")
        sub.write({"s.txt": "two\n"})
        second = sub.commit("two")
        repo.git("clone", "-q", str(sub.root), "sub")
        repo.git("update-index", "--add", "--cacheinfo", f"160000,{first},sub")
        self.assertEqual(worktree_blobs(repo.root)["sub"], f"160000:{second}")

    def test_an_untracked_nested_repository_counts_by_its_commit(self):
        repo = Repo({"a.py": "A = 1\n"}, CONFIG)
        self.addCleanup(repo.close)
        sub = Repo({"s.txt": "one\n"}, CONFIG)
        self.addCleanup(sub.close)
        repo.git("clone", "-q", str(sub.root), "vendor/lib")
        repo.git("init", "-q", "vendor/fresh")
        repo.write({"vendor/fresh/x.py": "X = 1\n"})
        head = sub.git("rev-parse", "HEAD")
        for env in ({}, {"GIT_DIR": str(repo.root / ".git")}):
            with self.subTest(env=env), mock.patch.dict(os.environ, env):
                blobs = worktree_blobs(repo.root)
                self.assertEqual(blobs["vendor/lib"], f"160000:{head}")
                self.assertEqual(blobs["vendor/fresh"], "160000:unborn")

    def test_a_hook_index_never_hides_a_tracked_file(self):
        repo = Repo({"a.py": "A = 1\n"}, CONFIG)
        self.addCleanup(repo.close)
        repo.write({"build/data.yml": "x: 1\n"})
        repo.git("add", "-f", "build/data.yml")
        repo.commit("force-add")
        hook = {**os.environ, "GIT_INDEX_FILE": str(repo.root / ".git" / "hook-index"), "GIT_DIR": str(repo.root / ".git")}
        subprocess.run(["git", "read-tree", "HEAD"], cwd=repo.root, env=hook, check=True)
        subprocess.run(["git", "rm", "-q", "--cached", "build/data.yml"], cwd=repo.root, env=hook, check=True)
        with mock.patch.dict(os.environ, hook):
            self.assertIn("build/data.yml", worktree_blobs(repo.root))

    def test_configuration_from_the_environment_reaches_git(self):
        repo = Repo({"a.py": "A = 1\n"}, CONFIG)
        self.addCleanup(repo.close)
        excludes = repo.root / ".git" / "extra-excludes"
        excludes.write_text("extra.py\n")
        repo.write({"extra.py": "X = 1\n"})
        counted = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.excludesFile", "GIT_CONFIG_VALUE_0": str(excludes)}
        for env in (counted, {"GIT_CONFIG_PARAMETERS": f"'core.excludesFile'='{excludes}'"}):
            with self.subTest(env=sorted(env)), mock.patch.dict(os.environ, env):
                self.assertNotIn("extra.py", worktree_blobs(repo.root))

    def test_a_submodule_head_git_cannot_read_fails_without_reading_the_outer_head(self):
        broken = {"vendor/lib/.git": "gitdir: ../../.git/modules/missing\n", "vendor/lib/.git/HEAD": "nonsense\n"}
        for path, text in broken.items():
            with self.subTest(path=path):
                repo = Repo({"a.py": "A = 1\n"}, CONFIG)
                self.addCleanup(repo.close)
                head = repo.git("rev-parse", "HEAD")
                repo.git("update-index", "--add", "--cacheinfo", f"160000,{head},vendor/lib")
                repo.write({path: text})
                self._assert_head_read_fails(repo)

    def test_a_nested_head_naming_an_unreadable_branch_fails(self):
        for ref in ("1" * 40 + "\n", "garbage\n", ""):
            with self.subTest(ref=ref):
                repo = Repo({"a.py": "A = 1\n"}, CONFIG)
                self.addCleanup(repo.close)
                repo.git("init", "-q", "-b", "main", "vendor/broken")
                repo.write({"vendor/broken/x.py": "X = 1\n", "vendor/broken/.git/refs/heads/main": ref})
                self._assert_head_read_fails(repo)

    def test_a_broken_head_below_a_directory_named_with_the_path_separator_is_never_read_from_above(self):
        repo = Repo({"a.py": "A = 1\n"}, CONFIG)
        self.addCleanup(repo.close)
        head = repo.git("rev-parse", "HEAD")
        repo.git("update-index", "--add", "--cacheinfo", f"160000,{head},ven{os.pathsep}dor/lib")
        repo.write({f"ven{os.pathsep}dor/lib/.git/HEAD": "nonsense\n"})
        self._assert_head_read_fails(repo)

    def test_a_nested_repository_missing_an_object_fails_without_fetching_it(self):
        for missing in ("HEAD", "HEAD^{tree}"):
            with self.subTest(missing):
                repo = Repo({"a.py": "A = 1\n"}, CONFIG)
                self.addCleanup(repo.close)
                repo.git("init", "-q", "-b", "main", "vendor")
                repo.write({"vendor/x.py": "X = 1\n"})
                nested, started = ("-C", "vendor"), repo.root / "started"
                repo.git(*nested, "add", "x.py")
                repo.git(*nested, "commit", "-q", "-m", "x")
                name = repo.git(*nested, "rev-parse", missing)
                (repo.root / "vendor" / ".git" / "objects" / name[:2] / name[2:]).unlink()
                settings = {
                    "core.repositoryformatversion": "1",
                    "extensions.partialClone": "origin",
                    "remote.origin.url": str(repo.root / "vendor"),
                    "remote.origin.promisor": "true",
                    "remote.origin.uploadpack": f"touch {started}; false",
                }
                for key, value in settings.items():
                    repo.git(*nested, "config", key, value)
                with self.assertRaises(subprocess.CalledProcessError):
                    worktree_blobs(repo.root)
                self.assertFalse(started.exists())

    def test_a_failing_git_call_carries_the_reason_git_gave(self):
        with tempfile.TemporaryDirectory() as folder:
            outside = {"GIT_CEILING_DIRECTORIES": str(Path(folder).parent), "LC_ALL": "C"}
            with mock.patch.dict(os.environ, outside), self.assertRaises(subprocess.CalledProcessError) as raised:
                worktree_blobs(Path(folder))
        self.assertIn("not a git repository", "".join(raised.exception.__notes__))

    def test_a_name_a_tag_shares_with_a_branch_resolves_to_no_commit(self):
        repo = Repo({"a.py": "A = 1\n"}, CONFIG)
        self.addCleanup(repo.close)
        head = repo.git("rev-parse", "HEAD")
        repo.git("update-ref", "refs/remotes/origin/main", head)
        repo.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        for name, full in {"origin/main": "refs/remotes/origin/main", "origin": "refs/remotes/origin/HEAD", "main": "refs/heads/main"}.items():
            with self.subTest(name=name):
                self.assertEqual(rev(repo.root, name), head)
                repo.git("tag", name)
                self.assertEqual([rev(repo.root, f"{name}{suffix}") for suffix in ("", "~0", "^{commit}", "@{0}")], [None] * 4)
                self.assertEqual([rev(repo.root, one) for one in (full, f"tags/{name}", "HEAD", head)], [head] * 4)
                repo.git("tag", "-d", name)

    def _assert_head_read_fails(self, repo):
        with self.assertRaises(subprocess.CalledProcessError) as raised:
            worktree_blobs(repo.root)
        self.assertIn("HEAD^{commit}", raised.exception.cmd)
        self.assertTrue(raised.exception.stderr.startswith(str(repo.root)), raised.exception.stderr)

    def test_an_unmerged_path_counts_by_its_content_on_disk(self):
        repo = Repo({"a.py": "A = 1\n"}, CONFIG)
        self.addCleanup(repo.close)
        repo.git("checkout", "-q", "-b", "side")
        repo.write({"a.py": "A = 2\n"})
        repo.commit("side")
        repo.git("checkout", "-q", "main")
        repo.write({"a.py": "A = 3\n"})
        repo.commit("main")
        with self.assertRaises(subprocess.CalledProcessError):
            repo.git("merge", "-q", "side")
        self.assertIn("a.py", repo.git("diff", "--name-only", "--diff-filter=U"))
        on_disk = repo.git("hash-object", "a.py")
        self.assertEqual(worktree_blobs(repo.root)["a.py"], f"100644:{on_disk}")

    def test_variables_that_change_how_git_reads_paths_or_attributes_never_reach_it(self):
        repo = Repo({"a.py": "A = 1\n"}, CONFIG)
        self.addCleanup(repo.close)
        repo.write({"b.py": "B = 1\n", "build/x.yml": "x: 1\n"})
        hostile = {"GIT_ATTR_SOURCE": "no-such-ref", "GIT_LITERAL_PATHSPECS": "1", "GIT_GLOB_PATHSPECS": "1"}
        with mock.patch.dict(os.environ, hostile):
            self.assertIn("b.py", worktree_blobs(repo.root))
            self.assertEqual(ignored_paths(repo.root, {"build/x.yml", "b.py"}), {"build/x.yml"})

    def test_hash_batches_keep_every_path_in_order_within_the_byte_limit(self):
        files = [f"{'d' * 200}/{index:04}.py" for index in range(2000)]
        found = list(batches(files))
        self.assertEqual([path for batch in found for path in batch], files)
        for batch in found:
            self.assertLessEqual(sum(len(path) + 1 for path in batch), HASH_BYTES)
            self.assertLessEqual(len(batch), HASH_BATCH)

    def test_toplevel_keeps_whitespace_that_ends_the_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp, "repo ")
            root.mkdir()
            env = {key: value for key, value in os.environ.items() if key not in LOCAL_GIT_ENV} | GIT_ENV
            subprocess.run(["git", "init", "-q", str(root)], check=True, env=env)
            self.assertEqual(toplevel(root), root.resolve())

    def test_the_test_repository_ignores_the_git_dir_a_hook_passes_on(self):
        outer = Repo({"a.py": "A = 1\n"}, CONFIG)
        self.addCleanup(outer.close)
        with mock.patch.dict(os.environ, {"GIT_DIR": str(outer.root / ".git"), "GIT_WORK_TREE": str(outer.root)}):
            inner = Repo({"b.py": "B = 1\n"}, CONFIG)
            self.addCleanup(inner.close)
        self.assertTrue((inner.root / ".git").is_dir())
        self.assertEqual(outer.git("log", "--format=%s"), "initial")

    def test_names_git_would_unquote_hash_their_own_content(self):
        repo = Repo({"a.py": "A = 1\n"}, CONFIG)
        self.addCleanup(repo.close)
        names = ["\"a.py\"", "a.py\r", "-a.py"]
        repo.write({name: "B = 2\n" for name in names})
        blobs = worktree_blobs(repo.root)
        for name in names:
            with self.subTest(name):
                self.assertNotEqual(blobs[name], blobs["a.py"])


class IgnoredPathsTest(unittest.TestCase):
    def test_a_path_git_refuses_counts_as_not_ignored_and_spares_the_others(self):
        repo = Repo({"a.py": "A = 1\n"}, CONFIG)
        self.addCleanup(repo.close)
        (repo.root / "link").symlink_to("build")
        self.assertEqual(ignored_paths(repo.root, {"link/x.yml", "build/x.yml", "a.py"}), {"build/x.yml"})
