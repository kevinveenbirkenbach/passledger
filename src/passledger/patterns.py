from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path

DIRECTIVE = re.compile(r"^\s*(?:#|//|--|;|/?\*|\{#|<!--)\s*covers:\s*(\S+)")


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
        A pattern whose `search` tells whether a path matches.
    """
    if value.startswith("re:"):
        return re.compile(value[3:])
    return glob_regex(value)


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
        Every `covers:` value of the file, in order; a comment closer such
        as `#}` or `-->` is never part of the value.
    """
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return [match.group(1) for match in map(DIRECTIVE.match, text.splitlines()) if match]
