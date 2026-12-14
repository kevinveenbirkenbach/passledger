from __future__ import annotations

import posixpath
import re
import secrets
from collections.abc import Iterable
from pathlib import PurePosixPath

from passledger.fingerprint import Inputs, Needs
from passledger.gitfs import ignored_paths
from passledger.observe.run import Recording
from passledger.patterns import REASON, matcher

Requirement = tuple[str, bool]
EVERYTHING: Requirement = ("", True)
READS = frozenset({"list", "read"})
SURROGATES = re.compile(r"[\ud800-\udfff]")
SPECIAL = re.compile(r"[*?\s\ud800-\udfff]")
PROBE = secrets.token_hex(16)


class Proposer:
    """
    Args:
        inputs: the inputs of the working tree the recordings ran in.
        recordings: the recordings to propose for; the paths among them that
            the tree lacks are asked of git once, so a git-ignored one drops.
    """

    def __init__(self, inputs: Inputs, recordings: Iterable[Recording]) -> None:
        self.inputs = inputs
        self.tree = inputs.tree
        globals_ = inputs.config.global_inputs
        self._global = [matcher(value) for value in globals_]
        self._global_trees = [value[:-3] for value in globals_ if value.endswith("/**") and not _special(value[:-3])]
        kinds = (self._kind(path) for recording in recordings for path in recording.accesses)
        missing = {real for kind, real, _ in kinds if kind == "missing"}
        self.ignored = ignored_paths(inputs.config.root, missing)

    def _kind(self, path: str) -> tuple[str, str, tuple[str, ...]]:
        real, passed = self.tree.resolve(path) if path else ("", ())
        if real == "":
            return "root", "", passed
        if real in self.tree.blobs:
            return "file", real, passed
        if real is not None and self.tree.beneath(real):
            return "dir", real, passed
        if real is None and not passed:
            return *self._unresolved(path), passed
        return "missing", self._located(path) if passed else real, passed

    def _unresolved(self, path: str) -> tuple[str, str]:
        lexical = posixpath.normpath(path)
        if lexical == ".." or lexical.startswith("../"):
            return "outside", lexical
        return "missing", self._located(path)

    def _located(self, path: str) -> str:
        head, tail = path, []
        while head:
            tail.insert(0, PurePosixPath(head).name)
            head = _parent(head)
            real = self.tree.resolve(head)[0] if head else ""
            if real == "" or (real is not None and self.tree.beneath(real)):
                return "/".join([real, *tail]) if real else "/".join(tail)
        return path

    def _counts(self, path: str, own: set[str]) -> bool:
        if path in own or PurePosixPath(path).name == "conftest.py":
            return False
        return not any(pattern.search(path) for pattern in self._global)

    def _global_tree(self, directory: str) -> bool:
        return any(directory == base or directory.startswith(f"{base}/") for base in self._global_trees)

    def requirements(self, accesses: dict[str, tuple[str, ...]], own: set[str]) -> set[Requirement]:
        """
        Args:
            accesses: repository-relative path to the kinds of access a recording saw.
            own: the test file's own inputs, its static import closure included.

        Returns:
            What the test file reads beyond its own and the global inputs, as
            (path, tree) pairs: a file it opened or stat'ed, with every link
            on the way, every file beneath a directory it listed, beneath the
            parent of a path it found missing, or beneath a directory it
            stat'ed without reading anything below it; `("", True)` means
            every file. A missing directory widens to its nearest ancestor
            holding a file, so every covers value matches a file. Writes,
            `.git`, conftests, git-ignored paths and a path whose `..` leaves
            the repository without passing a link never count.
        """
        found: set[Requirement] = set()
        stated: list[str] = []
        for path, kinds in accesses.items():
            seen = set(kinds) - {"write"}
            if seen and path != ".git" and not path.startswith(".git/"):
                needed, directory = self._needed(path, seen, own)
                found |= needed
                stated += [directory] if directory is not None else []
        anchors = own | {path for path, _ in found}
        return found | {(directory, True) for directory in stated if not self._anchored(directory, anchors)}

    def reasons(self, accesses: dict[str, tuple[str, ...]]) -> dict[str, list[str]]:
        """
        Args:
            accesses: repository-relative path to the kinds of access a recording saw.

        Returns:
            Why no proposal can hold the recording: `unresolvable` with every
            path it reads whose `..` follows a component that is no
            directory, since a link placed there later would send the `..`
            beside its target, where no fingerprint follows; empty otherwise.
        """
        found = sorted(path for path, kinds in accesses.items() if set(kinds) - {"write"} and self._dangling(path))
        return {"unresolvable": found} if found else {}

    def _dangling(self, path: str) -> bool:
        parts = PurePosixPath(path).parts
        return any(self._stops("/".join(parts[:index])) for index, part in enumerate(parts) if part == "..")

    def _stops(self, before: str) -> bool:
        return self.tree.resolve(before)[0] not in (None, "") and self.tree.resolve(f"{before}/..")[0] is None

    def _needed(self, path: str, seen: set[str], own: set[str]) -> tuple[set[Requirement], str | None]:
        kind, real, passed = self._kind(path)
        links = {(link, False) for link in passed if self._counts(link, own)}
        if kind == "dir" and not seen & READS:
            return links, real
        return links | self._target(kind, real, seen, own), None

    def _target(self, kind: str, real: str, seen: set[str], own: set[str]) -> set[Requirement]:
        if kind == "root":
            return {EVERYTHING} if seen & READS else set()
        if kind == "file":
            return {(real, False)} if self._counts(real, own) else set()
        if kind == "dir":
            return self._tree(real)
        return self._missing(real, seen) if kind == "missing" else set()

    def _tree(self, directory: str) -> set[Requirement]:
        return set() if self._global_tree(directory) else {(directory, True)}

    def _missing(self, path: str, seen: set[str]) -> set[Requirement]:
        if path in self.ignored or not self._counts(path, set()):
            return set()
        return self._tree(self._filled(_spanned(path if "list" in seen else _parent(path))))

    def _filled(self, directory: str) -> str:
        while directory and not self.tree.beneath(directory):
            directory = _parent(directory)
        return directory

    def _anchored(self, directory: str, anchors: set[str]) -> bool:
        return self._global_tree(directory) or any(anchor.startswith(f"{directory}/") for anchor in anchors)

    def uncovered(self, requirements: set[Requirement], needs: Needs) -> set[Requirement]:
        """
        Args:
            requirements: what a recording requires of a test file.
            needs: the test file's declared inputs.

        Returns:
            The requirements its declared and the global inputs do not cover:
            a file outside them, or a directory whose own entry they miss, so
            a link replacing it would go unseen, beneath which a file outside
            them lies, or beneath which a new file or directory under a name
            no value can anticipate would fall outside the one value that
            must hold every depth.
        """
        config = self.inputs.config
        files = {*needs.own, *self.inputs.matches(needs.patterns), *self.inputs.matches(config.global_inputs)}
        compiled = [matcher(value) for value in (*needs.patterns, *config.global_inputs)]
        return {requirement for requirement in requirements if not self._covered(requirement, files, compiled)}

    def _covered(self, requirement: Requirement, files: set[str], compiled: list[re.Pattern[str]]) -> bool:
        path, tree = requirement
        if not tree:
            return path in files
        prefix = f"{path}/" if path else ""
        if path and not any(pattern.search(path) for pattern in compiled):
            return False
        probes = (f"{prefix}{PROBE}", f"{prefix}{PROBE}/{PROBE}")
        if not any(all(pattern.search(probe) for probe in probes) for pattern in compiled):
            return False
        return all(f"{prefix}{child}" in files for child in self.tree.beneath(path))

    def fix(self, needs: Needs, outside: set[Requirement]) -> list[str]:
        """
        Args:
            needs: a test file's declared inputs.
            outside: the requirements they do not cover.

        Returns:
            The covers values of one directive that declares both, so it
            replaces the test file's covers lines or its default rule.
        """
        parsed = {value: _requirement(value) for value in needs.patterns}
        kept = {value for value, requirement in parsed.items() if requirement is None}
        merged = reduced({requirement for requirement in parsed.values() if requirement is not None} | outside)
        return ["**"] if EVERYTHING in merged else sorted({*kept, *rendered(merged)})


