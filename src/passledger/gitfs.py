from __future__ import annotations

import contextlib
import functools
import hashlib
import os
import re
import stat
import subprocess
from collections.abc import Iterator, Set
from pathlib import Path, PurePosixPath

REGULAR = "100644"
EXECUTABLE = "100755"
LINK = "120000"
GITLINK = "160000"
UNBORN = "unborn"
ABSENT = "absent"
POINTER = "pointer"
SUFFIX = re.compile(r"[~^:]|@\{")
LFS_FILES = ":(attr:filter=lfs)"
LFS_HEADER = b"version https://git-lfs.github.com/spec/"
HASH_BATCH = 500
HASH_BYTES = 65536
CONFIG_ENVIRONMENT = frozenset({"GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT"})
READING_ENVIRONMENT = frozenset(
    {"GIT_ATTR_SOURCE", "GIT_LITERAL_PATHSPECS", "GIT_GLOB_PATHSPECS", "GIT_NOGLOB_PATHSPECS", "GIT_ICASE_PATHSPECS"}
)


def _git(root: Path, *args: str) -> str:
    try:
        return os.fsdecode(subprocess.run(["git", *args], cwd=root, capture_output=True, check=True, env=environment(root)).stdout)
    except subprocess.CalledProcessError as exc:
        exc.add_note(os.fsdecode(exc.stderr).strip())
        raise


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


def stores_link(root: Path, link: Path) -> bool:
    """
    Args:
        root: the repository root.
        link: the absolute path of a link inside it, without `..` and
            reached through no other link.

    Returns:
        Whether git stores this link, under whatever spelling the filesystem
        finds it by. Every folder above it with a `.git`, up to the root, is
        asked: git never stores a `.git`, so a stored folder that only looks
        like a repository is not.
    """
    own, found = environment(root), os.lstat(link)
    for folder in link.parents:
        if (folder / ".git").exists() and any(_is_at(folder / path, found) for path in _stored_links(folder, own)):
            return True
        if folder.samefile(root):
            break
    return False


def stores_file(root: Path, paths: list[str]) -> bool:
    """
    Args:
        root: the repository root.
        paths: repository-relative paths, whether something is there or not.

    Returns:
        Whether git stores a file that is at one of them, under whatever
        spelling the filesystem finds it by.
    """
    found = []
    for path in paths:
        with contextlib.suppress(OSError):
            found.append(os.lstat(root / path))
    return bool(found) and any(_is_at(root / path, one) for path in _index(root) for one in found)


def _stored_links(repository: Path, env: dict[str, str]) -> list[str]:
    own = {**env, "GIT_DIR": os.fspath(repository / ".git")}
    listed = _quiet(repository, own, "-c", "core.fsmonitor=false", "ls-files", "-s", "-z")
    if listed.returncode != 0:
        raise _unreadable(repository, listed)
    entries = (entry.split("\t", 1) for entry in _z(os.fsdecode(listed.stdout)))
    return [path for meta, path in entries if meta.startswith(LINK)]


