from __future__ import annotations

import ast
import os
from pathlib import Path, PurePosixPath

from passledger.gitfs import Tree

BINARY_SUFFIXES = {".so", ".pyd", ".pyc"}
HOOK_SOURCES = (".pyx", ".pyw", ".ipynb", ".hy", ".c", ".cpp")
IMPORT_PATH_NAMES = (
    "sys.path",
    "meta_path",
    "path_hooks",
    "path_importer_cache",
    "addsitedir",
    "syspath_prepend",
    "syspathinsert",
)
PACKAGE_PATH = "__path__"
PACKAGE_PATH_READERS = {"iter_modules"}
BINDING_NODES = (ast.Name, ast.arg, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Global, ast.Nonlocal)
PATH_MODULES = {"sys", "site"}
PATH_ATTRIBUTES = {"path", "__dict__"}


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
        self._direct: dict[tuple[str, tuple[PurePosixPath, ...]], set[str]] = {}
        self.stored_conftests = {path for path in tree.blobs if PurePosixPath(path).name == "conftest.py"}
        self.stored_compiled = {path for path in tree.blobs if PurePosixPath(path).suffix in BINARY_SUFFIXES}
        self._session_bases: list[PurePosixPath] | None = None
        self._parsed: dict[str, tuple[ast.Module | None, bytes]] = {}
        self._binaries: dict[tuple[str, str], list[str]] = {}
        self._sources: set[str] = set()
        self._disk: dict[str, tuple[dict[str, list[str]], set[str]]] = {}
        for path in tree.blobs:
            if PurePosixPath(path).suffix in BINARY_SUFFIXES:
                directory, _, name = path.rpartition("/")
                self._binaries.setdefault((_fold(directory), name.split(".")[0]), []).append(path)

    def _session(self) -> list[PurePosixPath]:
        if self._session_bases is None:
            self._session_bases = [
                base for conftest in sorted(self.stored_conftests) for base in self._basedirs(conftest)
            ]
        return self._session_bases

    def _module_files(self, base: PurePosixPath, parts: list[str]) -> set[str]:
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
        return found

    def _built(self, stem: PurePosixPath) -> set[str]:
        return self._on_disk(stem.parent, stem.name) | self._on_disk(stem, "__init__")

    def _on_disk(self, directory: PurePosixPath, name: str) -> set[str]:
        real = self._disk_directory(directory)
        if real is None:
            return set()
        modules, _ = self._listing(real)
        built = {
            (directory / entry).as_posix()
            for entry in modules.get(name, [])
            if PurePosixPath(real, entry).as_posix() not in self.tree.blobs
        }
        self._sources |= built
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
                name = entry.name.split(".")[0]
                if entry.is_dir() and entry.name.isidentifier():
                    packages.add(entry.name)
                elif entry.is_file() and _loadable(entry.name, name):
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
        return self._binary(stem.parent, stem.name) | self._binary(stem, "__init__")

    def _binary(self, directory: PurePosixPath, name: str) -> set[str]:
        found: set[str] = set()
        for place in (directory, directory / "__pycache__"):
            real, passed = self.tree.resolve(place.as_posix())
            binaries = self._binaries.get((_fold(real), name), []) if real is not None else []
            if binaries:
                found.update(binaries, passed)
        return found

    def _loads(self, path: str) -> bool:
        real, passed = self.tree.resolve(path)
        return real in self.tree.blobs or bool(passed)

    def _submodules(self, package: PurePosixPath) -> set[str]:
        if not self._loads(f"{package}/__init__.py") and not self._binary(package, "__init__"):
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

    def _sys_path(self, path: str) -> list[PurePosixPath]:
        return list(
            dict.fromkeys(
                [
                    *(PurePosixPath(root) for root in self.python_roots),
                    *self._basedirs(path),
                    *(base for conftest in self.conftests(path) for base in self._basedirs(conftest)),
                    *self._session(),
                ]
            )
        )

    def _bases(self, path: str, extra: tuple[PurePosixPath, ...], level: int) -> list[PurePosixPath]:
        if not level:
            return list(dict.fromkeys([*self._sys_path(path), *extra]))
        base = PurePosixPath(path).parent
        for _ in range(level - 1):
            base = base.parent
        return [base]

    def _resolve(self, bases: list[PurePosixPath], module: str | None, names: list[str]) -> set[str]:
        parts = module.split(".") if module else []
        found = set()
        for base in bases:
            found |= self._module_files(base, parts)
            for name in names:
                if name == "*":
                    found |= self._submodules(base.joinpath(*parts))
                else:
                    found |= self._module_files(base, [*parts, name])
        return found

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
            generated source, counts and is unparsed, whatever else of its
            name the tree holds;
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
            `path_hooks`, `path_importer_cache`, `addsitedir` or pytest's
            `syspath_prepend` or `syspathinsert` in an attribute, an import,
            a keyword or a string constant but not as the name of a
            variable, argument, function or class, using a package's
            `__path__` other than by iterating it or passing it to
            `pkgutil.iter_modules`, naming `__path__` as a function, class,
            argument or global included, reaching `path` or
            `__dict__` of `sys` or `site`, passing either to any call,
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
        tree, source = self._parse(path)
        if tree is None:
            return set()
        deps = set().union(*(self._node(path, extra, node) for node in ast.walk(tree)))
        plugins = _plugins(tree, source)
        if plugins is None or _changes_import_path(tree):
            self.unparsed.add(path)
        deps |= set().union(*(self._resolve(self._bases(path, extra, 0), name, []) for name in plugins or []))
        deps.discard(path)
        return deps

    def _parse(self, path: str) -> tuple[ast.Module | None, bytes]:
        if path not in self._parsed:
            self._parsed[path] = self._read(path)
        return self._parsed[path]

    def _read(self, path: str) -> tuple[ast.Module | None, bytes]:
        try:
            source = (self.root / path).read_bytes()
        except OSError:
            if self.tree.is_file(path):
                self.unparsed.add(path)
            return None, b""
        try:
            return ast.parse(source), source
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            self.unparsed.add(path)
            return None, source

    def _node(self, path: str, extra: tuple[PurePosixPath, ...], node: ast.AST) -> set[str]:
        if isinstance(node, ast.Import):
            return set().union(*(self._resolve(self._bases(path, extra, 0), alias.name, []) for alias in node.names))
        if isinstance(node, ast.ImportFrom):
            return self._resolve(self._bases(path, extra, node.level), node.module, [alias.name for alias in node.names])
        return set()

    def _packages(self, path: str) -> set[str]:
        parents = PurePosixPath(path).parents
        inits = {init for parent in parents if self._loads(init := (parent / "__init__.py").as_posix())}
        return inits.union(*(self._binary(parent, "__init__") | self._on_disk(parent, "__init__") for parent in parents))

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
        extra = tuple(self._sys_path(test))
        stem = PurePosixPath(path).with_suffix("")
        seen = self._binary(stem.parent, stem.name) | self._on_disk(stem.parent, stem.name)
        stack = [path, *seen]
        while stack:
            current = stack.pop()
            for dep in self.direct(current, extra) | self._packages(current):
                if dep not in seen:
                    seen.add(dep)
                    stack.append(dep)
        seen.discard(path)
        return seen


