from __future__ import annotations

import os
from pathlib import Path

NAMESPACE = "namespace"
LOADED = "loaded"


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
        the names of its directories that are identifiers; an entry that
        cannot be stat'ed, such as a looping link, counts as absent, and so
        does every entry of a directory that cannot be read.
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
        if is_dir and entry.name.isidentifier():
            packages.add(entry.name)
        elif is_file:
            for name in module_names(entry.name):
                if loadable(entry.name, name):
                    modules.setdefault(name, []).append(entry.name)
    return modules, packages
