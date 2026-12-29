from __future__ import annotations

import codecs
import contextlib
import os
import re
import stat
import tempfile
from pathlib import Path

from passledger.config import ConfigError
from passledger.patterns import DIRECTIVE, lines

CODING = re.compile(r"^[ \t\f]*#.*?coding[:=][ \t]*[-\w.]+", re.ASCII)


def write(path: Path, values: tuple[str, ...]) -> None:
    """
    Args:
        path: a Python test file, read as UTF-8 with or without a byte order mark.
        values: the covers values it declares from now on, in one directive
            that replaces every covers line it holds, at the place of the
            first one, or else below a leading shebang and encoding line,
            always below an encoding line the file has, and with a UTF-8 one
            above it where Python would otherwise find a new one;
            the file a link reaches is replaced at once by a new file of the
            same mode, owner and group, so a reader never sees half of it
            and a link placed there meanwhile is replaced, never followed; a
            file the user may not write, or whose owner or group the new file
            cannot take, stays as it is and raises OSError.
    """
    data = path.read_bytes()
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ConfigError(f"{path} is no UTF-8 text, so observe cannot write its covers: line: {exc}") from exc
    mark = codecs.BOM_UTF8 if data.startswith(codecs.BOM_UTF8) else b""
    _replace(Path(os.path.realpath(path)), mark + "".join(_edited(lines(text), values)).encode("utf-8"))


def _replace(target: Path, data: bytes) -> None:
    with target.open("r+b") as current:
        held = os.fstat(current.fileno())
    descriptor, temporary = tempfile.mkstemp(dir=target.parent, prefix=".passledger-", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            _handed(handle.fileno(), temporary, held, target)
        os.replace(temporary, target)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temporary)
        raise


def _handed(descriptor: int, temporary: str, held: os.stat_result, target: Path) -> None:
    try:
        if hasattr(os, "fchown"):
            os.fchown(descriptor, held.st_uid, held.st_gid)
    except OSError as exc:
        raise OSError(exc.errno, f"its owner and group cannot be kept: {exc.strerror}", os.fspath(target)) from exc
    os.chmod(descriptor if os.chmod in os.supports_fd else temporary, stat.S_IMODE(held.st_mode))


def _edited(lines: list[str], values: tuple[str, ...]) -> list[str]:
    newline = _newline(lines)
    kept = [line for line in lines if not DIRECTIVE.match(line)]
    encoded = _encoded([line for line in lines[:2] if not DIRECTIVE.match(line)])
    position = _position(lines, kept, encoded)
    if position and not kept[position - 1].endswith(("\n", "\r")):
        kept[position - 1] += newline
    kept.insert(position, f"# covers: {' '.join(values)}{newline}")
    if not encoded and _encoded(kept[:2]):
        kept.insert(position, f"# -*- coding: utf-8 -*-{newline}")
    return kept


def _encoded(lines: list[str]) -> bool:
    return any(map(CODING.match, lines))


def _position(lines: list[str], kept: list[str], encoded: bool) -> int:
    first = next((index for index, line in enumerate(lines) if DIRECTIVE.match(line)), None)
    if first is None:
        return _head(kept)
    return max(first, _head(kept)) if encoded else first


def _newline(lines: list[str]) -> str:
    return "\r\n" if lines and lines[0].endswith("\r\n") else "\n"


def _head(lines: list[str]) -> int:
    marks = [index + 1 for index, line in enumerate(lines[:2]) if (index == 0 and line.startswith("#!")) or CODING.match(line)]
    return max(marks, default=0)
