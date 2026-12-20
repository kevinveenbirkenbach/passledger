from __future__ import annotations

import functools
import hashlib
import os
import stat
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

REGULAR = "100644"
EXECUTABLE = "100755"
LINK = "120000"
GITLINK = "160000"
UNBORN = "unborn"
SYMLINK_DEPTH = 40
HASH_BATCH = 500
HASH_BYTES = 65536
CONFIG_ENVIRONMENT = frozenset({"GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT"})
READING_ENVIRONMENT = frozenset(
    {"GIT_ATTR_SOURCE", "GIT_LITERAL_PATHSPECS", "GIT_GLOB_PATHSPECS", "GIT_NOGLOB_PATHSPECS", "GIT_ICASE_PATHSPECS"}
)


def _git(root: Path, *args: str) -> str:
    return os.fsdecode(subprocess.run(["git", *args], cwd=root, capture_output=True, check=True, env=environment(root)).stdout)


def environment(root: Path) -> dict[str, str]:
    """
    Args:
        root: the repository root.

    Returns:
        The process environment without the repository-local variables
        `git rev-parse --local-env-vars` lists, such as the `GIT_DIR` and
        `GIT_INDEX_FILE` a git hook passes on, and without `GIT_ATTR_SOURCE`
        and the `GIT_*_PATHSPECS` variables, which change how git converts
        a blob or reads a path, but with the configuration `git -c` and
        `GIT_CONFIG_COUNT` pass, as git keeps it when it enters another
        repository.
    """
    local = _local_names(root) | READING_ENVIRONMENT
    return {key: value for key, value in os.environ.items() if key not in local}


@functools.cache
def _local_names(root: Path) -> frozenset[str]:
    names = subprocess.run(["git", "rev-parse", "--local-env-vars"], cwd=root, capture_output=True, check=True).stdout
    return frozenset(os.fsdecode(names).split()) - CONFIG_ENVIRONMENT


def _z(output: str) -> list[str]:
    return [item for item in output.split("\0") if item]


def ignored(root: Path, path: str) -> bool:
    """
    Args:
        root: the repository root.
        path: a repository-relative path.

    Returns:
        Whether git ignores it; a tracked path never counts as ignored.
    """
    try:
        _git(root, "check-ignore", "-q", "--", f"./{path}")
    except subprocess.CalledProcessError:
        return False
    return True


def ignored_paths(root: Path, paths: set[str]) -> set[str]:
    """
    Args:
        root: the repository root.
        paths: repository-relative paths.

    Returns:
        Those git ignores, asked in one call; a tracked path never counts as
        ignored, and a path is never read as a pathspec. When git refuses the
        call, for example for a path inside a submodule or beyond a symbolic
        link, each path is asked alone and a refused one counts as not ignored.
    """
    if not paths:
        return set()
    listed = "".join(f"./{path}\0" for path in sorted(paths))
    done = subprocess.run(
        ["git", "check-ignore", "--stdin", "-z"], cwd=root, input=os.fsencode(listed), capture_output=True, env=environment(root)
    )
    if done.returncode <= 1:
        return {path.removeprefix("./") for path in _z(os.fsdecode(done.stdout))}
    if len(paths) == 1:
        return set()
    return set().union(*(ignored_paths(root, {path}) for path in paths))


def toplevel(start: Path) -> Path:
    return Path(_git(start, "rev-parse", "--show-toplevel").removesuffix("\n"))


def worktree_blobs(root: Path) -> dict[str, str]:
    """
    Args:
        root: the repository root.

    Returns:
        Path to `<mode>:<id>` of every tracked and untracked, not ignored
        file as it is on disk, so a changed executable bit changes it too,
        but no untracked file in a `__pycache__` directory, the cache Python
        writes and checks against its source on every import:
        the index answers for unchanged files, `git hash-object` hashes the
        modified and untracked rest and every file flagged skip-worktree or
        assume-unchanged, whose changes git does not report; a changed path
        that is neither a file nor a link on disk is dropped; a modified
        or untracked symbolic link is identified by the SHA-256 of the text
        it points to; a checked-out submodule counts by the commit its
        HEAD names, whatever the index records, and so does a git
        repository nested untracked in the working tree, which git lists
        as one directory and never as its files; one without a commit
        counts as `unborn`; every git call runs without the repository-local
        variables `git rev-parse --local-env-vars` lists, such as the
        `GIT_INDEX_FILE` and `GIT_DIR` a git hook passes on, so the
        repository is always the one at `root`, and a nested HEAD is never
        read from a repository above it, since git reads it with `GIT_DIR`
        set to its `.git`; unborn means HEAD names a branch that does not
        exist; any other HEAD git fails to read raises CalledProcessError
        whose stderr names the nested repository and git's reason.
    """
    blobs = {}
    for entry in _z(_git(root, "ls-files", "-s", "-z")):
        meta, path = entry.split("\t", 1)
        mode, blob, _ = meta.split()
        blobs[path] = f"{mode}:{blob}"
    heads = _submodule_heads(root, blobs)
    untracked = {path for path in _z(_git(root, "ls-files", "-o", "--exclude-standard", "-z")) if "__pycache__" not in path.split("/")}
    changed = sorted(set(_z(_git(root, "-c", "core.filemode=true", "ls-files", "-m", "-z"))) | untracked | _flagged(root))
    found = _on_disk(root, changed)
    for path in {*_z(_git(root, "ls-files", "-d", "-z")), *(set(changed) - found.keys())}:
        blobs.pop(path, None)
    return blobs | found | heads | _heads(root, [path.rstrip("/") for path in untracked if path.endswith("/")])


