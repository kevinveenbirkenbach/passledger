from __future__ import annotations

import hashlib
import os
import posixpath
import subprocess
from pathlib import Path

SYMLINK_DEPTH = 40


def _git(root: Path, *args: str, stdin: str | None = None) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=root,
        input=stdin,
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def _z(output: str) -> list[str]:
    return [item for item in output.split("\0") if item]


def toplevel(start: Path) -> Path:
    return Path(_git(start, "rev-parse", "--show-toplevel").strip())


def worktree_blobs(root: Path) -> dict[str, str]:
    """
    Args:
        root: the repository root.

    Returns:
        Path to git blob id of every tracked and untracked, not ignored file
        as it is on disk: the index answers for unchanged files, `git
        hash-object` hashes the modified and untracked rest, and a modified
        or untracked symbolic link is identified by the text it points to.
    """
    blobs = {}
    for entry in _z(_git(root, "ls-files", "-s", "-z")):
        meta, path = entry.split("\t", 1)
        blobs[path] = meta.split()[1]
    for path in _z(_git(root, "ls-files", "-d", "-z")):
        blobs.pop(path, None)
    changed = sorted(
        set(_z(_git(root, "ls-files", "-m", "-z")))
        | set(_z(_git(root, "ls-files", "-o", "--exclude-standard", "-z")))
    )
    links = {path for path in changed if (root / path).is_symlink()}
    blobs.update({path: "link:" + hashlib.sha256(os.fsencode(os.readlink(root / path))).hexdigest() for path in links})
    changed = [path for path in changed if path not in links and (root / path).is_file()]
    if changed:
        hashes = _git(root, "hash-object", "--stdin-paths", stdin="\n".join(changed) + "\n").split()
        blobs.update(zip(changed, hashes, strict=True))
    return blobs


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
        if mode == "120000":
            links[path] = _git(root, "cat-file", "blob", blob)
    return links


def link_target(path: str, text: str) -> str | None:
    """
    Args:
        path: a repository-relative symbolic link.
        text: the path it points to.

    Returns:
        The repository-relative path it resolves to without following other
        links, or None when it points outside the repository or is absolute.
    """
    target = posixpath.normpath(posixpath.join(posixpath.dirname(path), text))
    if posixpath.isabs(text) or target == ".." or target.startswith("../"):
        return None
    return target


def through_links(blobs: dict[str, str], links: dict[str, str]) -> dict[str, str]:
    """
    Args:
        blobs: path to blob id of one tree.
        links: path to link text of the symbolic links of the same tree.

    Returns:
        The blobs plus every file reached through symbolic links to
        directories inside the repository, also through links inside their
        targets up to Python's own symlink depth of 40, under the path that
        reaches it, with the blob ids along the
        way joined as its id. Links resolve from the tree's own link texts,
        never from the working tree on disk; a link to the repository root or
        to one of its own parent directories reaches nothing.
    """
    files = dict(blobs)
    for _ in range(SYMLINK_DEPTH):
        reached = {}
        for path, text in links.items():
            if path in files:
                reached |= _beneath(path, link_target(path, text), files)
        if not reached:
            break
        files.update(reached)
    return files


def _beneath(path: str, target: str | None, files: dict[str, str]) -> dict[str, str]:
    if target is None or target == "." or path.startswith(f"{target}/"):
        return {}
    prefix = f"{target}/"
    return {
        name: f"{files[path]}:{blob}"
        for other, blob in files.items()
        if other.startswith(prefix) and (name := f"{path}/{other.removeprefix(prefix)}") not in files
    }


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
        Path to blob id of every file at that commit.
    """
    blobs = {}
    for entry in _z(_git(root, "ls-tree", "-r", "-z", sha)):
        meta, path = entry.split("\t", 1)
        blobs[path] = meta.split()[2]
    return blobs