def _changes_import_path(tree: ast.Module) -> bool:
    if any(name in text for node in ast.walk(tree) for text in _named(node) for name in IMPORT_PATH_NAMES):
        return True
    if _uses_package_path(tree):
        return True
    return any(_reaches_path_module(node) for node in ast.walk(tree))


def _named(node: ast.AST) -> list[str]:
    return [] if isinstance(node, BINDING_NODES) else _strings(node)


def _uses_package_path(tree: ast.Module) -> bool:
    reads = _package_path_reads(tree)
    for node in ast.walk(tree):
        if _is_package_path(node):
            if id(node) not in reads:
                return True
        elif any(PACKAGE_PATH in text for text in _strings(node)):
            return True
    return False


def _is_package_path(node: ast.AST) -> bool:
    return (isinstance(node, ast.Name) and node.id == PACKAGE_PATH) or (isinstance(node, ast.Attribute) and node.attr == PACKAGE_PATH)


def _package_path_reads(tree: ast.Module) -> set[int]:
    reads: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
            reads.add(id(node.iter))
        elif isinstance(node, ast.Call) and _reads_package_path(node.func):
            reads.update(id(arg) for arg in (*node.args, *(keyword.value for keyword in node.keywords)))
    return reads


def _reads_package_path(func: ast.expr) -> bool:
    return isinstance(func, ast.Attribute) and func.attr in PACKAGE_PATH_READERS and isinstance(func.value, ast.Name) and func.value.id == "pkgutil"


