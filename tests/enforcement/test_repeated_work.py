import ast
import gc
import os
import tempfile
import unittest
from collections import Counter
from pathlib import Path, PurePosixPath
from unittest import mock

from passledger import gitfs, lint, patterns
from passledger.config import ConfigError
from passledger.gitfs import worktree_links
from passledger.imports import ImportGraph
from passledger.imports.facts import Facts
from passledger.imports.tree import Tree
from tests.repo import CONFIG, Repo


def counted(owner, name, key):
    """
    Args:
        owner: the class or module that holds the function.
        name: its name.
        key: turns the arguments of a call into what is counted.

    Returns:
        The patch that counts every call and passes it on, and the counter.
    """
    calls, real = Counter(), getattr(owner, name)

    def call(*args, **kwargs):
        calls[key(*args)] += 1
        return real(*args, **kwargs)

    return mock.patch.object(owner, name, call), calls


class GraphTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def graph(self, files, links):
        for path, text in files.items():
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            (self.root / path).write_text(text, encoding="utf-8")
        for link, target in links.items():
            (self.root / link).symlink_to(target)
        return ImportGraph(self.root, Tree(dict.fromkeys([*files, *links], "blob"), links, self.root, True), (".",))

    def resolved(self, call):
        patch, calls = counted(Tree, "resolve", lambda _, path: path)
        with patch:
            call()
        return calls

    def test_the_package_of_several_imported_modules_is_searched_once(self):
        graph = self.graph({"tests/test_a.py": "import pkg.a\nimport pkg.b\nimport pkg.c\n", "pkg/a.py": ""}, {})
        patch, calls = counted(ImportGraph, "_search", lambda _, stem: str(stem))
        with patch:
            graph.closure("tests/test_a.py", "tests/test_a.py")
        self.assertEqual(calls["pkg"], 1)

    def test_paths_of_one_directory_walk_to_it_once(self):
        tree = Tree({}, {}, self.root, True)
        patch, calls = counted(Tree, "_untracked_link", lambda _, path: path)
        with patch:
            for name in ("x", "y", "z"):
                tree.resolve(f"a/b/{name}")
        self.assertEqual(calls, dict.fromkeys(["a", "a/b", "a/b/x", "a/b/y", "a/b/z"], 1))

    def test_the_packages_above_the_files_of_one_directory_are_looked_up_once(self):
        graph = self.graph({"pkg/__init__.py": "", "pkg/a.py": "", "pkg/b.py": ""}, {})
        calls = self.resolved(lambda: [graph._packages(path) for path in ("pkg/a.py", "pkg/b.py")])
        self.assertEqual(calls["pkg/__init__.py"], 1)

    def test_a_file_at_the_root_and_one_named_with_a_leading_slash_keep_their_own_packages(self):
        graph = self.graph({"__init__.py": ""}, {})
        self.assertEqual([graph._packages(path) for path in ("a.py", "/a.py")], [{"__init__.py"}, {"/__init__.py"}])

    def test_no_path_is_asked_for_a_link_when_its_directory_holds_none(self):
        graph = self.graph({"tests/test_a.py": "import json\nimport nowhere.x\n"}, {})
        patch, calls = counted(os, "readlink", os.fspath)
        with patch:
            graph.closure("tests/test_a.py", "tests/test_a.py")
        self.assertEqual(calls, {})

    def test_a_link_in_a_directory_that_cannot_be_listed_is_still_followed(self):
        (self.root / "tree").symlink_to("real")
        tree = Tree({"real/x.py": "blob"}, {}, self.root, True)
        with mock.patch.object(os, "scandir", side_effect=PermissionError):
            self.assertEqual(tree.resolve("tree/x.py"), ("real/x.py", ()))

    def test_a_directory_name_no_disk_can_hold_holds_no_link(self):
        self.assertEqual(Tree({}, {}, self.root, True).resolve("a\0b/x.py"), ("a\0b/x.py", ()))

    def test_a_name_no_binary_has_is_searched_in_no_cache_directory(self):
        graph = self.graph({"tests/test_a.py": "import helper\n", "tests/__pycache__/other.cpython-312.pyc": ""}, {})
        calls = self.resolved(lambda: graph.closure("tests/test_a.py", "tests/test_a.py"))
        self.assertEqual([path for path in calls if path.endswith("__pycache__")], [])

    def test_no_file_name_is_tried_beneath_a_missing_directory(self):
        graph = self.graph({"tests/test_a.py": "import nowhere.deep.x\n"}, {})
        calls = self.resolved(lambda: graph.closure("tests/test_a.py", "tests/test_a.py"))
        self.assertEqual([path for path in calls if path.startswith("nowhere/") and path.endswith(".py")], ["nowhere/__init__.py"])

    def test_links_submodules_and_binaries_count_beneath_a_missing_directory(self):
        graph = self.graph({"pkg/fast.so": ""}, {"lost": "gone/away"})
        graph.tree.blobs["sub"] = "160000:blob"
        found = {base: graph._module_files(PurePosixPath(base), ["fast", "x"]) for base in ("lost", "sub", "pkg/__pycache__", "gone")}
        self.assertEqual(found, {"lost": {"lost"}, "sub": {"sub"}, "pkg/__pycache__": {"pkg/fast.so"}, "gone": set()})

    def test_only_the_names_of_binaries_and_conftests_become_path_objects(self):
        tree = Tree(dict.fromkeys(["docs/a.txt", "src/a.py"], "blob"), {}, self.root, False)
        refused = mock.Mock(side_effect=AssertionError)
        with mock.patch("passledger.imports.PurePosixPath", refused), mock.patch("passledger.imports.binaries.PurePosixPath", refused):
            ImportGraph(self.root, tree, (".",))

    def test_the_links_of_the_worktree_are_found_without_path_objects(self):
        (self.root / "link").symlink_to("target")
        with mock.patch.object(Path, "is_symlink", side_effect=AssertionError):
            self.assertEqual(worktree_links(self.root, {"link": "blob", "target": "blob"}), {"link": "target"})

    def test_a_path_the_kernel_refuses_to_look_at_stops_the_search_for_links(self):
        with self.assertRaises(OSError):
            worktree_links(self.root, {"deep/" * 1000 + "link": "blob"})

    def test_the_submodules_above_a_path_are_found_without_path_objects(self):
        graph = self.graph({"vendor/a.py": ""}, {})
        graph.tree.blobs["vendor/sub"] = "160000:blob"
        with mock.patch("passledger.imports.PurePosixPath", side_effect=AssertionError):
            self.assertEqual(graph._submodule("vendor/sub/deep/x.py"), {"vendor/sub"})


