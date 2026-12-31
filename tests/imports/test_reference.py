import importlib
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path, PurePosixPath

from passledger.config import load
from passledger.fingerprint import PYTEST_CONFIGURATIONS, Inputs
from passledger.gitfs import (
    ignored_paths,
)
from passledger.imports.tree import Tree
from tests._repo import CONFIG, Repo
from tests.imports.test_graph import FILES, LINKS, SHARED, SHARED_LINKS

ROOT = Path(__file__).resolve().parents[2]
REFERENCE = "v0.1.2"
ALIAS = "passledger_reference"
CHANGED = {"tests/test_new.py": "import src.util.extra\n", "src/calc.py": "import src.util.extra\n"}


def _reference(target: Path) -> tuple:
    """
    Args:
        target: an empty directory that receives the reference package.

    Returns:
        the `load`, `Inputs` and `Tree` of passledger at the tag `REFERENCE`,
        imported as the package `ALIAS` so both versions run in one process;
        a checkout without the tag skips the comparison, except in CI, whose
        full-history checkout must hold it.
    """
    listed = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", REFERENCE, "src/passledger"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if listed.returncode:
        missing = f"{REFERENCE} is not fetched; run git fetch --tags"
        if os.environ.get("CI"):
            raise AssertionError(missing)
        raise unittest.SkipTest(missing)
    for path in listed.stdout.split():
        text = subprocess.run(
            ["git", "show", f"{REFERENCE}:{path}"], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout
        out = target / ALIAS / Path(path).relative_to("src/passledger")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(re.sub(r"\bfrom passledger\b", f"from {ALIAS}", text), encoding="utf-8")
    sys.path.insert(0, str(target))
    return (
        importlib.import_module(f"{ALIAS}.config").load,
        importlib.import_module(f"{ALIAS}.fingerprint").Inputs,
        importlib.import_module(f"{ALIAS}.gitfs").Tree,
    )


def _files(paths):
    return {path for path in paths if PurePosixPath(path).name != "__path__"}


def _answers(version, side, paths, hardened):
    """
    Args:
        version: the `load`, `Inputs` and `Tree` of one passledger version.
        side: the arguments of `Tree` for the worktree or the base side; its
            third item is the fixture repository.
        paths: the files to query.
        hardened: the files later releases count on purpose and 0.1.2 did not:
            pytest configuration files and git-ignored Python sources on disk.
            The `__path__` of a folder an import names, which 0.1.2 did not
            count either, is left out of every answer.

    Returns:
        per path its direct imports, its closure and its `Inputs.of` patterns
        and own inputs without `hardened`, and the unparsed files without
        `hardened`; whether a test is parsed is left out where its closure
        reaches a hardened file, since 0.1.2 made such a test always run.
    """
    load_config, inputs_type, tree_type = version
    inputs = inputs_type(load_config(side[2]), tree_type(*side))
    answers = []
    for path in paths:
        closure = _files(inputs.graph.closure(path, path))
        needs = inputs.of(path)
        answers.append(
            (
                sorted(_files(inputs.graph.direct(path, ()))),
                sorted(closure),
                needs.patterns,
                sorted(_files(needs.own) - hardened),
                needs.parsed if not closure & hardened else None,
            )
        )
    return answers, sorted(inputs.graph.unparsed - hardened)


class ReferenceGraphTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.reference = _reference(Path(cls.tmp.name))

    @classmethod
    def tearDownClass(cls):
        sys.path.remove(cls.tmp.name)
        for name in [name for name in sys.modules if name == ALIAS or name.startswith(f"{ALIAS}.")]:
            del sys.modules[name]

    def assert_same_answers(self, files, links, changed):
        repo = Repo(files, CONFIG)
        self.addCleanup(repo.close)
        for link, target in links.items():
            (repo.root / link).parent.mkdir(parents=True, exist_ok=True)
            (repo.root / link).symlink_to(target)
        base = repo.commit("links")
        repo.write(changed)
        sides = repo.sides(base)
        worktree = sides["worktree"][0]
        on_disk = {path.relative_to(repo.root).as_posix() for path in repo.root.rglob("*.py")}
        hardened = {path for path in worktree if PurePosixPath(path).name in PYTEST_CONFIGURATIONS}
        hardened |= ignored_paths(repo.root, on_disk)
        for name, side in sides.items():
            paths = sorted(path for path in side[0] if path.endswith(".py"))
            with self.subTest(side=name):
                self.assertEqual(
                    _answers(self.reference, side, paths, hardened),
                    _answers((load, Inputs, Tree), side, paths, hardened),
                )

    def test_shared_repository_with_and_without_a_root_package(self):
        for rooted in ({}, {"__init__.py": ""}):
            with self.subTest(rooted=bool(rooted)):
                self.assert_same_answers({**SHARED, **rooted}, SHARED_LINKS, CHANGED)

    def test_graph_fixture_repository(self):
        self.assert_same_answers(FILES, LINKS, {"pkg/d.py": "import os\nimport pkg.sub.c\n"})


if __name__ == "__main__":
    unittest.main()
