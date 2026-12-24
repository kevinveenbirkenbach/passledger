from __future__ import annotations

import functools
import importlib.util
import json
import os
import re
import subprocess
import sys
import threading
from collections import Counter
from collections.abc import Callable
from types import FrameType
from typing import Any, NamedTuple

from passledger.observe.certificates import audit_certificates
from passledger.observe.frames import Frames
from passledger.observe.probes import allowed
from passledger.patterns import REASON

try:
    import _posixsubprocess
except ImportError:
    _posixsubprocess = None

ROOT_ENV = "PASSLEDGER_OBSERVE_ROOT"
REPORT_ENV = "PASSLEDGER_OBSERVE_REPORT"
STATS = ("stat", "lstat", "access", "readlink")
FEATURES = ("supports_dir_fd", "supports_fd", "supports_follow_symlinks", "supports_effective_ids")
LISTINGS = frozenset({"os.listdir", "os.scandir"})
SQLITE = frozenset({"sqlite3.connect", "sqlite3.connect/handle"})
FORK_EXEC = "passledger.fork_exec"
PROCESSES = frozenset(
    {"subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.spawn", "os.fork", "os.forkpty", "os.startfile", "pty.spawn"}
    | {FORK_EXEC}
)
NAMED = frozenset({"subprocess.Popen", "os.exec", "os.posix_spawn", FORK_EXEC, "ctypes.dlopen"})
GLOB = "passledger.glob"
GLOB_END = "passledger.glob.end"
SCOPES = frozenset({GLOB, GLOB_END})
SCOPED = frozenset({"list", "stat"})
EVENTS = frozenset({"open"}) | LISTINGS | SQLITE | PROCESSES | SCOPES
UNWRITABLE = re.compile(r"[\s\ud800-\udfff]")
IMPORT_FRAMES = ("<frozen importlib", "<frozen zipimport")
DETAILS = 5
LINK_HOPS = 40
DETAIL_LENGTH = 300


class Scope(NamedTuple):
    """
    Args:
        globs: the globs a file discovery helper filters its walk by; empty
            when it announced none it may, so its notes count as usual.
        notes: the repository-relative paths listed or stat'ed while the
            scope is the newest one of the nearest running frame that
            announced one, each with its kind, held until it ends; a path
            that passes a link, even one a later `..` leaves, counts as
            usual, since the globs never see where the link leads.
        frame: the helper's frame that announced the globs; only what runs
            beneath it is held, so a generator helper's caller, running
            between two yields, records as usual, and only the same frame
            ends the scope.
    """

    globs: tuple[str, ...]
    notes: list[tuple[str, str]]
    frame: FrameType


