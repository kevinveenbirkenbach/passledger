from __future__ import annotations

import hashlib
import os
from collections import defaultdict
from collections.abc import Iterable
from typing import NamedTuple

from passledger import __version__
from passledger.config import Config
from passledger.imports import ImportGraph
from passledger.patterns import declared, select


class Needs(NamedTuple):
    patterns: tuple[str, ...]
    own: tuple[str, ...]


class Inputs:
    """
    Args:
        config: the repository's passledger configuration.
        files: every repository-relative path of the working tree.
    """

    def __init__(self, config: Config, files: set[str]) -> None:
        self.config = config
        self.files = files
        self.sources = self._mirror_sources()
        self.graph = ImportGraph(config.root, files, config.python_roots)
        self._matches: dict[tuple[str, ...], tuple[str, ...]] = {}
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
            The sorted working tree paths they match, computed once per values,
            with the in-repository target of every symbolic link among them.
        """
        if values not in self._matches:
            self._matches[values] = self._with_targets(select(values, self.files))
        return self._matches[values]

    def _with_targets(self, paths: Iterable[str]) -> tuple[str, ...]:
        found = set(paths)
        root = self.config.root.resolve()
        for path in list(found):
            link = self.config.root / path
            if not link.is_symlink():
                continue
            try:
                target = link.resolve().relative_to(root).as_posix()
            except ValueError:
                continue
            if target in self.files:
                found.add(target)
        return tuple(sorted(found))

    def _patterns(self, test: str) -> tuple[str, ...]:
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
            it declares none, and its own paths: the test, its mirrored sources
            and its Python import closure, each symbolic link with its
            in-repository target.
        """
        if test not in self._needs:
            own = {test, *self.sources[test]}
            if test.endswith(".py"):
                own |= self.graph.closure(test)
            self._needs[test] = Needs(self._patterns(test), self._with_targets(own))
        return self._needs[test]


class Fingerprinter:
    """
    Args:
        inputs: the input paths of the working tree.
        blobs: path to git blob id of the tree the fingerprints describe.
        salt_env: names of environment variables whose values enter every fingerprint.
    """

    def __init__(self, inputs: Inputs, blobs: dict[str, str], salt_env: tuple[str, ...]) -> None:
        self.inputs = inputs
        self.blobs = blobs
        self._groups: dict[tuple[str, ...], str] = {}
        salt = hashlib.sha256(f"passledger {__version__}\n".encode())
        for name in salt_env:
            salt.update(f"env {name}\0{os.environ.get(name)!r}\n".encode())
        self._salt = salt.hexdigest()

    def _update(self, sha: hashlib._Hash, paths: tuple[str, ...]) -> None:
        for path in paths:
            sha.update(f"{path}\0{self.blobs.get(path)}\n".encode())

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
            per tree, however many tests share it.
        """
        needs = self.inputs.of(test)
        sha = hashlib.sha256(f"{self._salt}\0{test}\n".encode())
        sha.update(f"global {self._group(self.inputs.config.global_inputs)}\n".encode())
        sha.update(f"covers {self._group(needs.patterns)}\n".encode())
        self._update(sha, needs.own)
        return sha.hexdigest()