def reduced(requirements: set[Requirement]) -> set[Requirement]:
    """
    Args:
        requirements: (path, tree) pairs.

    Returns:
        The same files with every pair a wider tree already holds dropped.
    """
    if EVERYTHING in requirements:
        return {EVERYTHING}
    trees = sorted(path for path, tree in requirements if tree)
    kept = [tree for tree in trees if not _beneath(tree, trees)]
    return {(tree, True) for tree in kept} | {(path, False) for path, tree in requirements if not tree and not _beneath(path, kept)}


def rendered(requirements: set[Requirement]) -> list[str]:
    """
    Args:
        requirements: (path, tree) pairs.

    Returns:
        Their covers values, sorted: a path, or `<dir>/**` for every file
        beneath a directory and `**` for every file; a path holding `*`, `?`,
        whitespace or an undecodable byte, starting with `re:` or being the
        `reason:` token, becomes an
        anchored `re:` expression with its whitespace and undecodable bytes
        escaped, since values split on whitespace and the file is UTF-8.
    """
    return sorted(_value(path, tree) for path, tree in requirements)


def _value(path: str, tree: bool) -> str:
    if tree and not path:
        return "**"
    if not _special(path):
        return f"{path}/**" if tree else path
    end = r"(?:/|\Z)" if tree else r"\Z"
    return f"re:\\A{_escaped(path)}{end}"


def _requirement(value: str) -> Requirement | None:
    if value == "**":
        return EVERYTHING
    if value.endswith("/**") and not _special(value[:-3]):
        return value[:-3], True
    return None if _special(value) else (value, False)


def _special(path: str) -> bool:
    return bool(SPECIAL.search(path)) or path.startswith("re:") or path == REASON


def _escaped(text: str) -> str:
    return "".join(_character(char) for char in text)


def _character(char: str) -> str:
    if not char.isspace() and not SURROGATES.match(char):
        return re.escape(char)
    code = ord(char)
    return f"\\x{code:02x}" if code < 0x100 else f"\\U{code:08x}"


def _beneath(path: str, trees: list[str]) -> bool:
    return any(path.startswith(f"{tree}/") for tree in trees)


def _parent(path: str) -> str:
    parent = PurePosixPath(path).parent.as_posix()
    return "" if parent == "." else parent


def _spanned(path: str) -> str:
    parts = PurePosixPath(path).parts
    if ".." not in parts:
        return path
    first = max(parts.index("..") - 1, 0)
    reached = [posixpath.normpath("/" + "/".join(parts[:end])) for end in range(first, len(parts) + 1)]
    return posixpath.commonpath(reached).lstrip("/")