def _submodule_heads(root: Path, blobs: dict[str, str]) -> dict[str, str]:
    return _heads(root, [path for path, entry in blobs.items() if entry.startswith(f"{GITLINK}:") and (root / path / ".git").exists()])


def _heads(root: Path, repositories: list[str]) -> dict[str, str]:
    own = environment(root)
    return {path: f"{GITLINK}:{_head(root / path, own)}" for path in repositories}


def _head(repository: Path, env: dict[str, str]) -> str:
    own = {**env, "GIT_DIR": os.fspath(repository / ".git")}
    commit = _quiet(repository, own, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")
    if commit.returncode == 0:
        return os.fsdecode(commit.stdout).strip()
    branch = _quiet(repository, own, "symbolic-ref", "-q", "HEAD")
    name = os.fsdecode(branch.stdout).strip()
    if branch.returncode == 0 and _quiet(repository, own, "show-ref", "--exists", name).returncode == 2:
        return UNBORN
    failed = _quiet(repository, own, "rev-parse", "--verify", "HEAD^{commit}")
    reason = f"{os.fspath(repository)}: {os.fsdecode(failed.stderr).strip()}"
    raise subprocess.CalledProcessError(commit.returncode, failed.args, failed.stdout, reason)


def _quiet(repository: Path, env: dict[str, str], *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(["git", *args], cwd=repository, capture_output=True, env=env)


def _flagged(root: Path) -> set[str]:
    return {entry[2:] for entry in _z(_git(root, "ls-files", "-v", "-z")) if entry[0] == "S" or entry[0].islower()}


def _on_disk(root: Path, paths: list[str]) -> dict[str, str]:
    links = {path for path in paths if (root / path).is_symlink()}
    found = {path: f"{LINK}:{hashlib.sha256(os.fsencode(os.readlink(root / path))).hexdigest()}" for path in links}
    files = [path for path in paths if path not in links and (root / path).is_file()]
    found.update({path: f"{_mode(root / path)}:{blob}" for path, blob in zip(files, _hashes(root, files), strict=True)})
    return found


def _hashes(root: Path, files: list[str]) -> list[str]:
    return [blob for batch in batches(files) for blob in _git(root, "hash-object", "--", *batch).split()]


def batches(files: list[str]) -> Iterator[list[str]]:
    """
    Args:
        files: repository-relative paths.

    Returns:
        The paths in order, in batches of at most `HASH_BATCH` paths whose
        encoded names take at most `HASH_BYTES` bytes, a longer single name
        alone, so one command line stays far below the kernel's limit.
    """
    batch: list[str] = []
    size = 0
    for path in files:
        length = len(os.fsencode(path)) + 1
        if batch and (len(batch) == HASH_BATCH or size + length > HASH_BYTES):
            yield batch
            batch, size = [], 0
        batch.append(path)
        size += length
    if batch:
        yield batch


def _mode(path: Path) -> str:
    return EXECUTABLE if path.stat().st_mode & stat.S_IXUSR else REGULAR


def worktree_links(root: Path, blobs: dict[str, str]) -> dict[str, str]:
    """
    Args:
        root: the repository root.
        blobs: path to blob id, as worktree_blobs returns it.

    Returns:
        Path to the text of every symbolic link among them on disk.
    """
    return {path: os.readlink(root / path) for path in blobs if (root / path).is_symlink()}


def commit_links(root: Path, sha: str) -> dict[str, str]:
    """
    Args:
        root: the repository root.
        sha: a commit id.

    Returns:
        Path to the text of every symbolic link at that commit.
    """
    links = {}
    for entry in _z(_git(root, "ls-tree", "-r", "-z", sha)):
        meta, path = entry.split("\t", 1)
        mode, _, blob = meta.split()
        if mode == LINK:
            links[path] = _git(root, "cat-file", "blob", blob)
    return links


def rev(root: Path, ref: str) -> str | None:
    try:
        return _git(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}").strip()
    except subprocess.CalledProcessError:
        return None


def commit_blobs(root: Path, sha: str) -> dict[str, str]:
    """
    Args:
        root: the repository root.
        sha: a commit id.

    Returns:
        Path to `<mode>:<blob id>` of every file at that commit.
    """
    blobs = {}
    for entry in _z(_git(root, "ls-tree", "-r", "-z", sha)):
        meta, path = entry.split("\t", 1)
        mode, _, blob = meta.split()
        blobs[path] = f"{mode}:{blob}"
    return blobs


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
                hops += hop
                pending[:0] = back
            elif part == ".." and done:
                done.pop()
            elif part == "..":
                outside = list(self._real.parts[1:-1])
            elif (here := "/".join([*done, part])) in self.links:
                passed.append(here)
                pending[:0] = _parts(self.links[here])
                done, outside = self._rooted(here, done, outside)
            elif (target := self._untracked_link(here)) is not None:
                hops += 1
                pending[:0] = _parts(target)
                done, outside = ([], []) if target.startswith("/") else (done, outside)
            else:
                done.append(part)
        return _reached(done, outside, len(passed) + hops), tuple(passed)

    def _is_dir(self, done: list[str], outside: list[str] | None) -> bool:
        if outside is None:
            return "/".join(done) in self._dirs or (self.disk and os.path.isdir(self.root.joinpath(*done)))
        return os.path.isdir(PurePosixPath("/", *outside))

    def _untracked_link(self, path: str) -> str | None:
        if not self.disk or path in self.blobs or path in self._dirs:
            return None
        try:
            return os.readlink(self.root / path)
        except OSError:
            return None

    def _rooted(self, link: str, done: list[str], outside: list[str] | None) -> tuple[list[str], list[str] | None]:
        return ([], []) if self.links[link].startswith("/") else (done, outside)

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