class Recorder:
    """
    Args:
        root: the repository root the test file runs in.
        report: the JSON file the recording is written to after the session
            ended and every `pytest_unconfigure` hook ran.
    """

    def __init__(self, root: str, report: str) -> None:
        self.frames = Frames(root)
        self.report = report
        self._real = os.path.realpath(root)
        self.accesses: dict[str, set[str]] = {}
        self.reasons: dict[str, list[str]] = {}
        self.ignored: Counter[str] = Counter()
        self.outcomes: Counter[str] = Counter()
        self.globs: set[str] = set()
        self._local = threading.local()
        self._lock = threading.Lock()
        self._stacks: list[list[Scope]] = []
        self._main: int | None = None
        self.running = False
        self._original: dict[str, Callable[..., Any]] = {name: getattr(os, name) for name in (*STATS, "open")}

    @classmethod
    def from_environment(cls) -> Recorder | None:
        """
        Returns:
            A recorder installed for the root and report the environment
            names, as `observe` passes them to each interpreter it starts, or
            None when either is missing.
        """
        root, report = os.environ.get(ROOT_ENV), os.environ.get(REPORT_ENV)
        if not root or not report:
            return None
        recorder = cls(root, report)
        recorder.install()
        return recorder

    def install(self) -> None:
        self._main = threading.main_thread().ident
        for name in STATS:
            self._replace(name, self._stat_wrapper(name))
        self._replace("open", self._open_wrapper())
        if _posixsubprocess is not None:
            _posixsubprocess.fork_exec = _audited_fork_exec(_posixsubprocess.fork_exec)
        audit_certificates()
        sys.addaudithook(self._hook)

    def _replace(self, name: str, wrapper: Callable[..., Any]) -> None:
        original = self._original[name]
        for feature in FEATURES:
            group = getattr(os, feature)
            if original in group:
                group.add(wrapper)
        setattr(os, name, wrapper)

    def flag(self, reason: str, detail: str) -> None:
        """
        Args:
            reason: why the test file cannot be recorded.
            detail: what showed it; the first few details of a reason are kept.
        """
        with self._lock:
            details = self.reasons.setdefault(reason, [])
            if len(details) < DETAILS:
                details.append(detail[:DETAIL_LENGTH])

    def _note(self, absolute: str, kind: str) -> None:
        relative = self.frames.relative(absolute)
        if relative is None:
            relative = self.frames.relative(os.path.normpath(absolute))
        if relative is None:
            relative = self._entered(absolute)
        if relative is not None:
            self._noted(relative, kind)

    def _noted(self, relative: str, kind: str) -> None:
        scope = self._holding() if kind in SCOPED else None
        if scope is not None and scope.globs and not self._linked(relative):
            scope.notes.append((relative, kind))
            return
        with self._lock:
            self.accesses.setdefault(relative, set()).add(kind)

    def _linked(self, relative: str) -> bool:
        path = self._real
        for part in relative.split("/"):
            path = os.path.join(path, part)
            if part != ".." and os.path.islink(path):
                return True
        return False

    def _holding(self) -> Scope | None:
        stack = getattr(self._local, "scopes", None)
        frame = sys._getframe(1) if stack else None
        while frame is not None:
            scope = next((scope for scope in reversed(stack) if scope.frame is frame), None)
            if scope is not None:
                return scope
            frame = frame.f_back
        return None

    def _scopes(self) -> list[Scope]:
        stack = getattr(self._local, "scopes", None)
        if stack is None:
            stack = self._local.scopes = []
            with self._lock:
                self._stacks.append(stack)
        return stack

    def _scope(self, event: str, args: tuple, frame: FrameType) -> None:
        stack = self._scopes()
        if event == GLOB:
            stack.append(Scope(self._announced(args[0] if args else None, frame), [], frame))
            return
        index = next((index for index in reversed(range(len(stack))) if stack[index].frame is frame), None)
        if index is None:
            self.flag("glob", f"{GLOB_END} without {GLOB} in the same frame at {self.frames.location(frame)}")
            return
        with self._lock:
            self.globs.update(stack.pop(index).globs)

    def _announced(self, patterns: Any, frame: FrameType) -> tuple[str, ...]:
        where = self.frames.location(frame)
        if not isinstance(patterns, (tuple, list)) or not patterns:
            self.flag("glob", f"no patterns {patterns!r} at {where}")
            return ()
        rejected = [pattern for pattern in patterns if not _glob(pattern)]
        for pattern in rejected:
            self.flag("glob", f"{pattern!r} at {where}")
        return () if rejected else tuple(patterns)

    def _entered(self, absolute: str) -> str | None:
        pending = _steps(absolute)
        head, hops = "/", 0
        while pending and hops <= LINK_HOPS:
            part = pending.pop(0)
            if part == "..":
                head = os.path.dirname(head)
                continue
            candidate = os.path.join(head, part)
            if self.frames.relative(candidate) is not None:
                return self.frames.relative(_collapsed("/".join((candidate, *pending))))
            target = self._link(candidate)
            if target is None:
                head = candidate
                continue
            hops += 1
            pending[:0] = _steps(target)
            head = "/" if target.startswith("/") else head
        return None

    def _link(self, path: str) -> str | None:
        try:
            return self._original["readlink"](path)
        except OSError:
            return None

    def _busy(self) -> bool:
        return getattr(self._local, "busy", False)

    def _counts(self, frame: FrameType | None) -> bool:
        """
        Args:
            frame: the innermost frame of an event.

        Returns:
            Whether the test file answers for the event: any event while a
            case runs, which `running` tells, or in a thread other than the
            main one, and otherwise one with a repository frame on its stack.
        """
        return self.running or self._main not in (None, threading.get_ident()) or self.frames.on_stack(frame)

    def _hook(self, event: str, args: tuple) -> None:
        if (event not in EVENTS and not event.startswith("ctypes.")) or self._busy():
            return
        self._local.busy = True
        try:
            frame = _caller(sys._getframe().f_back)
            if self._counts(frame):
                self._event(event, args, frame)
        except Exception as exc:
            self.flag("recorder error", f"{event}: {exc!r}")
        finally:
            self._local.busy = False

    def _event(self, event: str, args: tuple, frame: FrameType) -> None:
        if event == "open":
            self._open(args)
        elif event in LISTINGS:
            self._listing(args, frame)
        elif event in SCOPES:
            self._scope(event, args, frame)
        elif event in SQLITE:
            self.flag("sqlite", f"{event} at {self.frames.location(frame)}")
        else:
            self._probe("process" if event in PROCESSES else "ctypes", event, args, frame)

    def _probe(self, reason: str, event: str, args: tuple, frame: FrameType) -> None:
        label = allowed(self.frames, event, args, frame)
        if label is not None:
            with self._lock:
                self.ignored[label] += 1
            return
        shown = os.fsdecode(os.fspath(args[0])) if event in NAMED and args and isinstance(args[0], (str, bytes, os.PathLike)) else ""
        self.flag(reason, f"{event} {shown} at {self.frames.location(frame)}")

    def _open(self, args: tuple) -> None:
        path, mode, flags = (*args, None, None, None)[:3]
        if isinstance(path, int):
            return
        absolute = self._absolute(path, getattr(self._local, "dir_fd", None))
        reads = _reads(mode, flags)
        if absolute is not None and reads and absolute.endswith(".pyc"):
            self._pyc(absolute)
        elif absolute is not None:
            self._note(absolute, "read" if reads else "write")

    def _listing(self, args: tuple, frame: FrameType) -> None:
        if frame.f_code.co_filename.startswith(IMPORT_FRAMES):
            return
        path = args[0] if args else None
        absolute = self._descriptor(path) if isinstance(path, int) else self._absolute("." if path is None else path, None)
        if absolute is not None:
            self._note(absolute, "list")

    def _absolute(self, path: Any, dir_fd: int | None) -> str | None:
        try:
            text = os.fsdecode(os.fspath(path))
        except TypeError:
            self.flag("unresolvable", f"a path of type {type(path).__name__}")
            return None
        if os.path.isabs(text):
            return _collapsed(text)
        try:
            base = os.getcwd() if dir_fd is None else self._original["readlink"](f"/proc/self/fd/{dir_fd}")
        except OSError as exc:
            self.flag("unresolvable", f"{text!r}: {exc}")
            return None
        return _collapsed(os.path.join(base, text))

    def _descriptor(self, descriptor: int) -> str | None:
        try:
            return os.path.normpath(self._original["readlink"](f"/proc/self/fd/{descriptor}"))
        except OSError as exc:
            self.flag("unresolvable", f"descriptor {descriptor}: {exc}")
            return None

    def _pyc(self, absolute: str) -> None:
        try:
            source = importlib.util.source_from_cache(absolute)
        except (ValueError, NotImplementedError):
            source = None
        if self._outside(absolute if source is None else source):
            return
        if source is not None and self._exists(source):
            self._note(source, "read")
        else:
            self.flag("pyc without source", absolute)

    def _outside(self, path: str) -> bool:
        return all(self.frames.relative(form(path)) is None for form in (os.path.normpath, os.path.realpath))

    def _exists(self, path: str) -> bool:
        try:
            self._original["stat"](path)
        except OSError:
            return False
        return True

    def _stat_wrapper(self, name: str) -> Callable[..., Any]:
        original = self._original[name]

        def wrapper(path: Any, *args: Any, **kwargs: Any) -> Any:
            if not self._busy() and not isinstance(path, int):
                self._stat(path, kwargs.get("dir_fd"), sys._getframe().f_back)
            return original(path, *args, **kwargs)

        return functools.update_wrapper(wrapper, original)

    def _stat(self, path: Any, dir_fd: int | None, frame: FrameType | None) -> None:
        self._local.busy = True
        try:
            absolute = self._absolute(path, dir_fd) if self._counts(frame) else None
            if absolute is not None:
                self._note(absolute, "stat")
        except Exception as exc:
            self.flag("recorder error", f"stat: {exc!r}")
        finally:
            self._local.busy = False

    def _open_wrapper(self) -> Callable[..., Any]:
        original = self._original["open"]

        def wrapper(path: Any, flags: int, *args: Any, **kwargs: Any) -> Any:
            self._local.dir_fd = kwargs.get("dir_fd")
            try:
                return original(path, flags, *args, **kwargs)
            finally:
                self._local.dir_fd = None

        return functools.update_wrapper(wrapper, original)

    def collected(self, report: Any) -> None:
        """
        Args:
            report: a collection report of pytest.
        """
        if report.failed:
            self.flag("failed", f"collecting {report.nodeid}")
        elif report.skipped:
            self.flag("skipped", f"collecting {report.nodeid}")

    def reported(self, report: Any) -> None:
        """
        Args:
            report: a test report of pytest, of its setup, call or teardown.
        """
        self.outcomes[f"{report.when} {report.outcome}"] += 1
        if report.skipped:
            self.flag("xfailed" if hasattr(report, "wasxfail") else "skipped", report.nodeid)
        elif report.failed:
            self.flag("failed", f"{report.when} {report.nodeid}")

    def finish(self, collected: int, exitstatus: int) -> None:
        """
        Args:
            collected: how many cases the session collected.
            exitstatus: the session's exit status.
        """
        self._local.busy = True
        if "lxml" in sys.modules:
            self.flag("lxml", "lxml was loaded, whose reads no audit event shows")
        for relative, kind in [note for stack in self._stacks for scope in stack for note in scope.notes]:
            self.accesses.setdefault(relative, set()).add(kind)
        payload = {
            "accesses": {path: sorted(kinds) for path, kinds in sorted(self.accesses.items())},
            "globs": sorted(self.globs),
            "reasons": self.reasons,
            "ignored": dict(self.ignored),
            "outcomes": dict(self.outcomes),
            "collected": collected,
            "exitstatus": exitstatus,
        }
        with open(self.report, "w", encoding="utf-8") as handle:
            json.dump(payload, handle)


