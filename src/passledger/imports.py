from __future__ import annotations

import ast
from pathlib import Path, PurePosixPath


class ImportGraph:
    def __init__(self, root: Path, files: set[str], python_roots: tuple[str, ...]) -> None:
        self.root = root
        self.files = files
        self.python_roots = python_roots
        self._direct: dict[str, set[str]] = {}

    def _module_files(self, base: PurePosixPath, parts: list[str]) -> set[str]:
        found = set()
        for depth in range(1, len(parts) + 1):
            stem = base.joinpath(*parts[:depth])
            for candidate in (f"{stem}.py", f"{stem}/__init__.py"):
                if candidate in self.files:
                    found.add(candidate)
        return found

    def _resolve(self, path: str, module: str | None, level: int, names: list[str]) -> set[str]:
        parts = module.split(".") if module else []
        if level:
            base = PurePosixPath(path).parent
            for _ in range(level - 1):
                base = base.parent
            bases = [base]
        else:
            bases = [PurePosixPath(root) for root in self.python_roots]
        found = set()
        for base in bases:
            found |= self._module_files(base, parts)
            for name in names:
                found |= self._module_files(base, [*parts, name])
        return found

    def direct(self, path: str) -> set[str]:
        if path in self._direct:
            return self._direct[path]
        deps: set[str] = set()
        try:
            tree = ast.parse((self.root / path).read_bytes())
        except (OSError, SyntaxError, ValueError):
            tree = None
        for node in ast.walk(tree) if tree else ():
            if isinstance(node, ast.Import):
                for alias in node.names:
                    deps |= self._resolve(path, alias.name, 0, [])
            elif isinstance(node, ast.ImportFrom):
                names = [alias.name for alias in node.names if alias.name != "*"]
                deps |= self._resolve(path, node.module, node.level, names)
        deps.discard(path)
        self._direct[path] = deps
        return deps

    def closure(self, path: str) -> set[str]:
        """
        Args:
            path: a repository-relative `.py` file.

        Returns:
            Every repository file it imports, directly or through others, the
            package `__init__.py` files on the way included; never the file itself.
        """
        seen: set[str] = set()
        stack = [path]
        while stack:
            for dep in self.direct(stack.pop()):
                if dep not in seen:
                    seen.add(dep)
                    stack.append(dep)
        seen.discard(path)
        return seen
