from __future__ import annotations

import functools
from typing import Any

from passledger.observe.recorder import Recorder

RECORDER = Recorder.from_environment()


def pytest_collectreport(report: Any) -> None:
    if RECORDER is not None:
        RECORDER.collected(report)


def pytest_runtest_logstart() -> None:
    if RECORDER is not None:
        RECORDER.running = True


def pytest_runtest_logfinish() -> None:
    if RECORDER is not None:
        RECORDER.running = False


def pytest_runtest_logreport(report: Any) -> None:
    if RECORDER is not None:
        RECORDER.reported(report)


def pytest_sessionfinish(session: Any, exitstatus: Any) -> None:
    if RECORDER is not None:
        session.config.add_cleanup(functools.partial(RECORDER.finish, int(session.testscollected), int(exitstatus)))
