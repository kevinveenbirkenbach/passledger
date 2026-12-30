from __future__ import annotations

import hashlib
import os
import secrets
from collections import defaultdict
from pathlib import PurePosixPath
from typing import NamedTuple

from passledger import __version__
from passledger.config import CONFIG_FILE, Config, inside
from passledger.imports import ImportGraph
from passledger.imports.tree import Tree
from passledger.patterns import Covers, covers, matching, text

ALWAYS = "always-"
NAMESAKE_OPTIONS = (("consider_namespace_packages",), ("import-mode", "append"))
PYTEST_CONFIGURATIONS = ("pytest.toml", ".pytest.toml", "pytest.ini", ".pytest.ini", "pyproject.toml", "tox.ini", "setup.cfg")


class Needs(NamedTuple):
    patterns: tuple[str, ...]
    own: tuple[str, ...]
    parsed: bool


class Inputs:
    """
    Args:
        config: the repository's passledger configuration.
        tree: the files and symbolic links of the tree the inputs describe.
    """

    def __init__(self, config: Config, tree: Tree) -> None:
        self.config = config
        self.tree = tree
        self.files = set(tree.blobs)
        self.ordered = tuple(sorted(self.files))
        self.sources = self._mirror_sources()
        self.graph = ImportGraph(config.root, tree, config.python_roots)
        self._namesakes = self._finds_namesakes()
        self._expanded: dict[str, set[str]] = {}
        self._matches: dict[tuple[str, ...], tuple[str, ...]] = {}
        self._every: dict[tuple[str, ...], bool] = {}
        self._covers: dict[str, Covers] = {}
        self._needs: dict[str, Needs] = {}

    def _mirror_sources(self) -> dict[str, list[str]]:
        sources: dict[str, list[str]] = defaultdict(list)
        for path in self.ordered:
            for rule in self.config.mirrors:
                for test in rule.expand(path):
                    sources[test].append(path)
        return sources

    def _stored(self, path: str) -> bool:
        return self.tree.is_file(path) and inside(self.config.root, self.config.root / path)

    def _finds_namesakes(self) -> bool:
        files = [path for path in self.ordered if path.rpartition("/")[2] in PYTEST_CONFIGURATIONS]
        if not all(map(self._stored, files)):
            return True
        named = (*(value for _, value in self.config.relative_env), *(text(self.config.root / path) for path in files))
        return any(all(word in part for word in option) for part in named for option in NAMESAKE_OPTIONS)

    def matches(self, values: tuple[str, ...]) -> tuple[str, ...]:
        """
        Args:
            values: globs or `re:` expressions.

        Returns:
            The sorted tree paths they match, with everything a symbolic link
            among them reaches, each value read against the tree once until
            `forget_disk`.
        """
        if values not in self._matches:
            self._matches[values] = tuple(sorted(set().union(*(self._expand(value) for value in values))))
        return self._matches[values]

    def _expand(self, value: str) -> set[str]:
        if value not in self._expanded:
            self._expanded[value] = self.tree.inputs(set(matching((value,), self.ordered)))
        return self._expanded[value]

    def selects_every(self, values: tuple[str, ...]) -> bool:
        """
        Args:
            values: globs or `re:` expressions.

        Returns:
            Whether the files they select, with everything a symbolic link
            among them reaches, as `matches` expands them, are every file of
            the tree, judged once per values until `forget_disk`.
        """
        if values not in self._every:
            self._every[values] = bool(values) and self.files <= set(self.matches(values))
        return self._every[values]

    def covers(self, test: str) -> Covers:
        """
        Args:
            test: a repository-relative test file.

        Returns:
            What its lines declare and misspell, read from disk once until `forget_disk`.
        """
        if test not in self._covers:
            self._covers[test] = covers(self.config.root / test)
        return self._covers[test]

    def forget_disk(self) -> None:
        for answers in (self._covers, self._expanded, self._matches, self._every):
            answers.clear()
        self.tree.forget_disk()

    def patterns(self, test: str) -> tuple[str, ...]:
        """
        Args:
            test: a repository-relative test file.

        Returns:
            Its effective inputs, without its own paths and the global
            inputs: its `covers:` values, or those of the first matching
            default rule when it declares none, sorted.
        """
        values = self.covers(test).values()
        if not values:
            values = next((expanded for rule in self.config.defaults if (expanded := rule.expand(test))), ())
        return tuple(sorted(set(values)))

    def of(self, test: str) -> Needs:
        """
        Args:
            test: a repository-relative test file.

        Returns:
            What decides the test's outcome besides the global inputs: its
            `covers:` values, or those of the first matching default rule when
            it declares none, and its own paths: the test, the
            `pyproject.toml` the configuration comes from, through its links
            too, since the working tree's configuration also decides the base
            fingerprint, its mirrored sources and, for a Python test, every `conftest.py` above it and every
            other one the tree stores, since pytest loads those of every
            collected directory into one session whose hooks reach every test,
            and the import closure of the test and those, resolved from the
            test's `sys.path`, with the `namesakes` of each where a pytest
            configuration file or `PYTEST_ADDOPTS` names
            `consider_namespace_packages` or the import mode `append`, or such
            a file is a link that reaches no file of the tree or lies outside the repository on disk, and every compiled module (`.so`, `.pyd`,
            `.pyc`) the tree stores, since Python may load one in place of
            any source, and every pytest configuration file name in the
            test's directory and each one above it, since pytest takes the
            first of them above the common directory of the paths it runs,
            with every symbolic link passed and every file reached, plus the
            links the `sys.path` entries of the test pass, by their text alone,
            and each module of the closure on disk that is no tree file, which the
            fingerprint takes by its digest in `ImportGraph.disk_sources`;
            `parsed` is false when Python could not parse the test or
            a file of its closure, or the closure imports a compiled module or
            the tree stores a compiled form of the test or a conftest, whose
            own imports passledger cannot see.
        """
        if test not in self._needs:
            own = {test, CONFIG_FILE}
            if test.endswith(".py"):
                roots = {test, *self.graph.conftests(test), *self.graph.stored_conftests}
                own |= roots.union(*(self.graph.closure(root, test) for root in roots))
                if self._namesakes:
                    own = self.graph.namesakes(roots, test, own)
            parsed = not own & self.graph.unparsed
            own.update(self.sources[test])
            if test.endswith(".py"):
                own |= self.graph.binaries.stored | _pytest_configurations(test)
            links = self.graph.search.links(test) if test.endswith(".py") else set()
            found = self.tree.inputs(own) | links | (own & self.graph.disk_sources.keys())
            self._needs[test] = Needs(self.patterns(test), tuple(sorted(found)), parsed)
        return self._needs[test]


