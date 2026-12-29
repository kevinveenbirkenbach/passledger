from __future__ import annotations

import hashlib
import sys
from pathlib import Path, PurePosixPath

from passledger.gitfs import ABSENT, GITLINK
from passledger.imports.binaries import BINARY_SUFFIXES, Binaries
from passledger.imports.entries import (
    LOADED,
    NAMESPACE,
    in_library,
    library_modules,
    listing,
)
from passledger.imports.facts import Facts, facts_of
from passledger.imports.namesakes import Namesakes, Places
from passledger.imports.search import ROOT, SearchPath
from passledger.imports.tree import Tree

YIELDING_SOURCES = (".pyx", ".ipynb", ".c", ".cpp")
HOOK_SOURCES = (".pyw", ".hy", *YIELDING_SOURCES)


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
        self.unparsed: set[str] = set()
        self._direct: dict[tuple[str, tuple[PurePosixPath, ...]], set[str]] = {}
        self.search = SearchPath(tree, python_roots, self._holds)
        self.conftests, self.stored_conftests = self.search.conftests, self.search.stored_conftests
        self._named = Namesakes(root, self.search, self._absolute, self._at)
        self.binaries = Binaries(tree)
        self._parsed: dict[str, Facts | None] = {}
        self._sources: set[str] = set()
        self._generated: set[str] = set()
        self.disk_sources: dict[str, str] = {}
        self._disk: dict[str, tuple[dict[str, list[str]], set[str]]] = {}
        self._module_memo: dict[tuple[PurePosixPath, tuple[str, ...]], frozenset[str]] = {}
        self._stem_memo: dict[PurePosixPath, frozenset[str]] = {}
        self._package_memo: dict[str, frozenset[str]] = {}
        self._at_memo: dict[tuple[PurePosixPath, tuple[str, ...]], tuple[frozenset[str], frozenset[str]]] = {}
        self._portions_memo: dict[tuple[PurePosixPath, tuple[PurePosixPath, ...]], tuple[PurePosixPath, ...]] = {}
        self._resolve_memo: dict[tuple[tuple[Places, Places], str | None, tuple[str, ...], bool], frozenset[str]] = {}
        self._on_disk_memo: dict[tuple[PurePosixPath, str], frozenset[str]] = {}
        self._hiding_memo: dict[PurePosixPath, frozenset[str]] = {}
        self._replacing_memo: dict[PurePosixPath, frozenset[str]] = {}
        self._standing_in_memo: dict[tuple[PurePosixPath, ...], frozenset[str]] = {}

    def _module_files(self, base: PurePosixPath, parts: list[str]) -> frozenset[str]:
        if (key := (base, tuple(parts))) not in self._module_memo:
            stems = (base.joinpath(*parts[:depth]) for depth in range(1, len(parts) + 1))
            self._module_memo[key] = frozenset().union(*(self._stem_files(stem) for stem in stems))
        return self._module_memo[key]

    def _stem_files(self, stem: PurePosixPath) -> frozenset[str]:
        if stem not in self._stem_memo:
            directory, passed = self.tree.resolve(str(stem).rpartition("/")[0])
            if directory is not None and self.tree.bare(directory):
                self._stem_memo[stem] = frozenset(self._compiled(stem).union(passed, self._submodule(f"{directory}/")))
            else:
                self._stem_memo[stem] = self._search(stem)
        return self._stem_memo[stem]

    def _search(self, stem: PurePosixPath) -> frozenset[str]:
        found: set[str] = set()
        loaded = self._compiled(stem)
        for candidate in (f"{stem}.py", f"{stem}/__init__.py"):
            real, passed = self.tree.resolve(candidate)
            if real in self.tree.blobs:
                loaded.add(candidate)
            else:
                found.update(passed)
                found |= self._submodule(real)
        found |= loaded or self._foreign(stem)
        return frozenset(found | self._built(stem))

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
            self._disk[real] = listing(self.root / real)
        return self._disk[real]

    def _foreign(self, stem: PurePosixPath) -> set[str]:
        foreign = {path for path in (f"{stem}{suffix}" for suffix in HOOK_SOURCES) if self.tree.is_file(path)}
        self._sources |= foreign
        return foreign

    def _submodule(self, real: str | None) -> set[str]:
        parts = (real or "").split("/")
        return {parent for depth in range(1, len(parts)) if (parent := "/".join(parts[:depth])) in self.tree.blobs}

    def _compiled(self, stem: PurePosixPath) -> set[str]:
        return set().union(self.binaries.of(stem.parent, stem.name), self.binaries.of(stem, "__init__"))

    def _loads(self, path: str) -> bool:
        real, passed = self.tree.resolve(path)
        return real in self.tree.blobs or bool(passed)

    def _holds(self, directory: PurePosixPath, module: str) -> bool:
        source = (directory / f"{module}.py").as_posix()
        return self._loads(source) or source in self._on_disk(directory, module)

    def _folder(self, stem: PurePosixPath) -> bool:
        real = self._disk_directory(stem.parent)
        return bool(self.tree.beneath(stem.as_posix())) if real is None else stem.name in self._listing(real)[1]

    def _state(self, stem: PurePosixPath) -> frozenset[str]:
        files = self._module_files(stem.parent, [stem.name])
        if any(self.tree.is_file(path) or path not in self.tree.blobs for path in files):
            return frozenset({LOADED})
        leaving = {LOADED} if f"{stem}.py" in self.tree.blobs else set()
        return frozenset(leaving | ({f"{stem}/__path__"} if self._folder(stem) else set()))

    def _at(self, base: PurePosixPath, parts: tuple[str, ...]) -> tuple[frozenset[str], frozenset[str]]:
        if (key := (base, parts)) not in self._at_memo:
            self._at_memo[key] = (self._module_files(base, list(parts)), self._state(base.joinpath(*parts)) if parts else frozenset())
        return self._at_memo[key]

    def _look(self, bases: tuple[PurePosixPath, ...], parts: tuple[str, ...]) -> tuple[set[str], set[str]]:
        """
        Args:
            bases: the directories a module resolves from.
            parts: its dotted name, split.

        Returns:
            The files the name loads from them, and what stands there:
            `LOADED` where a directory holds the module or a link of its
            name that reaches no file of the tree, and the `__path__` of
            each folder of its name without an `__init__.py` or such module.
        """
        looked = [self._at(base, parts) for base in bases]
        return set().union(*(files for files, _ in looked)), set().union(*(standing for _, standing in looked))

    def _namespaces(self, modules: list[set[str]]) -> set[str]:
        return self._marked(set().union(*modules) - {LOADED}, NAMESPACE)

    def _unfiled(self, bases: tuple[PurePosixPath, ...], parts: tuple[str, ...], relative: bool, states: list[set[str]]) -> set[str]:
        if not relative and parts and in_library(parts[0]) and LOADED not in self._look(bases, parts[:1])[1] and not self.search.holding(bases, parts[0]):
            return set()
        return self._namespaces([*(self._look(bases, parts[:depth])[1] for depth in range(1, len(parts))), *states])

    def _marked(self, paths: set[str], state: str) -> set[str]:
        self.disk_sources |= {path: state for path in paths if path not in self.tree.blobs}
        return paths

    def _regular(self, package: PurePosixPath) -> bool:
        source = (package / "__init__.py").as_posix()
        return self.tree.is_file(source) or source in self._on_disk(package, "__init__")

    def _portions(self, base: PurePosixPath, entries: tuple[PurePosixPath, ...]) -> tuple[PurePosixPath, ...]:
        if (key := (base, entries)) not in self._portions_memo:
            names = [name for entry in entries if entry in base.parents and ".." not in (name := base.relative_to(entry)).parts]
            places = dict.fromkeys(entry / name for name in names for entry in entries)
            self._portions_memo[key] = tuple(dict.fromkeys([base, *filter(self._stands, places)]))
        return self._portions_memo[key]

    def _stands(self, directory: PurePosixPath) -> bool:
        real, passed = self.tree.resolve((directory / "__init__.py").as_posix())
        return bool(passed or self._submodule(real)) or self._folder(directory)

    def _missing(self, bases: tuple[PurePosixPath, ...], parts: tuple[str, ...], relative: bool, names: tuple[str, ...]) -> set[str]:
        if not self.tree.disk or not parts:
            return set()
        return self._marked({f"{base.joinpath(*parts)}.py" for base in bases if self._lacks(base, parts, names) and self._owns(base, parts, relative)}, ABSENT)

    def _lacks(self, base: PurePosixPath, parts: tuple[str, ...], names: tuple[str, ...]) -> bool:
        inside = [self._at(base, (*parts, name))[1] for name in names if name != "*"]
        return LOADED not in self._at(base, parts)[1] and not (inside and all(inside))

    def _owns(self, base: PurePosixPath, parts: tuple[str, ...], relative: bool) -> bool:
        above = [stem for depth in range(1, len(parts)) if not self.tree.gone((stem := base.joinpath(*parts[:depth])).parent.as_posix())]
        packages = set(filter(self._regular, above))
        if any(self.tree.is_file(f"{stem}.py") for stem in above if stem not in packages):
            return False
        return relative or bool(packages) or any(path.endswith(".py") for stem in above for path in self.tree.beneath(stem.as_posix()))

    def _submodules(self, package: PurePosixPath) -> set[str]:
        if not self._loads(f"{package}/__init__.py") and not self.binaries.of(package, "__init__") and not self._on_disk(package, "__init__"):
            return set()
        looked = [self._look((package,), (name,)) for name in self._names(package) - {"__pycache__"}]
        return self._namespaces([states for _, states in looked]).union(*(files for files, _ in looked))

    def _names(self, directory: PurePosixPath) -> set[str]:
        names = {PurePosixPath(relative).parts[0] for relative in self.tree.beneath(directory.as_posix())}
        real = self._disk_directory(directory)
        if real is not None:
            modules, packages = self._listing(real)
            names |= modules.keys() | packages
        return {name.split(".")[0] for name in names}

    def _standing_in(self, bases: tuple[PurePosixPath, ...]) -> frozenset[str]:
        if bases not in self._standing_in_memo:
            hiding = set().union(*map(self._hiding, bases), *map(self._replacing, self.search.way(bases)))
            self._standing_in_memo[bases] = frozenset(self._reached(hiding, bases, frozenset()))
        return self._standing_in_memo[bases]

    def _hiding(self, base: PurePosixPath) -> frozenset[str]:
        if base not in self._hiding_memo:
            real, passed = self.tree.resolve(base.as_posix())
            found = set(passed) if real is None else set()
            for name in self._names(base) & sys.stdlib_module_names:
                found |= self._module_files(base, [name])
                if self._holds(base / name, "__init__"):
                    found |= self._beneath(base / name)
            self._hiding_memo[base] = frozenset(filter(self._loadable, found))
        return self._hiding_memo[base]

    def _replacing(self, folder: PurePosixPath) -> frozenset[str]:
        if folder not in self._replacing_memo:
            files = (self._module_files(folder, list(parts)) for parts in library_modules(folder.name))
            self._replacing_memo[folder] = frozenset(filter(self._loadable, set().union(*files)))
        return self._replacing_memo[folder]

    def _loadable(self, path: str) -> bool:
        return PurePosixPath(path).suffix not in YIELDING_SOURCES and not self.tree.blobs.get(path, "").startswith(GITLINK)

    def _beneath(self, package: PurePosixPath) -> set[str]:
        found: set[str] = set()
        seen: set[str | None] = {None}
        stack = [package]
        while stack:
            directory = stack.pop()
            real, _ = self.tree.resolve(directory.as_posix())
            if real not in seen:
                seen.add(real)
                names = self._names(directory)
                found = found.union(*(self._module_files(directory, [name]) for name in names))
                stack += [directory / name for name in names]
        return found

    def _bases(self, path: str, extra: Places, level: int, module: str | None) -> tuple[Places, Places]:
        entries = tuple(dict.fromkeys([*self.search.entries(path), *extra]))
        if not level:
            first = (module or "").split(".")[0]
            return self._absolute(entries, first), self._entered(entries, first)
        base = PurePosixPath(path).parent
        for _ in range(level - 1):
            base = base.parent
        bases = (base,) if self._regular(base) else self._portions(base, entries)
        return bases, bases

    def _entered(self, entries: Places, first: str) -> Places:
        return tuple(dict.fromkeys([*entries, *([ROOT] if ROOT in self.search.holding(entries, first) else [])]))

    def _absolute(self, entries: Places, first: str) -> Places:
        return tuple(dict.fromkeys([*entries, *([ROOT] if first and self._folder(PurePosixPath(first)) else []), *self.search.holding(entries, first)]))

    def _resolve(self, places: tuple[Places, Places], module: str | None, names: tuple[str, ...], relative: bool) -> frozenset[str]:
        if (key := (places, module, names, relative)) in self._resolve_memo:
            return self._resolve_memo[key]
        bases, entered = places
        parts = tuple(module.split(".")) if module else ()
        found, package = self._look(bases, parts)
        states = [package]
        for name in names:
            if name == "*":
                found = found.union(*(self._submodules(base.joinpath(*parts)) for base in bases))
            else:
                files, standing = self._look(bases, (*parts, name))
                found |= files
                states.append(standing)
        self._resolve_memo[key] = frozenset(found | self._unfiled(bases, parts, relative, states) | self._missing(entered, parts, relative, names))
        return self._resolve_memo[key]

    def direct(self, path: str, extra: tuple[PurePosixPath, ...]) -> set[str]:
        """
        Args:
            path: a repository-relative `.py` file.
            extra: further `sys.path` entries absolute imports resolve from,
                those of the test that imports the file.

        Returns:
            The repository files its import statements name, as paths that may
            pass links, and the links a name passes to reach no repository file,
            every extension module and `.pyc` git stores for a module or package
            included, beside it, in its `__pycache__` or as the package's
            `__init__`, through linked directories too; such a binary passed as
            `path` is never parsed, so it names nothing and is added to
            `unparsed`, as its imports are unknown; a module found neither as
            source, package nor binary counts with the file of its name beside it
            that an import hook loads or an extension module built in place comes
            from, a `.pyx`, `.pyw`, `.ipynb`, `.hy`, `.c` or `.cpp` file, and
            each of those is unparsed too; in the working tree, a `.py`, `.pyc`,
            or `.so` or `.pyd` of any interpreter tag, of a module, of a
            package's `__init__` on the way or of the file itself, and every such
            module of a star-imported package, that is on disk but no tree file
            counts, whatever else of its name the tree holds: a binary is
            unparsed, while a `.py` is parsed from disk, the SHA-256 of the bytes
            it was parsed from going into `disk_sources`, and is unparsed when it
            cannot be read; a directory of a name without an `__init__.py`, which
            Python imports as a namespace package unless its path holds a module
            of the name, counts by being there, as its `__path__` in
            `disk_sources`, but not beside such a module and not for an absolute
            name the standard library takes, unless a folder of that name is on
            the way to the test or a conftest, and in the working tree a module
            an import statement names in a repository package counts as `absent`
            while neither the tree nor the disk holds it in that package,
            whatever another of its name holds, so the base, whose run may have
            generated it, never proves the test, but not in a folder that only
            shares its name on the way to the test, nor in one without an
            `__init__.py` where a Python root holds the package with one; an
            entry on disk that cannot be stat'ed counts as absent; a relative
            import resolves from the package of the file and, where that holds no
            `__init__.py`, from every directory of its name beneath another
            entry, since a namespace package spans them; an absolute import
            resolves from the folder that holds the one its first part names,
            when that is in the repository root or on the way to a test or a
            conftest, since pytest's `importlib` import mode names test modules
            from its root directory, and from the `SearchPath.entries` of the
            file, as pytest and a script run put them on `sys.path`; a star
            import of a package takes every direct submodule, since `__all__` may
            load any; `pytest_plugins` counts as absolute imports of the modules
            it names, a string split on commas as pytest does. A file Python
            cannot parse, or that uses `pytest_plugins` other than in plain
            assignments of a literal string or sequence of strings, the name in
            its source bytes, a normalised identifier or a string constant
            anywhere else in it too, or that names `__getattr__` other than as a
            method a class body defines, or that may change where Python imports
            from, naming `sys.path`, `meta_path`, `path_hooks`,
            `path_importer_cache`, `submodule_search_locations`, `addsitedir`,
            `addpackage`, `addsitepackages`, `addusersitepackages` or pytest's
            `syspath_prepend` or `syspathinsert` in an attribute, an import, a
            keyword or a string constant but not as the name of a variable,
            argument, function or class, using a package's `__path__` other than
            by iterating it or passing it to `pkgutil.iter_modules`, naming
            `__path__` as a function, class, argument or global too, reaching
            `path`, `__dict__`, `__getattribute__`, `main` or `venv` of `sys` or
            `site`, through a class pattern of a `match` statement on either too,
            passing either to any call, importing from either or importing either
            from another module or under another name, is added to `unparsed`,
            and so is a repository file it cannot read, such as a submodule an
            import reaches, which counts by its gitlink, and, when the repository
            root holds an `__init__.py`, every file whose chain of packages
            reaches the root, since pytest then imports it from above.
        """
        if PurePosixPath(path).suffix in BINARY_SUFFIXES or path in self._sources:
            self.unparsed.add(path)
            return set()
        if (path, extra) not in self._direct:
            self._direct[path, extra] = self._scan(path, extra)
        return self._direct[path, extra]

    def _scan(self, path: str, extra: tuple[PurePosixPath, ...]) -> set[str]:
        if self.search.basedirs(path)[-1] == ROOT and self._holds(ROOT, "__init__"):
            self.unparsed.add(path)
        parsed = self._parse(path)
        if parsed is None:
            return set()
        if parsed.opaque:
            self.unparsed.add(path)
        deps = set().union(*(self._resolve(self._bases(path, extra, level, module), module, names, level > 0) for level, module, names in parsed.imports))
        deps.discard(path)
        return deps

    def _parse(self, path: str) -> Facts | None:
        if path not in self._parsed:
            self._parsed[path] = self._read(path)
        return self._parsed[path]

    def _read(self, path: str) -> Facts | None:
        try:
            if not (self.root / path).is_file():
                raise FileNotFoundError(path)
            source = (self.root / path).read_bytes()
        except OSError:
            if self.tree.is_file(path) or path in self._generated:
                self.unparsed.add(path)
            return None
        if path in self._generated:
            self.disk_sources[path] = hashlib.sha256(source).hexdigest()
        parsed = facts_of(source)
        if parsed is None:
            self.unparsed.add(path)
        return parsed

    def _packages(self, path: str) -> frozenset[str]:
        directory = path[: path.rfind("/") + 1]
        if directory not in self._package_memo:
            parents = PurePosixPath(path).parents
            inits = frozenset(init for parent in parents if self._loads(init := (parent / "__init__.py").as_posix()))
            compiled = (self.binaries.of(parent, "__init__") | self._on_disk(parent, "__init__") for parent in parents)
            self._package_memo[directory] = inits.union(*compiled)
        return self._package_memo[directory]

    def imported(self, test: str) -> set[str]:
        """
        Args:
            test: a repository-relative `.py` test file.

        Returns:
            The repository files the test's own import statements name,
            resolved as `direct` resolves them for the test's run.
        """
        return self.direct(test, self.search.entries(test))

    def closure(self, path: str, test: str) -> set[str]:
        """
        Args:
            path: a repository-relative `.py` file.
            test: the test the run loads it for, the file itself or a test
                below a `conftest.py`.

        Returns:
            Every repository file it imports, directly or through others, and the
            `__init__.py` and every compiled `__init__` of every package that
            holds the file or one of those imports, as Python runs them on
            import, and every compiled form of the file and the package of its
            name beside it, since Python runs either in its place, and, for the
            test itself, every module that has its dotted name or that of a
            package above it, since pytest imports each by that name, and, with
            what they import, every module and package directly beneath a
            `sys.path` entry of the test that is named like one of the standard
            library, with every module beneath such a package, since a library
            module that imports the name gets it instead, but neither a submodule
            of that name nor a `.pyx`, `.ipynb`, `.c` or `.cpp` file, which
            yields to the library until it is built, and every module of a folder
            on the way to the test or a conftest that has the name of a package
            of the library and there the name of one of its modules, such as
            `http/client.py` for `http/tests/test_a.py`, since pytest's
            `importlib` import mode puts the folder in the place of the package;
            never the file itself. An absolute import in any of them resolves
            from the `sys.path` entries of the test as well, since the test run
            put them there.
        """
        extra = self.search.entries(test)
        files, standing = self._named.loaded(path, test)
        return self._reached({path, *files, *self._namespaces([standing])}, extra, self._standing_in(extra)) - {path}

    def namesakes(self, paths: set[str], test: str, known: set[str]) -> set[str]:
        """
        Args:
            paths: the test file and each `conftest.py` its run loads.
            test: the test the run loads them for.
            known: files that count already, with all they import.

        Returns:
            `known` and every module named like one of `paths` or the folders
            above it, with what it imports, such as `src/app/__init__.py` for
            `tests/app/test_a.py`: under `consider_namespace_packages`,
            pytest looks the file up by its name from each folder above it,
            those above the repository included,
            and under `--import-mode=append` it imports the file by a name
            that every earlier entry of `sys.path` may take, so either
            imports the packages of that name wherever they are. A name no
            module has counts for nothing, unlike one an import statement
            names, so the base still proves the test.
        """
        files, standing = self._named.of(paths, test)
        return self._reached(files | self._namespaces([standing]), self.search.entries(test), frozenset(known))

    def _reached(self, starts: set[str], extra: tuple[PurePosixPath, ...], known: frozenset[str]) -> set[str]:
        seen = {*known, *starts}
        stack = list(starts - known)
        while stack:
            current = stack.pop()
            for dep in self.direct(current, extra) | self._packages(current.removesuffix("/__path__")):
                if dep not in seen:
                    seen.add(dep)
                    stack.append(dep)
        return seen
