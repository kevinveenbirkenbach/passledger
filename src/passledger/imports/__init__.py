from __future__ import annotations

import ast
import hashlib
import os
from pathlib import Path, PurePosixPath

from passledger.gitfs import Tree
from passledger.imports.facts import Facts

BINARY_SUFFIXES = {".so", ".pyd", ".pyc"}
HOOK_SOURCES = (".pyx", ".pyw", ".ipynb", ".hy", ".c", ".cpp")


class ImportGraph:
    """
    Args:
        root: the repository root on disk, to read Python files.
        tree: the files and symbolic links imports resolve against; the
            graph reads it and the disk once per question it answers and
            keeps every answer, so one graph serves one run.
        python_roots: directories absolute imports resolve from.
    """

    def __init__(self, root: Path, tree: Tree, python_roots: tuple[str, ...]) -> None:
        self.root = root
        self.tree = tree
        self.python_roots = python_roots
        self.unparsed: set[str] = set()
        self._direct: dict[tuple[str, tuple[PurePosixPath, ...]], set[str]] = {}
        self.stored_conftests = {path for path in tree.blobs if PurePosixPath(path).name == "conftest.py"}
        self.stored_compiled = {path for path in tree.blobs if PurePosixPath(path).suffix in BINARY_SUFFIXES}
        self._session_bases: list[PurePosixPath] | None = None
        self._parsed: dict[str, Facts | None] = {}
        self._binaries: dict[tuple[str, str], list[str]] = {}
        self._sources: set[str] = set()
        self._generated: set[str] = set()
        self.disk_sources: dict[str, str] = {}
        self._disk: dict[str, tuple[dict[str, list[str]], set[str]]] = {}
        self._module_memo: dict[tuple[PurePosixPath, tuple[str, ...]], frozenset[str]] = {}
        self._resolve_memo: dict[tuple[tuple[PurePosixPath, ...], str | None, tuple[str, ...]], frozenset[str]] = {}
        self._sys_path_memo: dict[str, tuple[PurePosixPath, ...]] = {}
        self._binary_memo: dict[tuple[PurePosixPath, str], frozenset[str]] = {}
        self._on_disk_memo: dict[tuple[PurePosixPath, str], frozenset[str]] = {}
        for path in tree.blobs:
            if PurePosixPath(path).suffix in BINARY_SUFFIXES:
                directory, _, name = path.rpartition("/")
                for module in _module_names(name):
                    self._binaries.setdefault((_fold(directory), module), []).append(path)

    def _session(self) -> list[PurePosixPath]:
        if self._session_bases is None:
            self._session_bases = [
                base for conftest in sorted(self.stored_conftests) for base in self._basedirs(conftest)
            ]
        return self._session_bases

    def _module_files(self, base: PurePosixPath, parts: list[str]) -> frozenset[str]:
        if (key := (base, tuple(parts))) in self._module_memo:
            return self._module_memo[key]
        found = set()
        for depth in range(1, len(parts) + 1):
            stem = base.joinpath(*parts[:depth])
            loaded = self._compiled(stem)
            for candidate in (f"{stem}.py", f"{stem}/__init__.py"):
                real, passed = self.tree.resolve(candidate)
                if real in self.tree.blobs:
                    loaded.add(candidate)
                else:
                    found.update(passed)
                    found |= self._submodule(real)
            found |= loaded or self._foreign(stem)
            found |= self._built(stem)
        self._module_memo[key] = frozenset(found)
        return self._module_memo[key]

    def _built(self, stem: PurePosixPath) -> frozenset[str]:
        return self._on_disk(stem.parent, stem.name) | self._on_disk(stem, "__init__")

    def _on_disk(self, directory: PurePosixPath, name: str) -> frozenset[str]:
        if (key := (directory, name)) in self._on_disk_memo:
            return self._on_disk_memo[key]
        real = self._disk_directory(directory)
        built: frozenset[str] = frozenset()
        if real is not None:
            modules, _ = self._listing(real)
            built = frozenset(
                (directory / entry).as_posix()
                for entry in modules.get(name, [])
                if PurePosixPath(real, entry).as_posix() not in self.tree.blobs
            )
            self._generated |= {path for path in built if path.endswith(".py")}
        self._on_disk_memo[key] = built
        return built

    def _disk_directory(self, directory: PurePosixPath) -> str | None:
        if not self.tree.disk:
            return None
        real, _ = self.tree.resolve(directory.as_posix())
        return real

    def _listing(self, real: str) -> tuple[dict[str, list[str]], set[str]]:
        if real not in self._disk:
            modules: dict[str, list[str]] = {}
            packages: set[str] = set()
            try:
                entries = list(os.scandir(self.root / real))
            except OSError:
                entries = []
            for entry in entries:
                try:
                    is_dir, is_file = entry.is_dir(), entry.is_file()
                except OSError:
                    continue
                if is_dir and entry.name.isidentifier():
                    packages.add(entry.name)
                elif is_file:
                    for name in _module_names(entry.name):
                        if _loadable(entry.name, name):
                            modules.setdefault(name, []).append(entry.name)
            self._disk[real] = (modules, packages)
        return self._disk[real]

    def _foreign(self, stem: PurePosixPath) -> set[str]:
        foreign = {path for path in (f"{stem}{suffix}" for suffix in HOOK_SOURCES) if self.tree.is_file(path)}
        self._sources |= foreign
        return foreign

    def _submodule(self, real: str | None) -> set[str]:
        parents = PurePosixPath(real).parents if real is not None else ()
        return {parent.as_posix() for parent in parents if parent.as_posix() in self.tree.blobs}

    def _compiled(self, stem: PurePosixPath) -> set[str]:
        return set().union(self._binary(stem.parent, stem.name), self._binary(stem, "__init__"))

    def _binary(self, directory: PurePosixPath, name: str) -> frozenset[str]:
        if (key := (directory, name)) in self._binary_memo:
            return self._binary_memo[key]
        found: set[str] = set()
        for place in (directory, directory / "__pycache__"):
            real, passed = self.tree.resolve(place.as_posix())
            binaries = self._binaries.get((_fold(real), name), []) if real is not None else []
            if binaries:
                found.update(binaries, passed)
        self._binary_memo[key] = frozenset(found)
        return self._binary_memo[key]

    def _loads(self, path: str) -> bool:
        real, passed = self.tree.resolve(path)
        return real in self.tree.blobs or bool(passed)

    def _submodules(self, package: PurePosixPath) -> set[str]:
        if not self._loads(f"{package}/__init__.py") and not self._binary(package, "__init__") and not self._on_disk(package, "__init__"):
            return set()
        names = {PurePosixPath(relative).parts[0] for relative in self.tree.beneath(package.as_posix())}
        real = self._disk_directory(package)
        if real is not None:
            modules, packages = self._listing(real)
            names |= modules.keys() | packages
        return set().union(*(self._module_files(package, [name.split(".")[0]]) for name in names))

    def _basedirs(self, path: str) -> list[PurePosixPath]:
        base = PurePosixPath(path).parent
        uncertain = []
        while base != PurePosixPath(".") and base.name.isidentifier() and self._loads(init := f"{base}/__init__.py"):
            if not self.tree.is_file(init):
                uncertain.append(base)
            base = base.parent
        if base == PurePosixPath(".") and self._loads("__init__.py"):
            self.unparsed.add(path)
        return [*uncertain, base]

    def conftests(self, path: str) -> set[str]:
        """
        Args:
            path: a repository-relative file.

        Returns:
            Every `conftest.py` in a directory above it, as pytest runs them
            before a test there, including one a link takes outside the tree.
        """
        candidates = ((parent / "conftest.py").as_posix() for parent in PurePosixPath(path).parents)
        return {conftest for conftest in candidates if self._loads(conftest)}

    def _sys_path(self, path: str) -> tuple[PurePosixPath, ...]:
        if path not in self._sys_path_memo:
            self._sys_path_memo[path] = tuple(
                dict.fromkeys(
                    [
                        *(PurePosixPath(root) for root in self.python_roots),
                        *self._basedirs(path),
                        *(base for conftest in self.conftests(path) for base in self._basedirs(conftest)),
                        *self._session(),
                    ]
                )
            )
        return self._sys_path_memo[path]

    def _bases(self, path: str, extra: tuple[PurePosixPath, ...], level: int) -> tuple[PurePosixPath, ...]:
        if not level:
            return tuple(dict.fromkeys([*self._sys_path(path), *extra]))
        base = PurePosixPath(path).parent
        for _ in range(level - 1):
            base = base.parent
        return (base,)

    def _resolve(self, bases: tuple[PurePosixPath, ...], module: str | None, names: tuple[str, ...]) -> frozenset[str]:
        if (key := (bases, module, names)) in self._resolve_memo:
            return self._resolve_memo[key]
        parts = module.split(".") if module else []
        found = set()
        for base in bases:
            found |= self._module_files(base, parts)
            for name in names:
                if name == "*":
                    found |= self._submodules(base.joinpath(*parts))
                else:
                    found |= self._module_files(base, [*parts, name])
        self._resolve_memo[key] = frozenset(found)
        return self._resolve_memo[key]

    def direct(self, path: str, extra: tuple[PurePosixPath, ...]) -> set[str]:
        """
        Args:
            path: a repository-relative `.py` file.
            extra: further `sys.path` entries absolute imports resolve from,
                those of the test that imports the file.

        Returns:
            The repository files its import statements name, as paths that
            may pass symbolic links, and the links a name passes to reach no
            repository file, every extension module and `.pyc` git stores for
            a module or package included, beside it, in its `__pycache__` or
            as the package's `__init__`, through linked directories too; such
            a binary passed as `path` is never parsed, so it names nothing
            and is added to `unparsed`, since its own imports are unknown;
            a module found neither as source, package nor binary counts
            with the file of its name beside it that an import hook loads
            or an extension module built in place comes from, a `.pyx`,
            `.pyw`, `.ipynb`, `.hy`, `.c` or `.cpp` file, and each of those
            is unparsed too; in the working tree, a `.py`, `.pyc`, or `.so`
            or `.pyd` of any interpreter tag, of a module, of a package's
            `__init__` on the way or of the file itself, and every such
            module of a star-imported package, that is on disk but no tree
            file, such as an ignored extension module built in place or a
            generated source, counts, whatever else of its name the tree
            holds: a binary is unparsed, while a `.py` is parsed from disk,
            the SHA-256 of the bytes it was parsed from going into
            `disk_sources`, and is unparsed when it cannot be read; an
            entry on disk that cannot be stat'ed, such as a looping link,
            counts as absent;
            an absolute import resolves from every
            Python root and, as pytest's default import mode and a script run
            put them on `sys.path`, from the nearest enclosing directory
            without an `__init__.py` or whose name is no Python identifier,
            of the file, of every `conftest.py` above it and of every one the
            tree stores, as pytest imports those into the session, and from every
            directory on the way whose `__init__.py` is a link reaching no
            repository file, since Python may or may not take it for a
            package; a star import of a package takes every direct
            submodule, since `__all__` may load any; `pytest_plugins` counts
            as absolute imports of the modules it names, a string split on
            commas as pytest does. A file Python cannot parse, or that uses
            `pytest_plugins` other than in plain assignments of a literal
            string or sequence of strings, the name in its source bytes, in
            an identifier as Python normalises it or in a string constant
            anywhere else in it too, or that names `__getattr__` other than
            as a method a class body defines, or that may change where
            Python imports from, naming `sys.path`, `meta_path`,
            `path_hooks`, `path_importer_cache`,
            `submodule_search_locations`, `addsitedir`, `addpackage`,
            `addsitepackages`, `addusersitepackages` or pytest's
            `syspath_prepend` or `syspathinsert` in an attribute, an import,
            a keyword or a string constant but not as the name of a
            variable, argument, function or class, using a package's
            `__path__` other than by iterating it or passing it to
            `pkgutil.iter_modules`, naming `__path__` as a function, class,
            argument or global included, reaching `path`, `__dict__`,
            `__getattribute__`, `main` or `venv` of `sys` or `site`, through
            a class pattern of a `match` statement on either too, passing
            either to any call,
            importing from either or importing either from another module
            or under another name, is added to `unparsed`, and so
            is a repository file it cannot read, such as the submodule an
            import reaches into, which counts by its gitlink, and, when the
            repository
            root holds an `__init__.py`, every file whose chain of packages
            reaches the root, since pytest then imports it from above the
            root.
        """
        if PurePosixPath(path).suffix in BINARY_SUFFIXES or path in self._sources:
            self.unparsed.add(path)
            return set()
        if (path, extra) not in self._direct:
            self._direct[path, extra] = self._scan(path, extra)
        return self._direct[path, extra]

    def _scan(self, path: str, extra: tuple[PurePosixPath, ...]) -> set[str]:
        self._basedirs(path)
        facts = self._parse(path)
        if facts is None:
            return set()
        if facts.opaque:
            self.unparsed.add(path)
        deps = set().union(*(self._resolve(self._bases(path, extra, level), module, names) for level, module, names in facts.imports))
        deps.discard(path)
        return deps

    def _parse(self, path: str) -> Facts | None:
        if path not in self._parsed:
            tree, source = self._read(path)
            self._parsed[path] = None if tree is None else Facts.of(tree, source)
        return self._parsed[path]

    def _read(self, path: str) -> tuple[ast.Module | None, bytes]:
        try:
            source = (self.root / path).read_bytes()
        except OSError:
            if self.tree.is_file(path) or path in self._generated:
                self.unparsed.add(path)
            return None, b""
        if path in self._generated:
            self.disk_sources[path] = hashlib.sha256(source).hexdigest()
        try:
            return ast.parse(source), source
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            self.unparsed.add(path)
            return None, source

    def _packages(self, path: str) -> set[str]:
        parents = PurePosixPath(path).parents
        inits = {init for parent in parents if self._loads(init := (parent / "__init__.py").as_posix())}
        return inits.union(*(self._binary(parent, "__init__") | self._on_disk(parent, "__init__") for parent in parents))

    def imported(self, test: str) -> set[str]:
        """
        Args:
            test: a repository-relative `.py` test file.

        Returns:
            The repository files the test's own import statements name,
            resolved as `direct` resolves them for the test's run.
        """
        return self.direct(test, self._sys_path(test))

    def closure(self, path: str, test: str) -> set[str]:
        """
        Args:
            path: a repository-relative `.py` file.
            test: the test the run loads it for, the file itself or a test
                below a `conftest.py`.

        Returns:
            Every repository file it imports, directly or through others, and
            the `__init__.py` and every compiled `__init__` of every package
            that holds the file or one of those imports, as Python runs them
            on import, and every compiled form git stores for the file
            itself, since Python may run one in its place; never the file
            itself.
            An absolute import in any of them resolves from the `sys.path`
            entries of the test as well, since the test run put them there.
        """
        extra = self._sys_path(test)
        stem = PurePosixPath(path).with_suffix("")
        seen = set().union(self._binary(stem.parent, stem.name), self._on_disk(stem.parent, stem.name))
        stack = [path, *seen]
        while stack:
            current = stack.pop()
            for dep in self.direct(current, extra) | self._packages(current):
                if dep not in seen:
                    seen.add(dep)
                    stack.append(dep)
        seen.discard(path)
        return seen


def _fold(directory: str) -> str:
    return "" if directory == "__pycache__" else directory.removesuffix("/__pycache__")


def _loadable(entry: str, name: str) -> bool:
    if entry in (f"{name}.py", f"{name}.pyc"):
        return True
    native = entry.startswith(f"{name}.") and entry.endswith((".so", ".pyd"))
    return native or (entry.startswith(f"{name}_d.") and entry.endswith(".pyd"))


def _module_names(entry: str) -> tuple[str, ...]:
    stem = entry.split(".")[0]
    if entry.endswith(".pyd") and stem.endswith("_d") and len(stem) > 2:
        return stem, stem.removesuffix("_d")
    return (stem,)
