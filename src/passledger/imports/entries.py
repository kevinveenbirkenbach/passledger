from __future__ import annotations

import functools
import os
import sys
import sysconfig
from importlib.machinery import BuiltinImporter, FrozenImporter, PathFinder
from pathlib import Path

NAMESPACE = "namespace"
LOADED = "loaded"
PURE = sysconfig.get_path("stdlib")
NATIVE = os.path.join(sys.base_exec_prefix, sys.platlibdir, os.path.basename(PURE), "lib-dynload")
LIBRARY = (PURE, NATIVE, os.path.join(PURE, "lib-dynload"), os.path.join(sys.base_exec_prefix, "DLLs"))


@functools.cache
def in_library(name: str) -> bool:
    """
    Args:
        name: a module name without a dot.

    Returns:
        Whether the standard library of this Python holds it: the list of
        its names is the same on every platform, so it also names modules
        this Python lacks, such as `msvcrt` outside Windows. Only the places
        of the library are asked, so a file on the path of passledger itself,
        such as one of the repository under `python -m passledger`, neither
        joins the library nor hides a module of it.
    """
    if name not in sys.stdlib_module_names:
        return False
    spec = BuiltinImporter.find_spec(name) or FrozenImporter.find_spec(name) or PathFinder.find_spec(name, LIBRARY)
    return spec is not None and spec.origin is not None


@functools.cache
def library_modules(package: str) -> tuple[tuple[str, ...], ...]:
    """
    Args:
        package: a folder name.

    Returns:
        The names, below it, of the modules beneath the package of that name
        in the standard library, none for `test`, the tests of the library
        itself: the list of its names leaves them out.
    """
    if not in_library(package):
        return ()
    top = Path(PURE, package)
    return tuple(path.relative_to(top).with_suffix("").parts for path in sorted(top.rglob("*.py")))


def fold(directory: str) -> str:
    return "" if directory == "__pycache__" else directory.removesuffix("/__pycache__")


def loadable(entry: str, name: str) -> bool:
    if entry in (f"{name}.py", f"{name}.pyc"):
        return True
    native = entry.startswith(f"{name}.") and entry.endswith((".so", ".pyd"))
    return native or (entry.startswith(f"{name}_d.") and entry.endswith(".pyd"))


def module_names(entry: str) -> tuple[str, ...]:
    stem = entry.split(".")[0]
    if entry.endswith(".pyd") and stem.endswith("_d") and len(stem) > 2:
        return stem, stem.removesuffix("_d")
    return (stem,)


def listing(directory: Path) -> tuple[dict[str, list[str]], set[str]]:
    """
    Args:
        directory: a directory on disk.

    Returns:
        Each module name to the files in it Python loads for the name, and
        the names of its directories; an entry that cannot be stat'ed, such
        as a looping link, counts as absent, and so does every entry of a
        directory that cannot be read.
    """
    modules: dict[str, list[str]] = {}
    packages: set[str] = set()
    try:
        entries = list(os.scandir(directory))
    except OSError:
        entries = []
    for entry in entries:
        try:
            is_dir, is_file = entry.is_dir(), entry.is_file()
        except OSError:
            continue
        if is_dir:
            packages.add(entry.name)
        elif is_file:
            for name in module_names(entry.name):
                if loadable(entry.name, name):
                    modules.setdefault(name, []).append(entry.name)
    return modules, packages
