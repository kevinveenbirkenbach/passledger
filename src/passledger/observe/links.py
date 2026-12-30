from __future__ import annotations

import os
from collections.abc import Callable, Iterator

from passledger.observe.frames import Frames

LINK_HOPS = 40


class Links:
    """
    Args:
        frames: tells which paths lie inside the repository.
        root: the real path of the repository root.
        readlink: the unwrapped `os.readlink`.
    """

    def __init__(self, frames: Frames, root: str, readlink: Callable[[str], str]) -> None:
        self.frames = frames
        self.root = root
        self.readlink = readlink

    def ways(self, absolute: str) -> Iterator[str]:
        """
        Args:
            absolute: a path that is accessed at this moment.

        Yields:
            The repository-relative path the way goes on with, each time it
            enters the repository from outside or follows a link into it, so
            the file reached stays known when a link is gone later; nothing
            for a path that passes no link.
        """
        relative = self.frames.relative(absolute)
        inside = relative is not None
        held: list[str] = []
        last = 0 if inside else None
        for hops, way in self._walk(self.root if inside else "/", steps(relative if inside else absolute)):
            if way is not None and last != hops:
                held.append(way)
            last = None if way is None else hops
            if hops:
                yield from held
                held.clear()

    def _walk(self, head: str, pending: list[str]) -> Iterator[tuple[int, str | None]]:
        hops = 0
        moved = True
        while hops <= LINK_HOPS:
            if moved and pending[:1] != [".."]:
                yield hops, self.frames.relative(os.path.join(head, *pending))
                moved = False
            if not pending:
                return
            part = pending.pop(0)
            target = None if part == ".." else self._target(os.path.join(head, part))
            moved = moved or target is not None or part == ".."
            if target is not None:
                hops += 1
                pending[:0] = steps(target)
            head = beyond(head, part, target)

    def _target(self, path: str) -> str | None:
        try:
            return self.readlink(path)
        except OSError:
            return None


def beyond(head: str, part: str, target: str | None) -> str:
    """
    Args:
        head: the directory a way has reached.
        part: its next component.
        target: the text of the link that component is, or None.

    Returns:
        The directory the way goes on from.
    """
    if target is not None:
        return "/" if target.startswith("/") else head
    return os.path.dirname(head) if part == ".." else os.path.join(head, part)


def steps(path: str) -> list[str]:
    """
    Args:
        path: a path with `/` between its components.

    Returns:
        Its components without empty and `.` ones.
    """
    return [part for part in path.split("/") if part not in ("", ".")]
