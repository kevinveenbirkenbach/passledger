from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from pathlib import Path, PurePosixPath

from passledger.imports.search import SearchPath

Found = tuple[frozenset[str], frozenset[str]]
Places = tuple[PurePosixPath, ...]


class Namesakes:
    """
    Args:
        root: the repository root.
        search: the directories absolute imports resolve from.
        bases: the directories a module resolves from, by the entries of
            `sys.path` and the first part of its name.
        at: the files a name beneath a directory loads, and what stands there.
    """

    def __init__(self, root: Path, search: SearchPath, bases: Callable[[Places, str], Places], at: Callable[[PurePosixPath, tuple[str, ...]], Found]) -> None:
        self.outside = root.resolve().parts[1:]
        self.search = search
        self._bases = bases
        self._at = at
        self._found_memo: dict[tuple[str, Places], Found] = {}

    def of(self, paths: set[str], test: str) -> Found:
        """
        Args:
            paths: the test file and each `conftest.py` its run loads.
            test: the test the run loads them for.

        Returns:
            The files that every dotted name of one of `paths` loads, from
            each folder above it, those above the repository included, and
            what stands where it does, split at each dot, one in the name of
            a folder or a file included.
        """
        parts = {self.search.shared, self.search.own(test)}
        return _together([self._found(path, entries) for path in paths for entries in {*parts, self.search.own(path)}])

    def loaded(self, path: str, test: str) -> Found:
        """
        Args:
            path: the test file or a `conftest.py` its run loads.
            test: the test the run loads it for.

        Returns:
            The files that the name of `path` loads from its folder and, for
            the test, those that its own dotted name and that of each package
            above it load where a module or folder of the whole name stands,
            since pytest imports each by its name and takes a package that is
            loaded already, and what stands there. A name of one part counts
            for nothing but `__init__`, since every other module of it that
            can be loaded already counts on its own.
        """
        stem = PurePosixPath(path).with_suffix("")
        return _together([self._at(stem.parent, (stem.name,)), *(self._twins(test) if path == test else ())])

    def _twins(self, test: str) -> Iterator[Found]:
        entries = self.search.entries(test)
        for name in self._dotted(test):
            for place in self._bases(entries, name[0]):
                if len([*self._steps(place, name)]) == len(name):
                    yield self._at(place, name)

    def _dotted(self, test: str) -> set[tuple[str, ...]]:
        named = {package: f"{package}/__init__.py" for package in self.search.packages(test)}
        if (module := PurePosixPath(test).with_suffix("")).name != "__init__":
            named[module] = test
        starts = ((stem, base) for stem, path in named.items() for base in self.search.basedirs(path) if base != stem.parent)
        return {("__init__",) if base == stem else stem.relative_to(base).parts for stem, base in starts}

    def _found(self, path: str, entries: Places) -> Found:
        if (key := (path, entries)) not in self._found_memo:
            above = (*self.outside, *PurePosixPath(path).with_suffix("").parts)
            names = [".".join(above[start:]).split(".") for start in range(len(above))]
            self._found_memo[key] = _together([step for name in names for base in self._bases(entries, name[0]) for step in self._steps(base, name)])
        return self._found_memo[key]

    def _steps(self, base: PurePosixPath, name: Sequence[str]) -> Iterator[Found]:
        for part in name:
            if not any(step := self._at(base, (part,))):
                return
            yield step
            base /= part


def _together(found: list[Found]) -> Found:
    return frozenset().union(*(files for files, _ in found)), frozenset().union(*(standing for _, standing in found))
