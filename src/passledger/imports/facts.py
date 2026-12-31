from __future__ import annotations

import ast
import functools
import warnings
from typing import NamedTuple

IMPORT_PATH_NAMES = (
    "sys.path",
    "meta_path",
    "path_hooks",
    "path_importer_cache",
    "submodule_search_locations",
    "addsitedir",
    "addpackage",
    "addsitepackages",
    "addusersitepackages",
    "syspath_prepend",
    "syspathinsert",
)
PACKAGE_PATH = "__path__"
PACKAGE_PATH_READERS = {"iter_modules"}
BINDING_NODES = (ast.Name, ast.arg, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Global, ast.Nonlocal)
PATH_MODULES = {"sys", "site"}
PATH_ATTRIBUTES = {"path", "__dict__", "__getattribute__", "__setattr__", "__delattr__", "main", "venv"}


class Walked(NamedTuple):
    """
    Args:
        nodes: every node of a syntax tree that has fields, breadth first,
            with the strings its fields hold.
        text: all those strings, joined by NUL, which no name searched for holds.
    """

    nodes: list[tuple[ast.AST, list[str]]]
    text: str

    @classmethod
    def of(cls, tree: ast.Module) -> Walked:
        found: list[ast.AST] = [tree]
        nodes = []
        for node in found:
            strings = []
            for name in node._fields:
                value = getattr(node, name, None)
                for item in value if isinstance(value, list) else (value,):
                    if isinstance(item, str):
                        strings.append(item)
                    elif isinstance(item, ast.AST) and item._fields:
                        found.append(item)
            nodes.append((node, strings))
        return cls(nodes, "\0".join(text for _, strings in nodes for text in strings))


class Facts(NamedTuple):
    """
    Args:
        imports: level, module and names of every import statement, and of
            every `pytest_plugins` entry as an absolute import, each once.
        opaque: whether `pytest_plugins` or a change of the import path may
            load modules no statement names, as `ImportGraph.direct` lists.
    """

    imports: tuple[tuple[int, str | None, tuple[str, ...]], ...]
    opaque: bool

    @classmethod
    def of(cls, tree: ast.Module, source: bytes) -> Facts:
        """
        Args:
            tree: the syntax tree of a Python file.
            source: the bytes it was parsed from.

        Returns:
            Everything `ImportGraph.direct` reads from the file, from one walk
            of the tree.
        """
        walked = Walked.of(tree)
        plugins = _plugins(walked, source)
        imports = [*_imports(walked), *((0, name, ()) for name in plugins or [])]
        return cls(tuple(dict.fromkeys(imports)), plugins is None or _changes_import_path(walked))


@functools.cache
def facts_of(source: bytes) -> Facts | None:
    """
    Args:
        source: the bytes of a Python file.

    Returns:
        Its facts, or None when Python cannot parse it; the same bytes are
        parsed once, however many files and trees hold them.
    """
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    return Facts.of(tree, source)


def _imports(walked: Walked) -> list[tuple[int, str | None, tuple[str, ...]]]:
    imports = []
    for node, _ in walked.nodes:
        if isinstance(node, ast.Import):
            imports += [(0, alias.name, ()) for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            imports.append((node.level, node.module, tuple(alias.name for alias in node.names)))
    return imports


def _changes_import_path(walked: Walked) -> bool:
    if _names_import_path(walked) or _uses_package_path(walked):
        return True
    return any(name in walked.text for name in PATH_MODULES) and any(_reaches_path_module(node) for node, _ in walked.nodes)


def _names_import_path(walked: Walked) -> bool:
    names = [name for name in IMPORT_PATH_NAMES if name in walked.text]
    if not names:
        return False
    named = (text for node, strings in walked.nodes if not isinstance(node, BINDING_NODES) for text in strings)
    return any(name in text for text in named for name in names)


def _uses_package_path(walked: Walked) -> bool:
    if PACKAGE_PATH not in walked.text:
        return False
    reads = _package_path_reads(walked)
    for node, strings in walked.nodes:
        if _is_package_path(node):
            if id(node) not in reads:
                return True
        elif any(PACKAGE_PATH in text for text in strings):
            return True
    return False


def _is_package_path(node: ast.AST) -> bool:
    return (isinstance(node, ast.Name) and node.id == PACKAGE_PATH) or (isinstance(node, ast.Attribute) and node.attr == PACKAGE_PATH)


def _package_path_reads(walked: Walked) -> set[int]:
    reads: set[int] = set()
    for node, _ in walked.nodes:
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
    if isinstance(node, ast.Match):
        return _matches_path_module(node)
    return _passes_path_module(node)


def _matches_path_module(node: ast.Match) -> bool:
    subject = any(_is_path_module(part) for part in ast.walk(node.subject))
    patterns = (part for case in node.cases for part in ast.walk(case.pattern))
    return subject and any(isinstance(part, ast.MatchClass) and PATH_ATTRIBUTES & set(part.kwd_attrs) for part in patterns)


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


def _mentions(walked: Walked, name: str) -> int:
    return sum(name in text for _, strings in walked.nodes for text in strings) if name in walked.text else 0


def _methods(walked: Walked, name: str) -> int:
    classes = (node for node, _ in walked.nodes if isinstance(node, ast.ClassDef))
    functions = (item for cls in classes for item in cls.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)))
    return sum(function.name == name for function in functions)


def _defines_getattr(walked: Walked) -> bool:
    return _mentions(walked, "__getattr__") > _methods(walked, "__getattr__")


def _plain_assigns(walked: Walked, source: bytes) -> list[ast.Assign | ast.AnnAssign] | None:
    mentions = _mentions(walked, "pytest_plugins")
    assigns = [node for node, _ in walked.nodes if _assigns_plugins(node)] if mentions else []
    counts = {source.count(b"pytest_plugins"), mentions}
    return assigns if counts == {len(assigns)} and not _defines_getattr(walked) else None


def _plugins(walked: Walked, source: bytes) -> list[str] | None:
    assigns = _plain_assigns(walked, source)
    names = [_plugin_names(node.value) for node in assigns or []]
    if assigns is None or None in names:
        return None
    return [name for found in names for name in found]