class FactsTest(unittest.TestCase):
    def test_a_syntax_tree_is_walked_once(self):
        visits = []

        class Watched(ast.Pass):
            def __getattribute__(self, name):
                if name == "_fields":
                    visits.append(name)
                return super().__getattribute__(name)

        source = b"import os\npass\n"
        tree = ast.parse(source)
        tree.body[1] = Watched()
        self.assertEqual(Facts.of(tree, source), Facts(((0, "os", ()),), False))
        self.assertEqual(len(visits), 1)

    def test_a_file_that_holds_none_of_the_names_is_searched_for_none(self):
        source = b"import os\nprint(os.name)\n"
        names = ("_assigns_plugins", "_package_path_reads", "_reaches_path_module")
        with mock.patch.multiple("passledger.imports.facts", **dict.fromkeys(names, mock.DEFAULT)) as searches:
            Facts.of(ast.parse(source), source)
        self.assertEqual([name for name, search in searches.items() if search.called], [])


class RunTest(unittest.TestCase):
    def repo(self, files, config):
        repo = Repo(files, config)
        self.addCleanup(repo.close)
        return repo

    def test_a_glob_that_several_tests_share_is_read_against_the_tree_once(self):
        rule = "[[tool.passledger.default]]\ntest = '^tests/test_(?P<stem>.+)\\.py$'\ninputs = ['shared/**', 'data/{stem}/*.yml']\n"
        repo = self.repo({"tests/test_a.py": "", "tests/test_b.py": "", "shared/x.yml": ""}, CONFIG + rule)
        patch, calls = counted(patterns, "matcher", str)
        with patch:
            repo.select()
        self.assertEqual(calls["shared/**"], 1)

    def test_lint_checks_the_place_of_a_test_file_once_for_all_findings(self):
        repo = self.repo({"tests/test_a.py": "", "tests/test_b.py": ""}, CONFIG)
        patch, calls = counted(lint, "inside", lambda _, path: path.name)
        with patch:
            repo.run("lint")
        self.assertEqual(calls, {"test_a.py": 1, "test_b.py": 1})

    def test_a_file_that_equals_its_base_is_parsed_once(self):
        base = CONFIG.replace("[tool.passledger]\n", '[tool.passledger]\nbase = "main"\nbase-proof = "true"\n', 1)
        source = "# the worktree and the base hold these bytes\n"
        repo = self.repo({"tests/test_a.py": source}, base)
        patch, calls = counted(ast, "parse", bytes)
        with patch:
            self.assertEqual(repo.select(), [])
        self.assertEqual(calls[source.encode()], 1)

    def test_lint_reads_a_covers_value_against_the_tree_once(self):
        repo = self.repo({"conftest.py": "", "tests/test_a.py": "# covers: shared/*.yml\n", "shared/x.yml": ""}, CONFIG)
        patch, calls = counted(patterns, "matcher", str)
        with patch:
            self.assertEqual(repo.run("lint")[0], 0)
        self.assertEqual(calls["shared/*.yml"], 1)

    def test_lint_opens_a_test_file_once_for_its_covers_lines(self):
        repo = self.repo({"tests/test_a.py": "# covers: shared/*.yml\n", "tests/test_b.py": "", "shared/x.yml": ""}, CONFIG)
        patch, calls = counted(Path, "read_bytes", lambda path: path.name)
        with patch:
            repo.run("lint")
        self.assertEqual((calls["test_a.py"], calls["test_b.py"]), (1, 1))

    def test_only_a_line_that_names_cover_is_judged(self):
        path = self.repo({"tests/test_a.py": "import os\n\n# Covers: data/a.yml\n"}, CONFIG).root / "tests/test_a.py"
        with mock.patch.object(patterns, "NEAR_MISS", wraps=patterns.NEAR_MISS) as judged:
            self.assertEqual(patterns.misspelled(path), [3])
        self.assertEqual(judged.match.call_count, 1)

    def test_the_garbage_collector_rests_during_a_command_only(self):
        repo = self.repo({}, CONFIG)
        collecting = []

        def fail(_config):
            collecting.append(gc.isenabled())
            raise ConfigError("stopped")

        with mock.patch("passledger.cli.findings", fail):
            self.assertEqual(repo.run("lint")[0], 2)
        self.assertEqual((collecting, gc.isenabled()), ([False], True))

    def test_one_start_of_git_lists_the_modified_and_the_deleted_files(self):
        repo = self.repo({"data/a.yml": "", "data/b.yml": "", "data/c.yml": ""}, CONFIG)
        before = gitfs.worktree_blobs(repo.root)
        repo.write({"data/a.yml": "a: 1\n"})
        (repo.root / "data/b.yml").unlink()
        patch, calls = counted(gitfs, "_git", lambda _, *args: bool({"-d", "-m"} & set(args)))
        with patch:
            after = gitfs.worktree_blobs(repo.root)
        self.assertEqual({path for path in before if before[path] != after.get(path)}, {"data/a.yml", "data/b.yml"})
        self.assertEqual((calls[True], "data/b.yml" in after), (1, False))
