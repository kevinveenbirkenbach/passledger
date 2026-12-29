from __future__ import annotations

import bisect
import codecs
import os
import re
from collections.abc import Iterable, Iterator, Sequence
from pathlib import Path
from typing import NamedTuple

from passledger.config import ConfigError

DIRECTIVE = re.compile(r"^\s*(#|//|--|;|/?\*|\{#|<!--)\s*covers:\s*(\S.*)")
CLOSERS = {"*": "*/", "/*": "*/", "{#": "#}", "<!--": "-->"}
NEAR_MISS = re.compile(r"^\s*[^\w\s'\"][^\w'\"]*?covers?\s*[:：](?![:：])", re.IGNORECASE)
NOT_A_DIRECTIVE = re.compile(r"nocheck:\s*covers\b")
LINE = re.compile(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+")
REASON = "reason:"


class Directive(NamedTuple):
    """
    Args:
        values: the covers values of one directive line.
        reason: the words after its `reason:` token, without the comment
            closer; empty when it gives none.
    """

    values: tuple[str, ...]
    reason: str


class Covers(NamedTuple):
    """
    Args:
        directives: every directive line of a file, in order.
        misspelled: the lines `misspelled` names.
    """

    directives: list[Directive]
    misspelled: list[int]

    def values(self) -> list[str]:
        return [value for directive in self.directives for value in directive.values]

    def reasoned(self) -> bool:
        return any(directive.reason for directive in self.directives)


def glob_regex(pattern: str) -> re.Pattern[str]:
    """
    Args:
        pattern: a repository-relative glob; `**` crosses directories, `*`
            and `?` do not, and a trailing `/**` also matches the path
            before it, so `data/**` selects the entry `data` itself when it
            is a link; a run of trailing `/**` counts as one.

    Returns:
        The compiled expression matching a whole path.
    """
    while pattern.endswith("/**/**"):
        pattern = pattern[:-3]
    out = []
    i = 0
    while i < len(pattern):
        if i > 0 and pattern[i:] == "/**":
            out.append("(?:/.*)?")
            i += 3
        elif pattern.startswith("**/", i):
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
    return re.compile(r"\A" + "".join(out) + r"\Z", re.DOTALL)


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
    return sorted(set(matching(values, sorted(set(paths)))))


def matching(values: Iterable[str], ordered: Sequence[str]) -> Iterator[str]:
    """
    Args:
        values: globs or `re:` expressions.
        ordered: candidate repository-relative paths, sorted, each once.

    Returns:
        Each path a value matches, once per value that matches it; a glob
        reads only the paths that start with its part before the first
        wildcard, without that part's trailing slash, since a trailing `/**`
        also matches the path before it. Every value is compiled before the
        first path is read, so an invalid expression raises `ConfigError`
        even when the caller stops at an earlier value's first match.
    """
    scans = [(matcher(value), "" if value.startswith("re:") else re.split(r"[*?]", value, maxsplit=1)[0].removesuffix("/")) for value in values]
    return _scan(scans, ordered)


def _scan(scans: list[tuple[re.Pattern[str], str]], ordered: Sequence[str]) -> Iterator[str]:
    for pattern, start in scans:
        index = bisect.bisect_left(ordered, start)
        while index < len(ordered) and ordered[index].startswith(start):
            if pattern.search(ordered[index]):
                yield ordered[index]
            index += 1


def declared(path: Path) -> list[str]:
    """
    Args:
        path: a test file in any language.

    Returns:
        Every `covers:` value of the file, in order, a line holding one or
        more separated by whitespace and ending at a `reason:` token, after
        which the line gives its reason; the closer of the comment the line
        opens with, such as `#}` after `{#` or `-->` after `<!--`, is never
        part of a value, written with or without a space before it; the file
        is read as UTF-8, or as UTF-16 or UTF-32 when it starts with their
        byte order mark, and a UTF-8 byte order mark is dropped.
    """
    return covers(path).values()


def covers(path: Path) -> Covers:
    """
    Args:
        path: a test file in any language, read as `declared` reads it.

    Returns:
        What its lines declare and misspell, from one read of the file; only
        a line that holds `cover` in any case can do either.
    """
    named = [(number, line.rstrip("\r\n")) for number, line in enumerate(lines(text(path)), 1) if "cover" in line.lower()]
    directives = [_directive(match) for _, line in named if (match := DIRECTIVE.match(line))]
    return Covers(directives, [number for number, line in named if _misspells(line)])


def reasoned(path: Path) -> bool:
    """
    Args:
        path: a test file in any language, read as `declared` reads it.

    Returns:
        Whether a directive line of it gives a reason after `reason:`.
    """
    return covers(path).reasoned()


def misspelled(path: Path) -> list[int]:
    """
    Args:
        path: a test file in any language, read as `declared` reads it.

    Returns:
        The 1-based numbers of the lines that open with punctuation other
        than a quote and, after only punctuation and whitespace, name
        `cover` or `covers` and an ASCII or full-width colon in any case and
        spacing, such as `## covers:`, `// @covers:`, `# - cover:`,
        `# covers :`, a `# covers:` without a value or one whose first word
        is `reason:`, but declare no value `declared` reads; a colon doubled
        as in PHPUnit's `@covers ::method` names no directive, and a line
        holding `nocheck: covers`, such as a YAML or JavaScript fixture's
        `covers:` key, is never named.
    """
    return covers(path).misspelled


def _misspells(line: str) -> bool:
    return NEAR_MISS.match(line) is not None and not _declares(line) and not NOT_A_DIRECTIVE.search(line)


def _declares(line: str) -> bool:
    match = DIRECTIVE.match(line)
    return match is not None and bool(_directive(match).values)


def text(path: Path) -> str:
    """
    Args:
        path: a file in any language.

    Returns:
        Its text read as `declared` reads it: UTF-8, or UTF-16 or UTF-32 when
        it starts with their byte order mark, a UTF-8 byte order mark dropped;
        empty when it cannot be read or is no regular file.
    """
    if not os.path.isfile(path):
        return ""
    try:
        data = path.read_bytes()
    except OSError:
        return ""
    return data.decode(_encoding(data), errors="replace")


def lines(text: str) -> list[str]:
    """
    Args:
        text: the text of a file.

    Returns:
        Its lines with their line ends, split only at `\\n`, `\\r\\n` and
        `\\r`, as Python reads source lines, never at a form feed, a vertical
        tab, NEL or a Unicode line or paragraph separator.
    """
    return LINE.findall(text)


def _encoding(data: bytes) -> str:
    if data.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
        return "utf-32"
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return "utf-16"
    return "utf-8-sig"


def _directive(match: re.Match[str]) -> Directive:
    tokens = match.group(2).split()
    tokens[-1] = tokens[-1].removesuffix(CLOSERS.get(match.group(1), ""))
    words = [token for token in tokens if token]
    if REASON not in words:
        return Directive(tuple(words), "")
    cut = words.index(REASON)
    return Directive(tuple(words[:cut]), " ".join(words[cut + 1 :]))
