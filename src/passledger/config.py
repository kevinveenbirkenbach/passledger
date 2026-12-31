from __future__ import annotations

import os
import re
import shlex
import string
import tomllib
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from itertools import groupby, takewhile
from pathlib import Path
from typing import NamedTuple

from passledger.gitfs import LINK, ignored, stores

LEDGER_ENV = "PASSLEDGER_DB"
PYTHONPATH = "PYTHONPATH"
ADDOPTS = "PYTEST_ADDOPTS"
CONFIG_FILE = "pyproject.toml"
KEYS = frozenset(
    {"ledger", "global", "salt-env", "python-roots", "base", "base-proof", "exempt", "self-exempt", "baseline", "suite", "mirror", "default"}
)
SUITE_KEYS = frozenset({"name", "tests", "runner-args", "require-covers"})


class _NameFormatter(string.Formatter):
    def get_field(self, field_name: str, args: Sequence[object], kwargs: Mapping[str, object]) -> tuple[object, str]:
        return self.get_value(field_name, args, kwargs), field_name

    def get_value(self, key: int | str, args: Sequence[object], kwargs: Mapping[str, object]) -> object:
        value = super().get_value(key, args, kwargs)
        if value is None:
            raise ValueError(f"the named group {key!r} took no part in the match")
        return value

    def convert_field(self, value: object, conversion: str | None) -> object:
        if conversion is not None:
            raise ValueError(f"a field takes no conversion, got !{conversion}")
        return value

    def format_field(self, value: object, format_spec: str) -> str:
        text = str(value)
        if format_spec == "snake":
            return text.replace("-", "_")
        if format_spec == "pascal":
            return "".join(part.capitalize() for part in re.split(r"[_\-.]", text) if part)
        if format_spec:
            raise ValueError(f"the format {format_spec!r} is neither snake nor pascal")
        return text


_FORMATTER = _NameFormatter()
LINKS = 40


@dataclass(frozen=True)
class Rule:
    pattern: re.Pattern[str]
    templates: tuple[str, ...]

    def expand(self, path: str) -> tuple[str, ...]:
        """
        Args:
            path: a repository-relative path.

        Returns:
            The templates filled with the named groups of the pattern's match,
            or nothing when the pattern does not match. A field may carry
            `:snake` (dashes become underscores) or `:pascal` (PascalCase from
            `_`, `-` and `.` separated words). A template the match cannot
            fill, or a field that carries another format, a conversion such as
            `!r` or more than a group's name, raises `ConfigError`, and so
            does a glob the match turns into a `re:` expression.
        """
        match = self.pattern.search(path)
        if not match:
            return ()
        return tuple(_fill(template, match.groupdict()) for template in self.templates)


def _fill(template: str, fields: dict[str, str | None]) -> str:
    try:
        for _, _, spec, _ in _FORMATTER.parse(template):
            if spec and "{" in spec:
                raise ValueError(f"the format {spec!r} names another field")
        filled = _FORMATTER.format(template, **fields)
        if filled.startswith("re:") and not template.startswith("re:"):
            raise ValueError(f"{filled!r} would be read as a regular expression")
        return filled
    except (KeyError, IndexError, AttributeError, TypeError, ValueError) as exc:
        raise ConfigError(f"template {template!r}: {exc!r}") from exc


class Suite(NamedTuple):
    """
    Args:
        tests: globs of the suite's test files.
        runner_args: the pytest arguments `observe` runs each of its test files with.
        require_covers: whether `lint` fails each of its test files whose
            effective inputs select every file, unless a covers line of it
            gives a reason.
    """

    tests: tuple[str, ...]
    runner_args: tuple[str, ...]
    require_covers: bool


@dataclass(frozen=True)
class Config:
    root: Path
    ledger: Path
    suites: dict[str, Suite]
    mirrors: tuple[Rule, ...]
    defaults: tuple[Rule, ...]
    global_inputs: tuple[str, ...]
    salt_env: tuple[str, ...]
    relative_env: tuple[tuple[str, str], ...]
    python_roots: tuple[str, ...]
    declared_roots: tuple[str, ...]
    base: str | None
    base_proof: str | None
    exempt: re.Pattern[str] | None
    self_exempt: re.Pattern[str] | None
    baseline: Path | None