def _audited_fork_exec(original: Callable[..., Any]) -> Callable[..., Any]:
    """
    Args:
        original: `_posixsubprocess.fork_exec`, which starts a process
            without an audit event when `multiprocessing` calls it directly.

    Returns:
        A wrapper raising `FORK_EXEC` with the program before every call that
        does not come from `subprocess.Popen`, which audits its own.
    """
    popen = subprocess.Popen._execute_child.__code__

    @functools.wraps(original)
    def fork_exec(*args: Any, **kwargs: Any) -> Any:
        if sys._getframe(1).f_code is not popen:
            argv = args[0] if args and isinstance(args[0], (list, tuple)) else ()
            sys.audit(FORK_EXEC, argv[0] if argv else "")
        return original(*args, **kwargs)

    return fork_exec


def _caller(frame: FrameType | None) -> FrameType | None:
    """
    Args:
        frame: the frame that raised an audit event.

    Returns:
        The first frame on its stack outside this module, so a wrapper of the
        recorder never counts as the repository's caller when passledger runs
        from source inside the observed repository.
    """
    while frame is not None and frame.f_code.co_filename == __file__:
        frame = frame.f_back
    return frame


def _collapsed(path: str) -> str:
    return "/" + "/".join(part for part in path.split("/") if part not in ("", "."))


def _glob(pattern: Any) -> bool:
    if not isinstance(pattern, str) or pattern in ("", REASON) or pattern.startswith(("re:", "/")):
        return False
    return not UNWRITABLE.search(pattern) and not {".", ".."} & set(pattern.split("/"))


def _steps(path: str) -> list[str]:
    return [part for part in path.split("/") if part not in ("", ".")]


def _reads(mode: Any, flags: Any) -> bool:
    if isinstance(mode, str):
        return "r" in mode or ("a" in mode and "+" in mode)
    if not isinstance(flags, int):
        return True
    if flags & os.O_ACCMODE == os.O_WRONLY or flags & os.O_TRUNC:
        return False
    return not (flags & os.O_CREAT and flags & os.O_EXCL)
