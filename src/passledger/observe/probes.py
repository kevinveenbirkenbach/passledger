from __future__ import annotations

import os
import sys
from types import FrameType
from typing import NamedTuple

from passledger.observe.frames import Frames

LOADS = frozenset({"ctypes.dlopen", "ctypes.dlsym", "ctypes.dlsym/handle"})
PROGRAM_ARGUMENT = {"subprocess.Popen": 0, "os.posix_spawn": 0, "os.exec": 0, "os.spawn": 1}
FIND_LIBRARY = "ctypes.util.find_library"
LOAD_AND_CALL = frozenset({"load", "call"})
CALLS_AUDITED = sys.version_info >= (3, 14)


class Probe(NamedTuple):
    """
    Args:
        label: how the report names the probe.
        starter: the module of the library frame that starts the probe, the
            innermost frame outside the standard library.
        ctypes: the ctypes events it may raise: `load` for loading a library
            or one of its symbols, `call` for every other one.
        via: `module.function` of the standard library function between the
            event and the starter whose child processes the probe may start.
        programs: the names of the programs `via` may start.
    """

    label: str
    starter: str
    ctypes: frozenset[str]
    via: str
    programs: frozenset[str]


PROBES = (
    Probe("ansible-core libc lookup", "ansible.utils.display", LOAD_AND_CALL, FIND_LIBRARY, frozenset({"ldconfig"})),
    Probe("ansible-core libcrypt lookup", "ansible._internal._encryption._crypt", LOAD_AND_CALL, FIND_LIBRARY, frozenset({"ldconfig"})),
    Probe("ansible-core libselinux load", "ansible.module_utils.compat.selinux", frozenset({"load"}), "", frozenset()),
    Probe("ansible-core uuid.getnode", "ansible.utils.vars", frozenset(), "uuid.getnode", frozenset({"ip", "ifconfig"})),
)


def allowed(frames: Frames, event: str, args: tuple, frame: FrameType | None) -> str | None:
    """
    Args:
        frames: the recording's view of which frames belong to the repository.
        event: a process or ctypes audit event.
        args: the event's arguments.
        frame: the innermost frame of the event.

    Returns:
        The label of the probe of the fixed allowlist the event belongs to,
        or None. An entry matches the starter, the innermost frame outside the
        standard library, by its module and file, never a repository frame;
        a process must come from the entry's standard library function and
        run one of its programs, a ctypes event must be of a class it allows;
        an entry that allows loads but no calls matches only on Python 3.14
        and later, since earlier versions raise no event for an ordinary
        foreign call.
    """
    starter, passed = _starter(frames, frame)
    if starter is None or frames.repository(starter.f_code.co_filename):
        return None
    module = starter.f_globals.get("__name__")
    if not isinstance(module, str) or not starter.f_code.co_filename.endswith(f"/{module.replace('.', '/')}.py"):
        return None
    return next((probe.label for probe in PROBES if probe.starter == module and _raises(probe, event, args, passed)), None)


def _starter(frames: Frames, frame: FrameType | None) -> tuple[FrameType | None, set[str]]:
    passed = set()
    while frame is not None and frames.stdlib(frame.f_code.co_filename):
        passed.add(f"{frame.f_globals.get('__name__')}.{frame.f_code.co_name}")
        frame = frame.f_back
    return frame, passed


def _raises(probe: Probe, event: str, args: tuple, passed: set[str]) -> bool:
    if event in PROGRAM_ARGUMENT:
        return probe.via in passed and _program(event, args) in probe.programs
    if event.startswith("ctypes."):
        allows = CALLS_AUDITED or "call" in probe.ctypes
        return allows and ("load" if event in LOADS else "call") in probe.ctypes
    return False


def _program(event: str, args: tuple) -> str | None:
    index = PROGRAM_ARGUMENT[event]
    if len(args) <= index:
        return None
    try:
        return os.path.basename(os.fsdecode(os.fspath(args[index])))
    except TypeError:
        return None