def _is_at(path: Path, found: os.stat_result) -> bool:
    try:
        return os.path.samestat(os.lstat(path), found)
    except OSError:
        return False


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
        HEAD names, whatever the index records, and by every submodule
        inside it that is not at the commit that HEAD records, and so does a git
        repository nested untracked in the working tree, which git lists
        as one directory and never as its files; one without a commit
        counts as `unborn`, and a submodule that is not checked out, whose
        directory holds none of its files, by the commit the index records
        and `absent`, so it never equals the checked-out one; a Git LFS file
        that is on disk only as its pointer, whose blob is the one of the
        whole file, counts as `pointer`; every git call runs without the repository-local
        variables `git rev-parse --local-env-vars` lists, such as the
        `GIT_INDEX_FILE` and `GIT_DIR` a git hook passes on, so the
        repository is always the one at `root`, and a nested HEAD is never
        read from a repository above it, since git reads it with `GIT_DIR`
        set to its `.git`, and never fetches an object it misses; unborn means HEAD names a branch that does not
        exist; any other HEAD git fails to read raises CalledProcessError
        whose stderr names the nested repository and git's reason.
    """
    blobs = _index(root)
    heads = _submodule_heads(root, blobs)
    blobs |= {path: f"{entry}:{ABSENT}" for path, entry in blobs.items() if entry.startswith(f"{GITLINK}:") and path not in heads}
    untracked = {path for path in _z(_git(root, "ls-files", "-o", "--exclude-standard", "-z")) if "__pycache__" not in path.split("/")}
    changed = sorted(set(_z(_git(root, "-c", "core.filemode=true", "ls-files", "-d", "-m", "-z"))) | untracked | _flagged(root))
    found = _on_disk(root, changed)
    for path in set(changed) - found.keys():
        blobs.pop(path, None)
    blobs |= found | heads | _heads(root, [path.rstrip("/") for path in untracked if path.endswith("/")])
    return blobs | {path: f"{blobs[path]}:{POINTER}" for path in _pointers(root) & blobs.keys()}


def _pointers(root: Path) -> set[str]:
    return {path for path in _z(_git(root, "ls-files", "-z", "--", LFS_FILES)) if _is_pointer(root / path)}


def _is_pointer(path: Path) -> bool:
    if path.is_symlink() or not path.is_file():
        return False
    try:
        with open(path, "rb") as file:
            return file.read(len(LFS_HEADER)) == LFS_HEADER
    except OSError:
        return False


def _index(root: Path) -> dict[str, str]:
    blobs = {}
    for entry in _z(_git(root, "ls-files", "-s", "-z")):
        meta, path = entry.split("\t", 1)
        mode, blob, _ = meta.split()
        blobs[path] = f"{mode}:{blob}"
    return blobs


def _submodule_heads(root: Path, blobs: dict[str, str]) -> dict[str, str]:
    return _heads(root, [path for path, entry in blobs.items() if entry.startswith(f"{GITLINK}:") and (root / path / ".git").exists()])


def _heads(root: Path, repositories: list[str]) -> dict[str, str]:
    own = environment(root)
    return {path: f"{GITLINK}:{_checked_out(root / path, own)}" for path in repositories}


def _checked_out(repository: Path, env: dict[str, str]) -> str:
    head = _head(repository, env)
    return head if head == UNBORN else head + _strayed(repository, env)


def _strayed(repository: Path, env: dict[str, str]) -> str:
    """
    Args:
        repository: a checked-out submodule or nested repository.
        env: the environment `environment` returns.

    Returns:
        Every submodule inside it, at any depth, that is not at the commit
        its HEAD records, as text to follow that HEAD: empty when all are;
        one whose path passes a link, or lies beneath another one its HEAD
        records, counts as not checked out.
    """
    own = {**env, "GIT_DIR": os.fspath(repository / ".git")}
    listed = _quiet(repository, own, "ls-tree", "-r", "-z", "HEAD")
    if listed.returncode != 0:
        raise _unreadable(repository, listed)
    entries = (entry.split("\t", 1) for entry in _z(os.fsdecode(listed.stdout)))
    recorded = {path: f"{GITLINK}:{meta.split()[2]}" for meta, path in entries if meta.startswith(GITLINK)}
    placed = {path: recorded[path] for path in _placed(repository, recorded.keys())}
    found = dict.fromkeys(recorded, ABSENT) | _submodule_heads(repository, placed)
    return "".join(f":{path}={found[path]}" for path, entry in recorded.items() if found[path] != entry)


def _placed(repository: Path, recorded: Set[str]) -> list[str]:
    real = Path(os.path.realpath(repository))
    direct = [path for path in recorded if recorded.isdisjoint(map(str, PurePosixPath(path).parents))]
    return [path for path in direct if os.path.realpath(real / path) == f"{real}/{path}".replace("/", os.sep)]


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
    raise _unreadable(repository, failed)


def _unreadable(repository: Path, failed: subprocess.CompletedProcess[bytes]) -> subprocess.CalledProcessError:
    reason = f"{os.fspath(repository)}: {os.fsdecode(failed.stderr).strip()}"
    return subprocess.CalledProcessError(failed.returncode, failed.args, failed.stdout, reason)


def _quiet(repository: Path, env: dict[str, str], *args: str) -> subprocess.CompletedProcess[bytes]:
    own = {**env, "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": ""}
    return subprocess.run(["git", *args], cwd=repository, capture_output=True, env=own)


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
    base = os.fspath(root)
    return {path: os.readlink(file) for path in blobs if _is_link(file := os.path.join(base, path))}


def _is_link(file: str) -> bool:
    try:
        return stat.S_ISLNK(os.lstat(file).st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return False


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
    """
    Args:
        root: the repository root.
        ref: a revision, such as a branch or a commit id.

    Returns:
        The id of the commit it names, or None when it names none or when
        several refs carry its name.
    """
    name = SUFFIX.split(ref, maxsplit=1)[0]
    names = {f"refs/{name}", f"refs/tags/{name}", f"refs/heads/{name}", f"refs/remotes/{name}", f"refs/remotes/{name}/HEAD"}
    if len(names.intersection(_git(root, "for-each-ref", "--format=%(refname)", *sorted(names)).splitlines())) > 1:
        return None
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