class ConfigError(ValueError):
    pass


def _strings(table: dict, key: str) -> tuple[str, ...]:
    value = table.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ConfigError(f"[tool.passledger] {key} must be a list of strings")
    return tuple(value)


def _document(root: Path) -> dict:
    pyproject = root / CONFIG_FILE
    if not pyproject.is_file():
        return {}
    try:
        return tomllib.loads(pyproject.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ConfigError(f"{pyproject} is no TOML: {exc}") from exc


def _pytest_paths(document: dict) -> tuple[str, ...]:
    pytest = document.get("tool", {}).get("pytest", {})
    values = (pytest.get("pythonpath", []), pytest.get("ini_options", {}).get("pythonpath", []))
    try:
        paths = tuple(path for value in values for path in (shlex.split(value) if isinstance(value, str) else value))
    except ValueError as exc:
        raise ConfigError(f"pytest pythonpath cannot be split: {exc}") from exc
    if any("\0" in str(path) for path in paths):
        raise ConfigError("pytest pythonpath must hold no null byte")
    return paths


def _known(table: dict, keys: frozenset[str], where: str) -> None:
    unknown = sorted(set(table) - keys)
    if unknown:
        raise ConfigError(f"{where} has unknown keys: {', '.join(unknown)}")


def _flag(table: dict, key: str, where: str) -> bool:
    value = table.get(key, False)
    if not isinstance(value, bool):
        raise ConfigError(f"{where} {key} must be true or false")
    return value


def _suites(table: dict) -> dict[str, Suite]:
    suites = {}
    for suite in table.get("suite", []):
        name = suite.get("name")
        if not isinstance(name, str):
            raise ConfigError("[[tool.passledger.suite]] needs a name")
        where = f"[[tool.passledger.suite]] {name!r}"
        _known(suite, SUITE_KEYS, where)
        suites[name] = Suite(_strings(suite, "tests"), _strings(suite, "runner-args"), _flag(suite, "require-covers", where))
    return suites


def _rules(table: dict, kind: str, pattern_key: str, templates_key: str) -> tuple[Rule, ...]:
    rules = []
    for raw in table.get(kind, []):
        try:
            templates = raw[templates_key]
            if isinstance(templates, str):
                templates = [templates]
            if not templates or not all(isinstance(t, str) for t in templates):
                raise ConfigError(f"{templates_key} must be a string or a non-empty list of strings")
            rules.append(Rule(re.compile(raw[pattern_key]), tuple(templates)))
        except (KeyError, re.error, ConfigError) as exc:
            raise ConfigError(f"[[tool.passledger.{kind}]] {raw!r}: {exc}") from exc
    return tuple(rules)


def _ledger(table: dict, root: Path) -> Path:
    path = _ledger_path(table, root)
    if link := stored_link(root, Path.cwd() / path):
        raise ConfigError(f"the ledger {path} passes {link}, a link git stores")
    relative = within(root, path)
    if relative is not None and not _ignored_ledger(root, relative):
        raise ConfigError(f"the ledger {path} lies inside the repository, so it must be a path git ignores, with its -wal, -shm and -journal files")
    return path


def _ledger_path(table: dict, root: Path) -> Path:
    if os.environ.get(LEDGER_ENV):
        return root / os.environ[LEDGER_ENV]
    if configured := _text(table, "ledger"):
        return root / configured
    cache = os.environ.get("XDG_CACHE_HOME")
    if not cache or not os.path.isabs(cache):
        cache = str(Path.home() / ".cache")
    return Path(cache) / "passledger" / "ledger.sqlite3"


def _ignored_ledger(root: Path, relative: str) -> bool:
    paths = [relative + suffix for suffix in ("", "-wal", "-shm", "-journal")]
    return all(ignored(root, path) for path in paths) and not any(stores(root, root / path, "") for path in paths)


def _pattern(table: dict, key: str) -> re.Pattern[str] | None:
    if not table.get(key):
        return None
    try:
        return re.compile(table[key])
    except re.error as exc:
        raise ConfigError(f"[tool.passledger] {key}: {exc}") from exc


def _base(table: dict) -> str | None:
    base = table.get("base")
    if base is not None and (not isinstance(base, str) or base.startswith("-")):
        raise ConfigError("[tool.passledger] base must be a git ref that does not start with '-'")
    return base


def _text(table: dict, key: str) -> str | None:
    value = table.get(key)
    if value is not None and not isinstance(value, str):
        raise ConfigError(f"[tool.passledger] {key} must be a string")
    return value


def inside(root: Path, path: Path) -> bool:
    """
    Args:
        root: the repository root.
        path: a path, possibly through symbolic links.

    Returns:
        Whether the file it reaches lies inside the repository.
    """
    return within(root, path) is not None


def within(root: Path, path: Path) -> str | None:
    """
    Args:
        root: the repository root.
        path: a path, possibly through symbolic links.

    Returns:
        The repository-relative path of the file it reaches, or None when it
        lies outside the repository; a directory on the way, or the path
        itself, that is the root's own directory under another spelling, such
        as another case on a case-insensitive filesystem, counts as the root.
    """
    real, base = Path(os.path.realpath(path)), Path(os.path.realpath(root))
    if real.is_relative_to(base):
        return real.relative_to(base).as_posix()
    return next((real.relative_to(parent).as_posix() for parent in (real, *real.parents) if _same(parent, base)), None)


def stored_link(root: Path, path: Path) -> Path | None:
    """
    Args:
        root: the repository root.
        path: an absolute path, possibly through symbolic links.

    Returns:
        The first link git stores, in a submodule too, on the way to its
        file, or None.
    """
    return next((link for link in _links(path) if inside(root, link.parent) and stores(root, link, LINK)), None)


def _links(path: Path) -> Iterator[Path]:
    """
    Args:
        path: a path, possibly through symbolic links.

    Returns:
        Each link the kernel passes on the way to its file once every missing
        folder is there, named without `..`, up to the number it follows.
    """
    for _ in range(LINKS):
        steps = ((step, Path(os.path.normpath(step))) for step in (*reversed(path.parents), path))
        step, link = next((pair for pair in steps if pair[1].is_symlink()), (None, None))
        if link is None:
            return
        yield link
        path = link.parent / os.readlink(link) / path.relative_to(step)


def _same(one: Path, other: Path) -> bool:
    try:
        return os.path.samefile(one, other)
    except OSError:
        return False


def _relative(root: Path, text: str) -> str | None:
    path = Path.cwd() / text
    steps = (path, *path.parents)
    try:
        for base in reversed(steps):
            if _same(base, root) and (".." not in path.relative_to(base).parts or all(inside(root, step) for step in steps if step.is_relative_to(base))):
                return path.relative_to(base).as_posix()
        return within(root, path)
    except OSError:
        return None


def _stays(root: Path, steps: Sequence[Path]) -> list[Path]:
    """
    Args:
        root: the repository root.
        steps: a path and the folders above it, the highest first.

    Returns:
        Each stretch of the way that lies inside the repository, relative to
        the step it enters by.
    """
    groups = [list(group) for within_root, group in groupby(steps, lambda step: inside(root, step)) if within_root]
    return [group[-1].relative_to(group[0]) for group in groups]


def _entry(root: Path, text: str) -> str | None:
    """
    Args:
        root: the repository root.
        text: a folder of the import path, relative to the root or absolute.

    Returns:
        The folder relative to the root, without the parts of the way that
        lie outside the repository and else as it is written, so each folder
        and link of the repository on it stays, also a link that leads out of
        it now; None when it does not end in the repository.
    """
    path, stays = Path.cwd() / root / text, []
    for _ in range(LINKS + 1):
        steps = (*reversed(path.parents), path)
        plain = tuple(takewhile(lambda step: not os.path.islink(step), steps))
        if inside(root, plain[-1]):
            return Path(*stays, *_stays(root, plain), path.relative_to(plain[-1])).as_posix()
        if len(plain) == len(steps):
            return None
        link = steps[len(plain)]
        target = os.readlink(link)
        if os.path.isabs(target):
            stays += _stays(root, plain)
        path = link.parent / target / path.relative_to(link)
    return None


def _pythonpath(root: Path) -> list[tuple[str, str | None]]:
    value = os.environ.get(PYTHONPATH)
    return [(entry, _entry(root, os.path.abspath(entry))) for entry in value.split(os.pathsep)] if value else []


def _addopt(root: Path, token: str) -> str:
    head, equals, tail = ("", "", token) if os.path.isabs(token) else token.partition("=")
    relative = _relative(root, tail) if os.path.isabs(tail) else None
    return token if relative is None else head + equals + relative


def _addopts(root: Path) -> str:
    value = os.environ.get(ADDOPTS, "")
    try:
        return shlex.join(_addopt(root, token) for token in shlex.split(value))
    except ValueError:
        return value


def _relative_env(root: Path) -> tuple[tuple[str, str], ...]:
    entries = (relative or os.path.abspath(entry) for entry, relative in _pythonpath(root))
    return ((PYTHONPATH, os.pathsep.join(entries)), (ADDOPTS, _addopts(root)))


def _python_roots(table: dict, root: Path, pytest_paths: tuple[str, ...]) -> tuple[str, ...]:
    roots = _strings(table, "python-roots")
    if any(Path(entry).is_absolute() or not inside(root, root / entry) for entry in roots):
        raise ConfigError("[tool.passledger] python-roots must be repository-relative directories inside the repository")
    added = (relative for entry in pytest_paths if (relative := _entry(root, str(entry))) is not None)
    variable = (relative for _, relative in _pythonpath(root) if relative is not None)
    return tuple(dict.fromkeys([*(roots or (".",)), *added, *variable]))  # nocheck: clean.default-value -- absolute imports resolve from the repository root unless python-roots names other roots


def _baseline(table: dict, root: Path) -> Path | None:
    baseline = _text(table, "baseline")
    if not baseline:
        return None
    if not inside(root, root / baseline):
        raise ConfigError("[tool.passledger] baseline must lie inside the repository")
    return root / baseline


def load(root: Path) -> Config:
    """
    Args:
        root: the repository root holding `pyproject.toml`.

    Returns:
        The `[tool.passledger]` table as a Config; `PASSLEDGER_DB` overrides its ledger path,
        and the `pythonpath` of `[tool.pytest]` and `[tool.pytest.ini_options]` inside the repository joins the
        Python roots, as pytest puts it on `sys.path`, and so does every `PYTHONPATH` entry inside the
        repository, a relative one read from the working directory; `relative_env` holds `PYTHONPATH`
        and `PYTEST_ADDOPTS` with every path inside the repository, an entry of the one and an absolute
        argument of the other, alone or after its first `=`, written relative to the root, and every
        `PYTHONPATH` entry outside it made absolute.
    """
    try:
        document = _document(root)
        return _config(root, document.get("tool", {}).get("passledger", {}), _pytest_paths(document))
    except ConfigError:
        raise
    except (AttributeError, TypeError) as exc:
        raise ConfigError(f"[tool.passledger] holds a value of the wrong type: {exc}") from exc
    except (ValueError, RecursionError) as exc:
        raise ConfigError(f"[tool.passledger] holds a value passledger cannot use: {exc}") from exc


def _config(root: Path, table: dict, pytest_paths: tuple[str, ...]) -> Config:
    _known(table, KEYS, "[tool.passledger]")
    return Config(
        root=root,
        ledger=_ledger(table, root),
        suites=_suites(table),
        mirrors=_rules(table, "mirror", "source", "test"),
        defaults=_rules(table, "default", "test", "inputs"),
        global_inputs=_strings(table, "global"),
        salt_env=_strings(table, "salt-env"),
        relative_env=_relative_env(root),
        python_roots=_python_roots(table, root, pytest_paths),
        declared_roots=_strings(table, "python-roots"),
        base=_base(table),
        base_proof=_text(table, "base-proof"),
        exempt=_pattern(table, "exempt"),
        self_exempt=_pattern(table, "self-exempt"),
        baseline=_baseline(table, root),
    )
