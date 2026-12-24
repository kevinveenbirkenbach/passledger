from __future__ import annotations

from pathlib import PurePosixPath

from passledger.imports.entries import fold, module_names
from passledger.imports.tree import Tree

BINARY_SUFFIXES = {".so", ".pyd", ".pyc"}


class Binaries:
    """
    Args:
        tree: the files and symbolic links to look in; each question is
            answered once, so one object serves one run.
    """

    def __init__(self, tree: Tree) -> None:
        self.tree = tree
        self.stored = {path for path in tree.blobs if PurePosixPath(path).suffix in BINARY_SUFFIXES}
        self._named: dict[tuple[str, str], list[str]] = {}
        self._found: dict[tuple[PurePosixPath, str], frozenset[str]] = {}
        for path in self.stored:
            directory, _, name = path.rpartition("/")
            for module in module_names(name):
                self._named.setdefault((fold(directory), module), []).append(path)

    def of(self, directory: PurePosixPath, name: str) -> frozenset[str]:
        """
        Args:
            directory: a repository-relative directory, possibly reached through links.
            name: a module name.

        Returns:
            Every compiled form git stores for the module, beside its source
            or in the `__pycache__` there, and the links passed to reach it.
        """
        if (key := (directory, name)) in self._found:
            return self._found[key]
        found: set[str] = set()
        for place in (directory, directory / "__pycache__"):
            real, passed = self.tree.resolve(place.as_posix())
            binaries = self._named.get((fold(real), name), []) if real is not None else []
            if binaries:
                found.update(binaries, passed)
        self._found[key] = frozenset(found)
        return self._found[key]
