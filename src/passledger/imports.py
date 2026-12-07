from __future__ import annotations

import ast
from pathlib import Path, PurePosixPath

from passledger.gitfs import Tree


class ImportGraph:
    """
    Args:
        root: the repository root on disk, to read Python files.
        tree: the files and symbolic links imports resolve against.
        python_roots: directories absolute imports resolve from.
    """

    def __init__(self, root: Path, tree: Tree, python_roots: tuple[str, ...]) -> None:
        self.root = root
        self.tree = tree
        self.python_roots = python_roots
        self.unparsed: set[str] = set()
        self._direct: dict[str, set[str]] = {}

    def _module_files(self, base: PurePosixPath, parts: list[str]) -> set[str]:
        found = set()
        for depth in range(1, len(parts) + 1):
            stem = base.joinpath(*parts[:depth])
            for candidate in (f"{stem}.py", f"{stem}/__init__.py"):
                real, passed = self.tree.resolve(candidate)
                if real in self.tree.blobs:
                    found.add(candidate)
                else:
                    found.update(passed)
        return found

    def _submodules(self, package: PurePosixPath) -> set[str]:
        if not self.tree.is_file(f"{package}/__init__.py"):
            return set()
        names = {PurePosixPath(relative).parts[0] for relative in self.tree.beneath(package.as_posix())}
        return set().union(*(self._module_files(package, [name.removesuffix(".py")]) for name in names))

    def _basedir(self, path: str) -> PurePosixPath:
        base = PurePosixPath(path).parent
        while base != PurePosixPath(".") and self.tree.is_file((base / "__init__.py").as_posix()):
            base = base.parent
        return base

    def conftests(self, path: str) -> set[str]:
        """
        Args:
            path: a repository-relative file.

        Returns:
            Every `conftest.py` in a directory above it, as pytest runs them
            before a test there.
        """
        candidates = ((parent / "conftest.py").as_posix() for parent in PurePosixPath(path).parents)
        return {conftest for conftest in candidates if self.tree.is_file(conftest)}

    def _sys_path(self, path: str) -> list[PurePosixPath]:
        return [
            *(PurePosixPath(root) for root in self.python_roots),
            self._basedir(path),
            *(self._basedir(conftest) for conftest in self.conftests(path)),
        ]

    def _resolve(self, path: str, module: str | None, level: int, names: list[str]) -> set[str]:
        parts = module.split(".") if module else []
        if level:
            base = PurePosixPath(path).parent
            for _ in range(level - 1):
                base = base.parent
            bases = [base]
        else:
            bases = self._sys_path(path)
        found = set()
        for base in bases:
            found |= self._module_files(base, parts)
            for name in names:
                if name == "*":
                    found |= self._submodules(base.joinpath(*parts))
                else:
                    found |= self._module_files(base, [*parts, name])
        return found

    def direct(self, path: str) -> set[str]:
        """
        Args:
            path: a repository-relative `.py` file.

        Returns:
            The repository files its import statements name, as paths that
            may pass symbolic links, and the links a name passes to reach no
            repository file; an absolute import resolves from every
            Python root and, as pytest's default import mode and a script run
            put them on `sys.path`, from the nearest enclosing directory
            without an `__init__.py` of the file and of every `conftest.py`
            above it; a star import of a package takes every direct
            submodule, since `__all__` may load any. A file Python cannot
            parse is added to `unparsed`.
        """
        if path in self._direct:
            return self._direct[path]
        deps: set[str] = set()
        try:
            tree = ast.parse((self.root / path).read_bytes())
        except OSError:
            tree = None
        except (SyntaxError, ValueError):
            tree = None
            self.unparsed.add(path)
        for node in ast.walk(tree) if tree else ():
            if isinstance(node, ast.Import):
                for alias in node.names:
                    deps |= self._resolve(path, alias.name, 0, [])
            elif isinstance(node, ast.ImportFrom):
                names = [alias.name for alias in node.names]
                deps |= self._resolve(path, node.module, node.level, names)
        deps.discard(path)
        self._direct[path] = deps
        return deps

    def _packages(self, path: str) -> set[str]:
        found = set()
        for parent in PurePosixPath(path).parents:
            init = (parent / "__init__.py").as_posix()
            if self.tree.is_file(init):
                found.add(init)
        return found

    def closure(self, path: str) -> set[str]:
        """
        Args:
            path: a repository-relative `.py` file.

        Returns:
            Every repository file it imports, directly or through others, and
            the `__init__.py` of every package that holds the file or one of
            those imports, as Python runs them on import; never the file itself.
        """
        seen: set[str] = set()
        stack = [path]
        while stack:
            current = stack.pop()
            for dep in self.direct(current) | self._packages(current):
                if dep not in seen:
                    seen.add(dep)
                    stack.append(dep)
        seen.discard(path)
        return seen
