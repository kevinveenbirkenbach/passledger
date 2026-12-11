from __future__ import annotations

import codecs
import re
from collections.abc import Iterable
from pathlib import Path

from passledger.config import ConfigError

DIRECTIVE = re.compile(r"^\s*(#|//|--|;|/?\*|\{#|<!--)\s*covers:\s*(\S.*)")
CLOSERS = {"*": "*/", "/*": "*/", "{#": "#}", "<!--": "-->"}
NEAR_MISS = re.compile(r"^\s*[^\w\s'\"]+[^\w'\"]*?covers?\s*[:：]", re.IGNORECASE)


def glob_regex(pattern: str) -> re.Pattern[str]:
    """
    Args:
        pattern: a repository-relative glob; `**` crosses directories, `*` and `?` do not.

    Returns:
        The compiled expression matching a whole path.
    """
    out = []
    i = 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile(r"\A" + "".join(out) + r"\Z")


def matcher(value: str) -> re.Pattern[str]:
    """
    Args:
        value: a glob, or a regular expression over the path when prefixed `re:`.

    Returns:
        A pattern whose `search` tells whether a path matches; an invalid
        expression raises `ConfigError`.
    """
    if not value.startswith("re:"):
        return glob_regex(value)
    try:
        return re.compile(value[3:])
    except re.error as exc:
        raise ConfigError(f"covers value {value!r} is no regular expression: {exc}") from exc


def select(values: Iterable[str], paths: Iterable[str]) -> list[str]:
    """
    Args:
        values: globs or `re:` expressions.
        paths: candidate repository-relative paths.

    Returns:
        The sorted paths any value matches.
    """
    compiled = [matcher(value) for value in values]
    return sorted(path for path in paths if any(p.search(path) for p in compiled))


def declared(path: Path) -> list[str]:
    """
    Args:
        path: a test file in any language.

    Returns:
        Every `covers:` value of the file, in order, a line holding one or
        more separated by whitespace; the closer of the comment the line
        opens with, such as `#}` after `{#` or `-->` after `<!--`, is never
        part of a value, written with or without a space before it; the file
        is read as UTF-8, or as UTF-16 or UTF-32 when it starts with their
        byte order mark, and a UTF-8 byte order mark is dropped.
    """
    matches = (match for match in map(DIRECTIVE.match, _lines(path)) if match)
    return [value for match in matches for value in _values(match)]


def misspelled(path: Path) -> list[int]:
    """
    Args:
        path: a test file in any language, read as `declared` reads it.

    Returns:
        The 1-based numbers of the lines that open with punctuation other
        than a quote and, after only punctuation and whitespace, name
        `cover` or `covers` and an ASCII or full-width colon in any case and
        spacing, such as `## covers:`, `// @covers:`, `# - cover:`,
        `# covers :` or a `# covers:` without a value, but are no directive
        `declared` reads.
    """
    return [number for number, line in enumerate(_lines(path), 1) if NEAR_MISS.match(line) and not DIRECTIVE.match(line)]


def _lines(path: Path) -> list[str]:
    try:
        data = path.read_bytes()
    except OSError:
        return []
    return data.decode(_encoding(data), errors="replace").splitlines()


def _encoding(data: bytes) -> str:
    if data.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
        return "utf-32"
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return "utf-16"
    return "utf-8-sig"


def _values(match: re.Match[str]) -> list[str]:
    tokens = match.group(2).split()
    tokens[-1] = tokens[-1].removesuffix(CLOSERS.get(match.group(1), ""))
    return [token for token in tokens if token]