def _reaches_path_module(node: ast.AST) -> bool:
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return _imports_path_module(node)
    if isinstance(node, ast.Attribute):
        return node.attr in PATH_ATTRIBUTES and _is_path_module(node.value)
    return _passes_path_module(node)


def _imports_path_module(node: ast.Import | ast.ImportFrom) -> bool:
    if isinstance(node, ast.ImportFrom):
        return node.module in PATH_MODULES or any(alias.name in PATH_MODULES for alias in node.names)
    return any(alias.name in PATH_MODULES and alias.asname for alias in node.names)


def _passes_path_module(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    return any(_is_path_module(arg) for arg in (*node.args, *(keyword.value for keyword in node.keywords)))


def _is_path_module(node: ast.AST) -> bool:
    return (isinstance(node, ast.Name) and node.id in PATH_MODULES) or (isinstance(node, ast.Attribute) and node.attr in PATH_MODULES)


def _fold(directory: str) -> str:
    return "" if directory == "__pycache__" else directory.removesuffix("/__pycache__")


def _loadable(entry: str, name: str) -> bool:
    return entry in (f"{name}.py", f"{name}.pyc") or (entry.startswith(f"{name}.") and entry.endswith((".so", ".pyd")))


def _assigns_plugins(node: ast.AST) -> bool:
    targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
    return any(isinstance(target, ast.Name) and target.id == "pytest_plugins" for target in targets)


def _specs(value: ast.expr | None) -> list[str] | None:
    try:
        literal = ast.literal_eval(value)
    except (ValueError, TypeError, SyntaxError, RecursionError, MemoryError):
        return None
    specs = [literal] if isinstance(literal, str) else literal
    if isinstance(specs, (list, tuple)) and all(isinstance(spec, str) for spec in specs):
        return list(specs)
    return None


def _plugin_names(value: ast.expr | None) -> list[str] | None:
    specs = _specs(value)
    if specs is None:
        return None
    return [name.strip() for spec in specs for name in spec.split(",") if name.strip()]


def _strings(node: ast.AST) -> list[str]:
    values = (value for _, field in ast.iter_fields(node) for value in (field if isinstance(field, list) else [field]))
    return [value for value in values if isinstance(value, str)]


def _mentions(tree: ast.Module, name: str) -> int:
    return sum(name in text for node in ast.walk(tree) for text in _strings(node))


def _methods(tree: ast.Module, name: str) -> int:
    classes = (node for node in ast.walk(tree) if isinstance(node, ast.ClassDef))
    functions = (item for cls in classes for item in cls.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)))
    return sum(function.name == name for function in functions)


def _defines_getattr(tree: ast.Module) -> bool:
    return _mentions(tree, "__getattr__") > _methods(tree, "__getattr__")


def _plain_assigns(tree: ast.Module, source: bytes) -> list[ast.Assign | ast.AnnAssign] | None:
    assigns = [node for node in ast.walk(tree) if _assigns_plugins(node)]
    counts = {source.count(b"pytest_plugins"), _mentions(tree, "pytest_plugins")}
    return assigns if counts == {len(assigns)} and not _defines_getattr(tree) else None


def _plugins(tree: ast.Module, source: bytes) -> list[str] | None:
    assigns = _plain_assigns(tree, source)
    names = [_plugin_names(node.value) for node in assigns or []]
    if assigns is None or None in names:
        return None
    return [name for found in names for name in found]