class Fingerprinter:
    """
    Args:
        inputs: the input paths of the working tree.
        blobs: path to git blob id of the tree the fingerprints describe.
        salt_env: names of environment variables whose values enter every
            fingerprint, besides the `relative_env` of the configuration.
        suite: the suite the fingerprints are for, so a pass under one suite
            never skips a test in another.
    """

    def __init__(self, inputs: Inputs, blobs: dict[str, str], salt_env: tuple[str, ...], suite: str) -> None:
        self.inputs = inputs
        self.blobs = blobs
        self._groups: dict[tuple[str, ...], str] = {}
        salt = hashlib.sha256(_bytes(f"passledger {__version__}\nsuite {suite}\n"))
        for name, value in inputs.config.relative_env:
            salt.update(_bytes(f"relative {name}\0{value!r}\n"))
        for name in salt_env:
            salt.update(f"env {name}\0{os.environ.get(name)!r}\n".encode())
        self._salt = salt.hexdigest()

    def _update(self, sha: hashlib._Hash, paths: tuple[str, ...]) -> None:
        disk = self.inputs.graph.disk_sources
        for path in paths:
            sha.update(_bytes(f"{path}\0{disk.get(path) or self.blobs.get(path)}\n"))

    def _group(self, values: tuple[str, ...]) -> str:
        if values not in self._groups:
            sha = hashlib.sha256()
            self._update(sha, self.inputs.matches(values))
            self._groups[values] = sha.hexdigest()
        return self._groups[values]

    def of(self, test: str) -> str:
        """
        Args:
            test: a repository-relative test file.

        Returns:
            The hex sha256 fingerprint over the salt, the global inputs, the
            test's patterns and its own paths; a pattern group is hashed once
            per tree, however many tests share it. A test whose import closure
            is not fully parsed gets a random fingerprint starting with
            `ALWAYS`, so it always runs and record knows why it changed.
        """
        needs = self.inputs.of(test)
        if not needs.parsed:
            return f"{ALWAYS}{secrets.token_hex(32)}"
        sha = hashlib.sha256(_bytes(f"{self._salt}\0{test}\n"))
        sha.update(f"global {self._group(self.inputs.config.global_inputs)}\n".encode())
        sha.update(f"covers {self._group(needs.patterns)}\n".encode())
        self._update(sha, needs.own)
        return sha.hexdigest()


def _pytest_configurations(test: str) -> set[str]:
    return {(parent / name).as_posix() for parent in PurePosixPath(test).parents for name in PYTEST_CONFIGURATIONS}


def _bytes(text: str) -> bytes:
    return text.encode("utf-8", "surrogateescape")
