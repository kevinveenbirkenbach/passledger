from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import NamedTuple

SYMLINK_DEPTH = 40


def _parts(path: str) -> list[str]:
    return [part for part in path.split("/") if part not in ("", ".")]


class Position(NamedTuple):
    """
    Args:
        done: the components of the path reached inside the tree.
        outside: those of the path reached outside the repository; None inside.
        passed: the links of the tree passed on the way.
        hops: how many other links were passed; beyond `SYMLINK_DEPTH` once a
            `..` after no directory stopped the walk.
    """

    done: list[str]
    outside: list[str] | None
    passed: tuple[str, ...]
    hops: int

    def stopped(self) -> bool:
        return len(self.passed) + self.hops > SYMLINK_DEPTH

    def reached(self) -> str | None:
        return None if self.stopped() or self.outside is not None else "/".join(self.done)


START = Position([], None, (), 0)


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
    _positions: dict[str, Position] = field(default_factory=dict, init=False, repr=False, compare=False)
    _linked: dict[str, bool] = field(default_factory=dict, init=False, repr=False, compare=False)
    _bare: dict[str, bool] = field(default_factory=dict, init=False, repr=False, compare=False)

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
            kernel stops there. Each path, and the way to the directory
            holding it, resolves once until `forget_disk`, so the filesystem
            counts as it was at the first call.
        """
        if path not in self._resolved:
            self._resolved[path] = self._follow(path)
        return self._resolved[path]

    def _follow(self, path: str) -> tuple[str | None, tuple[str, ...]]:
        directory, _, name = path.rpartition("/")
        if directory not in self._positions:
            self._positions[directory] = self._advance(START, _parts(directory))
        position = self._advance(self._positions[directory], _parts(name))
        return position.reached(), position.passed

    def _advance(self, position: Position, pending: list[str]) -> Position:
        while pending and not position.stopped():
            part = pending.pop(0)
            if part == ".." and not self._is_dir(position.done, position.outside):
                return position._replace(hops=SYMLINK_DEPTH + 1)
            position, back = self._step(position, part)
            pending[:0] = back
        return position

    def _step(self, position: Position, part: str) -> tuple[Position, list[str]]:
        if position.outside is not None:
            outside, back, hop = self._outside(position.outside, part)
            return position._replace(outside=outside, hops=position.hops + hop), back
        return self._inside(position, part)

    def _inside(self, position: Position, part: str) -> tuple[Position, list[str]]:
        done, _, passed, hops = position
        if part == "..":
            return Position(done[:-1], None if done else list(self._real.parts[1:-1]), passed, hops), []
        here = "/".join([*done, part])
        if here in self.links:
            passed, target = (*passed, here), self.links[here]
        elif (untracked := self._untracked_link(here)) is not None:
            hops, target = hops + 1, untracked
        else:
            return Position([*done, part], None, passed, hops), []
        rooted = target.startswith("/")
        return Position([] if rooted else done, [] if rooted else None, passed, hops), _parts(target)

    def _is_dir(self, done: list[str], outside: list[str] | None) -> bool:
        if outside is None:
            return "/".join(done) in self._dirs or (self.disk and os.path.isdir(self.root.joinpath(*done)))
        return os.path.isdir(PurePosixPath("/", *outside))

    def _untracked_link(self, path: str) -> str | None:
        if not self.disk or path in self.blobs or path in self._dirs or not self._may_hold_link(path.rpartition("/")[0]):
            return None
        try:
            return os.readlink(self.root / path)
        except (OSError, ValueError):
            return None

    def _may_hold_link(self, directory: str) -> bool:
        if directory not in self._linked:
            try:
                with os.scandir(self.root / directory) as entries:
                    self._linked[directory] = any(entry.is_symlink() for entry in entries)
            except (FileNotFoundError, NotADirectoryError, ValueError):
                self._linked[directory] = False
            except OSError:
                self._linked[directory] = True
        return self._linked[directory]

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

    def bare(self, directory: str) -> bool:
        """
        Args:
            directory: a repository-relative path that passes no link, as
                `resolve` returns it.

        Returns:
            Whether the tree holds no path beneath it and, for a tree on
            disk, nothing exists there, judged once until `forget_disk`.
        """
        if directory not in self._bare:
            on_disk = self.disk and os.path.lexists(self.root / directory)
            self._bare[directory] = directory not in self._dirs and not on_disk
        return self._bare[directory]

    def gone(self, directory: str) -> bool:
        """
        Args:
            directory: a repository-relative path, possibly passing links.

        Returns:
            Whether it leads to a place in the repository that is `bare`.
        """
        real, _ = self.resolve(directory)
        return real is not None and self.bare(real)

    def forget_disk(self) -> None:
        self._resolved.clear()
        self._positions.clear()
        self._linked.clear()
        self._bare.clear()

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
