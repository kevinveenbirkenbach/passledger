from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

SYMLINK_DEPTH = 40


def _parts(path: str) -> list[str]:
    return [part for part in path.split("/") if part not in ("", ".")]


def _reached(done: list[str], outside: list[str] | None, links: int) -> str | None:
    return "/".join(done) if outside is None and links <= SYMLINK_DEPTH else None


@dataclass
class Tree:
    """
    Args:
        blobs: path to id of every file and symbolic link of one tree, as git stores them.
        links: path to link text of the symbolic links among them.
        root: the repository root on disk, where a path that an absolute link
            or a `..` above the root takes outside may come back into the tree.
        disk: whether the tree is the working tree on disk, so a directory
            on disk that holds no tree file still counts as a directory.
    """

    blobs: dict[str, str]
    links: dict[str, str]
    root: Path
    disk: bool
    _dirs: dict[str, list[str]] = field(default_factory=dict, init=False, repr=False)
    _real: PurePosixPath = field(default_factory=PurePosixPath, init=False, repr=False)
    _resolved: dict[str, tuple[str | None, tuple[str, ...]]] = field(default_factory=dict, init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        self._real = PurePosixPath(os.path.realpath(self.root))
        for path in self.blobs:
            parts = path.split("/")
            for depth in range(len(parts)):
                self._dirs.setdefault("/".join(parts[:depth]), []).append(path)

    def resolve(self, path: str) -> tuple[str | None, tuple[str, ...]]:
        """
        Args:
            path: a repository-relative path.

        Returns:
            The path the kernel reaches inside this tree, the empty string for
            its root, resolving every symbolic link component by component
            from the tree's own link texts, and the links passed on the way;
            for a tree on disk, a link on disk the tree does not hold, such as
            a git-ignored one, is followed too, without counting as passed.
            Outside the repository, where an absolute link or a `..` above
            the root leads, each step follows the filesystem's link there,
            one component at a time, and the path comes back into the tree
            where a step lands inside the root's real path; from there the
            tree's own link texts count again. The path is None when it ends
            outside the repository, passes more than 40 links, outside ones
            included, or meets a `..` after a component that is no directory,
            neither in the tree nor, for a tree on disk, on disk, as the
            kernel stops there. Each path resolves once per Tree, so the
            filesystem counts as it was at the first call.
        """
        if path not in self._resolved:
            self._resolved[path] = self._follow(path)
        return self._resolved[path]

    def _follow(self, path: str) -> tuple[str | None, tuple[str, ...]]:
        pending = _parts(path)
        done: list[str] = []
        passed: list[str] = []
        outside: list[str] | None = None
        hops = 0
        while pending and len(passed) + hops <= SYMLINK_DEPTH:
            part = pending.pop(0)
            if part == ".." and not self._is_dir(done, outside):
                return None, tuple(passed)
            if outside is not None:
                outside, back, hop = self._outside(outside, part)
            else:
                done, outside, back, hop = self._inside(done, part, passed)
            hops += hop
            pending[:0] = back
        return _reached(done, outside, len(passed) + hops), tuple(passed)

    def _inside(
        self, done: list[str], part: str, passed: list[str]
    ) -> tuple[list[str], list[str] | None, list[str], int]:
        if part == "..":
            return (done[:-1], None, [], 0) if done else (done, list(self._real.parts[1:-1]), [], 0)
        here = "/".join([*done, part])
        if here in self.links:
            passed.append(here)
            target, hop = self.links[here], 0
        elif (untracked := self._untracked_link(here)) is not None:
            target, hop = untracked, 1
        else:
            return [*done, part], None, [], 0
        rooted = target.startswith("/")
        return ([] if rooted else done), ([] if rooted else None), _parts(target), hop

    def _is_dir(self, done: list[str], outside: list[str] | None) -> bool:
        if outside is None:
            return "/".join(done) in self._dirs or (self.disk and os.path.isdir(self.root.joinpath(*done)))
        return os.path.isdir(PurePosixPath("/", *outside))

    def _untracked_link(self, path: str) -> str | None:
        if not self.disk or path in self.blobs or path in self._dirs:
            return None
        try:
            return os.readlink(self.root / path)
        except (OSError, ValueError):
            return None

    def _outside(self, position: list[str], part: str) -> tuple[list[str] | None, list[str], int]:
        if part == "..":
            return position[:-1], [], 0
        step = PurePosixPath("/", *position, part)
        if step.is_relative_to(self._real):
            return None, list(step.relative_to(self._real).parts), 0
        if not os.path.islink(step):
            return [*position, part], [], 0
        target = os.readlink(step)
        return ([] if target.startswith("/") else position), _parts(target), 1

    def is_file(self, path: str) -> bool:
        """
        Args:
            path: a repository-relative path.

        Returns:
            Whether it reaches a file of this tree.
        """
        real, _ = self.resolve(path)
        return real in self.blobs

    def beneath(self, path: str) -> list[str]:
        """
        Args:
            path: a repository-relative directory, possibly reached through links.

        Returns:
            The tree paths beneath the directory it reaches, relative to it.
        """
        real, _ = self.resolve(path)
        if real is None:
            return []
        return [child.removeprefix(real).removeprefix("/") for child in self._dirs.get(real, [])]

    def inputs(self, paths: set[str]) -> set[str]:
        """
        Args:
            paths: repository-relative paths, possibly reached through links.

        Returns:
            Every tree path that decides what they hold: the links passed and
            the file reached, or every file beneath a directory reached, each
            followed through its own links; every tree path at most once.
        """
        found: set[str] = set()
        stack = list(paths)
        while stack:
            real, passed = self.resolve(stack.pop())
            fresh = [path for path in (*passed, real) if path is not None and path not in found]
            found.update(fresh)
            if real in fresh and real not in self.blobs:
                stack.extend(self._dirs.get(real, []))
        return {path for path in found if path in self.blobs}
