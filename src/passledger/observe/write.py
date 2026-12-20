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

CODING = re.compile(r"^[ \t\f]*#.*?coding[:=]")


def write(path: Path, values: tuple[str, ...]) -> None:
    """
    Args:
        path: a Python test file, read as UTF-8 with or without a byte order mark.
        values: the covers values it declares from now on, in one directive
            that replaces every covers line it holds, at the place of the
            first one, or else below a leading shebang and encoding line;
            the file a link reaches is replaced at once by a new file of the
            same mode, so a reader never sees half of it and a link placed
            there meanwhile is replaced, never followed.
    """
    data = path.read_bytes()
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ConfigError(f"{path} is no UTF-8 text, so observe cannot write its covers: line: {exc}") from exc
    mark = codecs.BOM_UTF8 if data.startswith(codecs.BOM_UTF8) else b""
    _replace(Path(os.path.realpath(path)), mark + "".join(_edited(lines(text), values)).encode("utf-8"))


def _replace(target: Path, data: bytes) -> None:
    mode = stat.S_IMODE(target.stat().st_mode)
    descriptor, temporary = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
        os.chmod(temporary, mode)
        os.replace(temporary, target)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temporary)
        raise


def _edited(lines: list[str], values: tuple[str, ...]) -> list[str]:
    newline = _newline(lines)
    first = next((index for index, line in enumerate(lines) if DIRECTIVE.match(line)), None)
    kept = [line for line in lines if not DIRECTIVE.match(line)]
    position = _head(kept) if first is None else first
    if position and not kept[position - 1].endswith(("\n", "\r")):
        kept[position - 1] += newline
    kept.insert(position, f"# covers: {' '.join(values)}{newline}")
    return kept


def _newline(lines: list[str]) -> str:
    return "\r\n" if lines and lines[0].endswith("\r\n") else "\n"


def _head(lines: list[str]) -> int:
    marks = [index + 1 for index, line in enumerate(lines[:2]) if (index == 0 and line.startswith("#!")) or CODING.match(line)]
    return max(marks, default=0)
