from __future__ import annotations

import hashlib
import os
import secrets
from collections import defaultdict
from pathlib import PurePosixPath
from typing import NamedTuple

from passledger import __version__
from passledger.config import CONFIG_FILE, Config
from passledger.gitfs import Tree
from passledger.imports import ImportGraph
from passledger.patterns import declared, matcher, select

ALWAYS = "always-"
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
        self.sources = self._mirror_sources()
        self.graph = ImportGraph(config.root, tree, config.python_roots)
        self._matches: dict[tuple[str, ...], tuple[str, ...]] = {}
        self._every: dict[tuple[str, ...], bool] = {}
        self._needs: dict[str, Needs] = {}

    def _mirror_sources(self) -> dict[str, list[str]]:
        sources: dict[str, list[str]] = defaultdict(list)
        for path in sorted(self.files):
            for rule in self.config.mirrors:
                for test in rule.expand(path):
                    sources[test].append(path)
        return sources

    def matches(self, values: tuple[str, ...]) -> tuple[str, ...]:
        """
        Args:
            values: globs or `re:` expressions.

        Returns:
            The sorted tree paths they match, computed once per values, with
            everything a symbolic link among them reaches.
        """
        if values not in self._matches:
            self._matches[values] = tuple(sorted(self.tree.inputs(set(select(values, self.files)))))
        return self._matches[values]

    def selects_every(self, values: tuple[str, ...]) -> bool:
        """
        Args:
            values: globs or `re:` expressions.

        Returns:
            Whether they match every path of the tree, judged once per values
            by a check that stops at the first path none of them matches.
        """
        if values not in self._every:
            compiled = [matcher(value) for value in values]
            self._every[values] = bool(compiled) and all(any(pattern.search(path) for pattern in compiled) for path in self.files)
        return self._every[values]

    def patterns(self, test: str) -> tuple[str, ...]:
        """
        Args:
            test: a repository-relative test file.

        Returns:
            Its effective inputs, without its own paths and the global
            inputs: its `covers:` values, or those of the first matching
            default rule when it declares none, sorted.
        """
        values = declared(self.config.root / test)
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
            test's `sys.path`, and every compiled module (`.so`, `.pyd`,
            `.pyc`) the tree stores, since Python may load one in place of
            any source, and every pytest configuration file name in the
            test's directory and each one above it, since pytest takes the
            first of them above the common directory of the paths it runs,
            with every symbolic link passed and every file reached, plus each
            module of the closure on disk that is no tree file, which the
            fingerprint takes by its digest in `ImportGraph.disk_sources`;
            `parsed` is false when Python could not parse the test or
            a file of its closure, or the closure imports a compiled module or
            the tree stores a compiled form of the test or a conftest, whose
            own imports passledger cannot see.
        """
        if test not in self._needs:
            own = {test, CONFIG_FILE, *self.sources[test]}
            if test.endswith(".py"):
                roots = {test, *self.graph.conftests(test), *self.graph.stored_conftests}
                own |= roots.union(*(self.graph.closure(root, test) for root in roots))
            parsed = not own & self.graph.unparsed
            if test.endswith(".py"):
                own |= self.graph.stored_compiled | _pytest_configurations(test)
            found = self.tree.inputs(own) | (own & self.graph.disk_sources.keys())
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
