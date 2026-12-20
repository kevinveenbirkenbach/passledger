import importlib
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path, PurePosixPath

from passledger.config import load
from passledger.fingerprint import PYTEST_CONFIGURATIONS, Inputs
from passledger.gitfs import Tree, commit_blobs, commit_links, ignored_paths, worktree_blobs, worktree_links
from tests.repo import CONFIG, Repo
from tests.test_imports import FILES, LINKS, SHARED, SHARED_LINKS

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = "v0.1.2"
ALIAS = "passledger_reference"
CHANGED = {"tests/test_new.py": "import src.util.extra\n", "src/calc.py": "import src.util.extra\n"}


def _reference(target: Path) -> dict:
    """
    Args:
        target: an empty directory that receives the reference package.

    Returns:
        the `load`, `Inputs` and `Tree` of passledger at the tag `REFERENCE`,
        imported as the package `ALIAS` so both versions run in one process.
    """
    listed = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", REFERENCE, "src/passledger"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if listed.returncode:
        raise AssertionError(f"{REFERENCE} is not fetched; run git fetch --tags")
    for path in listed.stdout.split():
        text = subprocess.run(
            ["git", "show", f"{REFERENCE}:{path}"], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout
        out = target / ALIAS / Path(path).relative_to("src/passledger")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(re.sub(r"\bfrom passledger\b", f"from {ALIAS}", text), encoding="utf-8")
    sys.path.insert(0, str(target))
    return {
        "load": importlib.import_module(f"{ALIAS}.config").load,
        "Inputs": importlib.import_module(f"{ALIAS}.fingerprint").Inputs,
        "Tree": importlib.import_module(f"{ALIAS}.gitfs").Tree,
    }


def _answers(load_config, inputs_type, tree_type, root, side, paths, hardened):
    """
    Args:
        load_config: the `load` of one passledger version.
        inputs_type: the `Inputs` of that version.
        tree_type: the `Tree` of that version.
        root: the fixture repository.
        side: the arguments of `Tree` for the worktree or the base side.
        paths: the files to query.
        hardened: the files later releases count on purpose and 0.1.2 did not:
            pytest configuration files and git-ignored Python sources on disk.

    Returns:
        per path its direct imports, its closure and its `Inputs.of` patterns
        and own inputs without `hardened`, and the unparsed files without
        `hardened`; whether a test is parsed is left out where its closure
        reaches a hardened file, since 0.1.2 made such a test always run.
    """
    inputs = inputs_type(load_config(root), tree_type(*side))
    answers = []
    for path in paths:
        closure = inputs.graph.closure(path, path)
        needs = inputs.of(path)
        answers.append(
            (
                sorted(inputs.graph.direct(path, ())),
                sorted(closure),
                needs.patterns,
                sorted(set(needs.own) - hardened),
                needs.parsed if not closure & hardened else None,
            )
        )
    return answers, sorted(inputs.graph.unparsed - hardened)


class ReferenceGraphTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.reference = _reference(Path(cls.tmp.name))

    @classmethod
    def tearDownClass(cls):
        sys.path.remove(cls.tmp.name)
        for name in [name for name in sys.modules if name == ALIAS or name.startswith(f"{ALIAS}.")]:
            del sys.modules[name]
        cls.tmp.cleanup()

    def assert_same_answers(self, files, links, changed):
        repo = Repo(files, CONFIG)
        self.addCleanup(repo.close)
        for link, target in links.items():
            (repo.root / link).parent.mkdir(parents=True, exist_ok=True)
            (repo.root / link).symlink_to(target)
        base = repo.commit("links")
        repo.write(changed)
        worktree = worktree_blobs(repo.root)
        sides = {
            "worktree": (worktree, worktree_links(repo.root, worktree), repo.root, True),
            "base": (commit_blobs(repo.root, base), commit_links(repo.root, base), repo.root, False),
        }
        on_disk = {path.relative_to(repo.root).as_posix() for path in repo.root.rglob("*.py")}
        hardened = {path for path in worktree if PurePosixPath(path).name in PYTEST_CONFIGURATIONS}
        hardened |= ignored_paths(repo.root, on_disk)
        for name, side in sides.items():
            paths = sorted(path for path in side[0] if path.endswith(".py"))
            with self.subTest(side=name):
                self.assertEqual(
                    _answers(
                        self.reference["load"],
                        self.reference["Inputs"],
                        self.reference["Tree"],
                        repo.root,
                        side,
                        paths,
                        hardened,
                    ),
                    _answers(load, Inputs, Tree, repo.root, side, paths, hardened),
                )

    def test_shared_repository_with_and_without_a_root_package(self):
        for rooted in ({}, {"__init__.py": ""}):
            with self.subTest(rooted=bool(rooted)):
                self.assert_same_answers({**SHARED, **rooted}, SHARED_LINKS, CHANGED)

    def test_graph_fixture_repository(self):
        self.assert_same_answers(FILES, LINKS, {"pkg/d.py": "import os\nimport pkg.sub.c\n"})


if __name__ == "__main__":
    unittest.main()
