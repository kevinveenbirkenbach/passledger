from __future__ import annotations

import os
import sys
import sysconfig
from types import FrameType

FROZEN = "<frozen "
LIBRARY_DIRS = frozenset({"site-packages", "dist-packages"})


class Frames:
    """
    Args:
        root: the repository root the recording runs in.
    """

    def __init__(self, root: str) -> None:
        self.roots = tuple(dict.fromkeys([os.path.normpath(root), os.path.realpath(root)]))
        prefixes = {os.path.normpath(prefix) for prefix in (sys.prefix, sys.exec_prefix)}
        self._environments = tuple(f"{prefix}/" for prefix in sorted(prefixes) if self.relative(prefix))
        self._stdlib = tuple(dict.fromkeys(f"{sysconfig.get_paths()[key].rstrip('/')}/" for key in ("stdlib", "platstdlib")))
        self._repository: dict[str, bool] = {}
        self._standard: dict[str, bool] = {}

    def relative(self, absolute: str) -> str | None:
        """
        Args:
            absolute: an absolute path without empty or `.` components.

        Returns:
            The path relative to the repository root, the empty string for the
            root itself, or None outside the repository.
        """
        for root in self.roots:
            if absolute == root:
                return ""
            if absolute.startswith(f"{root}/"):
                return absolute[len(root) + 1 :]
        return None

    def repository(self, filename: str) -> bool:
        """
        Args:
            filename: the file a frame's code comes from.

        Returns:
            Whether it is a file of the repository: inside the root, but not
            in `.git`, a `site-packages` or `dist-packages` directory or an
            environment of the running interpreter that lies inside the root.
        """
        if filename not in self._repository:
            relative = self.relative(filename) if os.path.isabs(filename) else None
            parts = set(relative.split("/")) if relative else set()
            inside = bool(relative) and not relative.startswith(".git/") and not parts & LIBRARY_DIRS
            self._repository[filename] = inside and not filename.startswith(self._environments)
        return self._repository[filename]

    def stdlib(self, filename: str) -> bool:
        """
        Args:
            filename: the file a frame's code comes from.

        Returns:
            Whether it is a module of the standard library, a frozen one included.
        """
        if filename not in self._standard:
            library = bool(LIBRARY_DIRS & set(filename.split("/")))
            self._standard[filename] = filename.startswith(FROZEN) or (filename.startswith(self._stdlib) and not library)
        return self._standard[filename]

    def on_stack(self, frame: FrameType | None) -> bool:
        """
        Args:
            frame: the innermost frame of an event.

        Returns:
            Whether a frame of a repository file is on its stack.
        """
        return self.innermost(frame) is not None

    def innermost(self, frame: FrameType | None) -> FrameType | None:
        """
        Args:
            frame: the innermost frame of an event.

        Returns:
            The innermost frame of a repository file on its stack, or None.
        """
        while frame is not None and not self.repository(frame.f_code.co_filename):
            frame = frame.f_back
        return frame

    def location(self, frame: FrameType | None) -> str:
        """
        Args:
            frame: the innermost frame of an event.

        Returns:
            The repository-relative file and line of the innermost repository
            frame on its stack, as a report shows where an event came from.
        """
        found = self.innermost(frame)
        if found is None:
            return "no repository frame"
        return f"{self.relative(os.path.normpath(found.f_code.co_filename))}:{found.f_lineno}"
