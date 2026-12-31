import tempfile
import unittest
from pathlib import Path

from passledger.config import load
from passledger.fingerprint import Inputs, Needs
from passledger.gitfs import worktree_blobs, worktree_links
from passledger.imports.tree import Tree
from passledger.observe.propose import EVERYTHING, Proposer, reduced, rendered
from passledger.observe.run import Recording
from passledger.observe.write import write
from passledger.patterns import declared, matcher
from tests._repo import Repo

CONFIG = """
[tool.passledger]
ledger = ".ledger/ledger.sqlite3"
global = ["shared/**"]

[[tool.passledger.suite]]
name = "unit"
tests = ["tests/**/test_*.py"]
"""

FILES = {
    "data/a.yml": "a: 1\n",
    "data/b.yml": "b: 1\n",
    "data/nested/c.yml": "c: 1\n",
    "shared/s.yml": "s: 1\n",
    "sub/conftest.py": "",
    "lib/a.py": "",
    "my dir/my file.txt": "",
    "tests/test_x.py": "",
}


class ProposerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        repo = Repo(FILES, CONFIG)
        cls.addClassCleanup(repo.close)
        (repo.root / "alias").symlink_to("data")
        (repo.root / "away").symlink_to("../gone/../x.yml")
        repo.commit("links")
        tracked = worktree_blobs(repo.root)
        cls.inputs = Inputs(load(repo.root), Tree(tracked, worktree_links(repo.root, tracked), repo.root, True))

    def proposer(self, accesses):
        recording = Recording({path: tuple(kinds) for path, kinds in accesses.items()}, {}, {}, "", ())
        return Proposer(self.inputs, [recording]), recording

    def requirements(self, accesses, own=()):
        proposer, recording = self.proposer(accesses)
        return proposer.requirements(recording.accesses, set(own))

    def reasons(self, accesses):
        proposer, recording = self.proposer(accesses)
        return proposer.reasons(recording.accesses)

    def test_a_listing_requires_every_file_beneath_the_directory(self):
        self.assertEqual(self.requirements({"data": ["list"]}), {("data", True)})
        self.assertEqual(self.requirements({"data/a.yml": ["read"]}), {("data/a.yml", False)})

    def test_a_missing_path_requires_its_parent_directory(self):
        self.assertEqual(self.requirements({"data/none.yml": ["stat"]}), {("data", True)})
        self.assertEqual(self.requirements({"none.yml": ["stat"]}), {EVERYTHING})

    def test_a_missing_directory_widens_to_its_nearest_ancestor_holding_a_file(self):
        self.assertEqual(self.requirements({"data/empty": ["list"]}), {("data", True)})
        self.assertEqual(self.requirements({"data/gone/none.yml": ["stat"]}), {("data", True)})
        self.assertEqual(self.requirements({"other/out.txt": ["stat"]}), {EVERYTHING})

    def test_a_root_listing_requires_every_file_but_a_root_stat_nothing(self):
        self.assertEqual(self.requirements({"": ["list"]}), {EVERYTHING})
        self.assertEqual(self.requirements({"": ["stat"]}), set())

    def test_writes_require_nothing(self):
        self.assertEqual(self.requirements({"data/a.yml": ["write"], "data/new.yml": ["write"]}), set())

    def test_git_ignored_paths_require_nothing(self):
        self.assertEqual(self.requirements({"build/out.txt": ["stat"]}), set())
        self.assertEqual(self.requirements({"data/out.txt": ["stat"]}), {("data", True)})

    def test_global_inputs_and_conftests_require_nothing(self):
        accesses = {"shared/s.yml": ["read"], "shared": ["list"], "shared/new.yml": ["stat"], "sub/conftest.py": ["read"]}
        self.assertEqual(self.requirements(accesses), set())

    def test_own_inputs_require_nothing(self):
        self.assertEqual(self.requirements({"lib/a.py": ["read"]}, own={"lib/a.py"}), set())
        self.assertEqual(self.requirements({"lib/a.py": ["read"]}), {("lib/a.py", False)})

    def test_a_directory_stat_requires_its_files_unless_a_read_below_anchors_it(self):
        self.assertEqual(self.requirements({"data": ["stat"]}), {("data", True)})
        self.assertEqual(self.requirements({"data": ["stat"], "data/a.yml": ["read"]}), {("data/a.yml", False)})

    def test_a_link_on_the_way_is_required_with_the_file_it_reaches(self):
        self.assertEqual(self.requirements({"alias/a.yml": ["read"]}), {("alias", False), ("data/a.yml", False)})

    def test_a_missing_path_beyond_a_link_requires_the_link_and_the_parent_it_reaches(self):
        self.assertEqual(self.requirements({"alias/none.yml": ["stat"]}), {("alias", False), ("data", True)})
        self.assertEqual(self.requirements({"alias/gone/none.yml": ["stat"]}), {("alias", False), ("data", True)})

    def test_the_git_directory_requires_nothing(self):
        self.assertEqual(self.requirements({".git/config": ["read"], ".git": ["list"]}), set())

    def test_a_parent_step_after_an_existing_directory_requires_where_it_leads(self):
        self.assertEqual(self.requirements({"data/../other/x.yml": ["stat"]}), {EVERYTHING})
        self.assertEqual(self.requirements({"data/../data/none.yml": ["stat"]}), {("data", True)})

    def test_a_parent_step_after_a_component_that_is_no_directory_is_unresolvable(self):
        paths = ("other/../data/a.yml", "data/missing/../../other/a.yml", "data/gone/x/../../none.yml", "data/nested/gone/../none.yml")
        for path in (*paths, "alias/gone/../none.yml", "data/a.yml/../b.yml"):
            with self.subTest(path=path):
                self.assertEqual(self.reasons({path: ["stat"]}), {"unresolvable": [path]})
        kept = {"data/../data/none.yml": ["stat"], "alias/../lib/a.py": ["read"], "../outside.txt": ["read"], "data/gone/../new.yml": ["write"]}
        self.assertEqual(self.reasons(kept), {})

    def test_a_link_with_a_parent_step_after_a_missing_folder_outside_the_repository_requires_every_file(self):
        self.assertEqual(self.reasons({"away": ["stat"]}), {})
        self.assertIn(EVERYTHING, self.requirements({"away": ["stat"]}))

    def test_a_parent_step_out_of_the_repository_requires_nothing(self):
        self.assertEqual(self.requirements({"../outside.txt": ["read"], "data/../../outside": ["list"]}), set())

    def test_a_root_file_named_like_the_reason_token_is_declared_by_its_value(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "test_x.py"
        path.write_text("", encoding="utf-8")
        write(path, tuple(rendered({("reason:", False)})))
        (value,) = declared(path)
        self.assertTrue(matcher(value).search("reason:"))

    def test_reduced_drops_what_a_wider_tree_holds(self):
        found = {("data", True), ("data/a.yml", False), ("data/nested", True), ("lib/a.py", False)}
        self.assertEqual(reduced(found), {("data", True), ("lib/a.py", False)})
        self.assertEqual(reduced(found | {EVERYTHING}), {EVERYTHING})

    def test_rendered_values_select_their_path_only_and_hold_no_whitespace(self):
        cases = (("my dir/my file.txt", False), ("my dir", True), ("data/a.yml", False), ("data", True), ("data/\udcff.yml", False))
        for path, tree in cases:
            with self.subTest(path=path, tree=tree):
                (value,) = rendered({(path, tree)})
                self.assertEqual(value.split(), [value])
                self.assertTrue(value.isascii())
                inside, outside = (f"{path}/x", f"{path}x/y") if tree else (path, f"{path}x")
                self.assertTrue(matcher(value).search(inside))
                self.assertFalse(matcher(value).search(outside))

    def test_a_file_outside_the_declared_inputs_is_uncovered_and_fixed_beside_them(self):
        proposer, _ = self.proposer({})
        needs = Needs(("data/a.yml",), ("pyproject.toml", "tests/test_x.py"), True)
        outside = proposer.uncovered({("data/a.yml", False), ("data/b.yml", False)}, needs)
        self.assertEqual(outside, {("data/b.yml", False)})
        self.assertEqual(proposer.fix(needs, outside, set()), ["data/a.yml", "data/b.yml"])

    def test_a_glob_is_proposed_beside_the_requirements_unless_a_tree_holds_it(self):
        proposer, _ = self.proposer({})
        cases = (
            (set(), ["data/*.yml"]),
            ({("data/a.yml", False)}, ["data/*.yml", "data/a.yml"]),
            ({("data", True)}, ["data/**"]),
            ({("lib/a.py", False), ("data/nested", True)}, ["data/*.yml", "data/nested/**", "lib/a.py"]),
            ({EVERYTHING}, ["**"]),
        )
        for requirements, expected in cases:
            with self.subTest(requirements=requirements):
                self.assertEqual(proposer.proposal(requirements, ("data/*.yml",)), expected)

    def test_a_glob_beneath_a_global_tree_or_naming_a_global_input_is_not_proposed(self):
        proposer, _ = self.proposer({})
        self.assertEqual(proposer.proposal(set(), ("shared/*.yml", "shared/**/**", "**/*.yml")), ["**/*.yml"])

    def test_a_glob_is_held_by_itself_or_a_tree_above_its_first_wildcard(self):
        proposer, _ = self.proposer({})
        held = (("data/*.yml",), ("data/**",), ("**",), ("data/**/**",), ("**/**",), ("**/**/**",))
        held += (("data/*.yml", "lib/a.py"),)
        loose = (("data/a.yml",), ("data/*",), ("data/nested/**",), ("re:\\Adata/.*\\.yml\\Z",), ("lib/a.py",))
        cases = [(patterns, set()) for patterns in held] + [(patterns, {"data/*.yml"}) for patterns in loose]
        for patterns, expected in cases:
            with self.subTest(patterns=patterns):
                self.assertEqual(proposer.unheld(("data/*.yml",), Needs(patterns, ("tests/test_x.py",), True)), expected)

    def test_a_glob_with_a_wildcard_directory_is_held_only_above_it(self):
        proposer, _ = self.proposer({})
        needs = Needs(("data/nested/**",), ("tests/test_x.py",), True)
        self.assertEqual(proposer.unheld(("data/*/c.yml", "data/nested/*.yml"), needs), {"data/*/c.yml"})

    def test_a_bracket_is_a_literal_character_of_the_glob_prefix(self):
        proposer, _ = self.proposer({})
        needs = Needs(("data/[abc]/**",), ("tests/test_x.py",), True)
        self.assertEqual(proposer.unheld(("data/[abc]/*.yml",), needs), set())

    def test_a_glob_matching_no_file_gives_way_to_the_nearest_tree_holding_one(self):
        proposer, _ = self.proposer({})
        cases = (("data/*.txt", ["data/**", "lib/a.py"]), ("data/gone/*.yml", ["data/**", "lib/a.py"]), ("gone/*.yml", ["**"]))
        for glob, expected in cases:
            with self.subTest(glob=glob):
                self.assertEqual(proposer.proposal({("lib/a.py", False)}, (glob,)), expected)
        needs = Needs(("lib/a.py",), ("tests/test_x.py",), True)
        self.assertEqual(proposer.fix(needs, set(), {"data/*.txt"}), ["data/**", "lib/a.py"])

    def test_a_loose_glob_joins_the_fix_unless_its_tree_does(self):
        proposer, _ = self.proposer({})
        needs = Needs(("data/a.yml",), ("tests/test_x.py",), True)
        self.assertEqual(proposer.fix(needs, set(), {"data/*.yml"}), ["data/*.yml", "data/a.yml"])
        self.assertEqual(proposer.fix(needs, {("data", True)}, {"data/*.yml"}), ["data/**"])
        self.assertEqual(proposer.fix(needs, {EVERYTHING}, {"data/*.yml"}), ["**"])
        self.assertEqual(proposer.fix(Needs(("**/**",), ("tests/test_x.py",), True), {("data", True)}, set()), ["**"])

    def test_a_tree_is_covered_only_by_a_value_naming_it_or_an_ancestor_as_a_whole_tree(self):
        proposer, _ = self.proposer({})
        covered = (
            ("data/nested", ("data/nested/**",)),
            ("data/nested", ("data/**",)),
            ("data/nested", ("**",)),
            ("data/nested", ("data/**/**",)),
            ("data/nested", ("**/**",)),
            ("my dir", tuple(rendered({("my dir", True)}))),
        )
        partial = (
            ("data", ("data/*.yml", "data/nested/*.yml")),
            ("data", ("data", "data/*", "data/*/*", "data/**/x")),
            ("data", ("data/*", "re:\\Adata(?:/[0-9a-f]+)*\\Z")),
            ("data", ("re:\\Adata(?:/\\d.*)?\\Z",)),
            ("data", ("re:\\Adata/.*", "data")),
            ("data", ("**/*.yml",)),
            ("data/nested", ("re:\\Adata/nested/",)),
            ("data/nested", ("data/nested/*/**",)),
        )
        cases = [(path, patterns, set()) for path, patterns in covered]
        cases += [(path, patterns, {(path, True)}) for path, patterns in partial]
        for path, patterns, expected in cases:
            with self.subTest(path=path, patterns=patterns):
                needs = Needs(patterns, ("tests/test_x.py",), True)
                self.assertEqual(proposer.uncovered({(path, True)}, needs), expected)


class SelectsEveryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        repo = Repo(FILES, CONFIG)
        cls.addClassCleanup(repo.close)
        (repo.root / "links").mkdir()
        (repo.root / "links/root").symlink_to("..")
        (repo.root / "links/data").symlink_to("../data")
        repo.commit("links")
        tracked = worktree_blobs(repo.root)
        cls.inputs = Inputs(load(repo.root), Tree(tracked, worktree_links(repo.root, tracked), repo.root, True))

    def test_a_link_to_the_root_selects_every_file_but_one_to_a_directory_does_not(self):
        self.assertTrue(self.inputs.selects_every(("links/root",)))
        self.assertFalse(self.inputs.selects_every(("links/data",)))

    def test_values_that_match_every_path_select_every_file(self):
        for values in (("**",), ("**/*",), ("re:.*",), ("re:^",), ("data/**", "re:^(?!data/)")):
            with self.subTest(values=values):
                self.assertTrue(self.inputs.selects_every(values))

    def test_values_that_miss_a_path_or_none_select_less(self):
        for values in (("data/**",), ("*",), ()):
            with self.subTest(values=values):
                self.assertFalse(self.inputs.selects_every(values))
