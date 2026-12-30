from __future__ import annotations

from collections.abc import Callable
from pathlib import PurePosixPath

from passledger.imports.tree import Tree

ROOT = PurePosixPath(".")


class SearchPath:
    """
    Args:
        tree: the files and symbolic links of the repository.
        python_roots: directories absolute imports resolve from.
        holds: whether a directory holds a module of a name.
    """

    def __init__(self, tree: Tree, python_roots: tuple[str, ...], holds: Callable[[PurePosixPath, str], bool]) -> None:
        self.tree = tree
        self.python_roots = python_roots
        self.stored_conftests = {path for path in tree.blobs if path.endswith("conftest.py") and PurePosixPath(path).name == "conftest.py"}
        self._holds = holds
        self._shared: tuple[PurePosixPath, ...] | None = None
        self._own_memo: dict[str, tuple[PurePosixPath, ...]] = {}
        self._entries_memo: dict[str, tuple[PurePosixPath, ...]] = {}
        self._above_memo: dict[tuple[PurePosixPath, ...], set[PurePosixPath]] = {}

    @property
    def shared(self) -> tuple[PurePosixPath, ...]:
        """
        Returns:
            The entries every file has: the Python roots and the base
            directories of every conftest the tree stores.
        """
        if self._shared is None:
            session = (base for conftest in sorted(self.stored_conftests) for base in self.basedirs(conftest))
            self._shared = tuple(dict.fromkeys([*map(PurePosixPath, self.python_roots), *session]))
        return self._shared

    def own(self, path: str) -> tuple[PurePosixPath, ...]:
        """
        Args:
            path: a repository-relative Python file.

        Returns:
            The `entries` of the file that are not `shared`.
        """
        if path not in self._own_memo:
            packages = (f"{package}/__init__.py" for package in self.packages(path))
            above = (base for other in (path, *packages, *self.conftests(path)) for base in self.basedirs(other))
            self._own_memo[path] = tuple(sorted(set(above).difference(self.shared)))
        return self._own_memo[path]

    def packages(self, path: str) -> list[PurePosixPath]:
        """
        Args:
            path: a repository-relative file.

        Returns:
            Each folder above it with an `__init__.py`, but the repository
            root, the nearest first.
        """
        return [parent for parent in PurePosixPath(path).parents if parent != ROOT and self._holds(parent, "__init__")]

    def basedirs(self, path: str) -> list[PurePosixPath]:
        """
        Args:
            path: a repository-relative Python file.

        Returns:
            The directory pytest's default import mode puts on `sys.path`
            for it, the nearest one above it that is no package or whose name
            is no Python identifier, after each directory on the way whose
            `__init__.py` is no file of the tree.
        """
        base = PurePosixPath(path).parent
        uncertain = []
        while base != ROOT and base.name.isidentifier() and self._holds(base, "__init__"):
            if not self.tree.is_file(f"{base}/__init__.py"):
                uncertain.append(base)
            base = base.parent
        return [*uncertain, base]

    def conftests(self, path: str) -> set[str]:
        """
        Args:
            path: a repository-relative file.

        Returns:
            Every `conftest.py` in a directory above it, as pytest runs them
            before a test there, including one a link takes outside the tree
            and one on disk that is no tree file, such as a git-ignored one.
        """
        return {(parent / "conftest.py").as_posix() for parent in PurePosixPath(path).parents if self._holds(parent, "conftest")}

    def entries(self, path: str) -> tuple[PurePosixPath, ...]:
        """
        Args:
            path: a repository-relative Python file.

        Returns:
            The directories absolute imports of it resolve from: the Python
            roots and the base directories of the file, of every package and
            conftest above it, since pytest imports each of them before it
            runs a test there, and of every conftest the tree stores.
        """
        if path not in self._entries_memo:
            self._entries_memo[path] = (*self.shared, *self.own(path))
        return self._entries_memo[path]

    def links(self, path: str) -> set[str]:
        """
        Args:
            path: a repository-relative Python file.

        Returns:
            The links its `entries` pass, wherever they lead, since moving
            one changes where every import of the run resolves from.
        """
        return {link for entry in self.entries(path) for link in self.tree.resolve(entry.as_posix())[1]}

    def holding(self, entries: tuple[PurePosixPath, ...], name: str) -> list[PurePosixPath]:
        """
        Args:
            entries: directories absolute imports resolve from.
            name: a folder name.

        Returns:
            The directory that holds each folder of that name on the way to
            one of them, sorted.
        """
        return sorted(folder.parent for folder in self.way(entries) if folder.name == name)

    def way(self, entries: tuple[PurePosixPath, ...]) -> set[PurePosixPath]:
        """
        Args:
            entries: directories absolute imports resolve from.

        Returns:
            Each of them and every folder above one, but the repository root.
        """
        if entries not in self._above_memo:
            self._above_memo[entries] = {folder for entry in entries for folder in (entry, *entry.parents) if folder != ROOT}
        return self._above_memo[entries]
