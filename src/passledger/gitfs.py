from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path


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


def through_links(root: Path, blobs: dict[str, str]) -> dict[str, str]:
    """
    Args:
        root: the repository root.
        blobs: path to blob id, as worktree_blobs or commit_blobs return it.

    Returns:
        The blobs plus every file reached through a symbolic link to a
        directory inside the repository, under the link's path, with the
        link's and the target file's blob ids joined as its id.
    """
    top = root.resolve()
    reached = {}
    for path, link_blob in blobs.items():
        link = root / path
        if not (link.is_symlink() and link.is_dir()):
            continue
        try:
            prefix = link.resolve().relative_to(top).as_posix() + "/"
        except ValueError:
            continue
        for other, blob in blobs.items():
            if other.startswith(prefix):
                reached[f"{path}/{other.removeprefix(prefix)}"] = f"{link_blob}:{blob}"
    return blobs | reached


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
