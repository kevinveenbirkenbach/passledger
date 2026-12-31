from __future__ import annotations

import argparse
import gc
import io
import json
import os
import re
import sqlite3
import sys
from collections.abc import Iterator
from pathlib import Path
from subprocess import CalledProcessError
from typing import NoReturn
from xml.etree.ElementTree import ParseError

from passledger import __version__
from passledger.config import LINKS, Config, ConfigError, inside, load
from passledger.fingerprint import ALWAYS
from passledger.gitfs import stores_link, toplevel
from passledger.ledger import Ledger
from passledger.ledger.junit import results
from passledger.lint import findings
from passledger.observe.session import lines, observe, summary, writable
from passledger.observe.write import write
from passledger.plan import current, plan

UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400}
MARKS = r"\u061c\u200e\u200f"
TURNS = r"\u202a-\u202e\u2066-\u2069"
CONTROL = re.compile(rf"\A\s*:(?=:)|#(?=#\[)|[\x00-\x1f\x7f-\x9f{MARKS}{TURNS}\ud800-\udfff]")
BYTES = range(0xDC80, 0xDD00)
UNSAFE = re.compile(rf"(?:^|/)-|^@|::|[\s\x00-\x1f\x7f-\x9f{TURNS}\ud800-\udfff*?\[()]")


def _escaped(match: re.Match[str]) -> str:
    codes = [code & 0xFF if code in BYTES else code for code in map(ord, match.group())]
    return "".join(f"\\x{code:02x}" if code <= 0xFF else f"\\u{code:04x}" for code in codes)


def _shown(text: str) -> str:
    return CONTROL.sub(_escaped, text)


def _message(exc: Exception) -> str:
    if isinstance(exc, CalledProcessError) and exc.stderr:
        return f"{exc}: {os.fsdecode(exc.stderr).strip()}"
    return str(exc)


def _age(value: str) -> float:
    match = re.fullmatch(r"(\d+)([smhd])", value)
    if not match:
        raise argparse.ArgumentTypeError(f"{value!r} is no age such as 30d, 12h, 90m")
    try:
        return float(int(match.group(1)) * UNITS[match.group(2)])
    except OverflowError as exc:
        raise argparse.ArgumentTypeError(f"{value!r} is longer than any age passledger can count") from exc


def _scope(root: Path, directory: Path, value: str) -> set[str]:
    given = directory / value
    if not given.exists():
        raise ConfigError(f"{value} does not exist")
    linked = Path(os.path.abspath(given.parent.resolve() / given.name))
    for paths, base in (((given.resolve(), linked), root.resolve()), ((Path(os.path.abspath(given)),), root)):
        if found := {path.relative_to(base).as_posix() for path in paths if path.is_relative_to(base)}:
            return found
    raise ConfigError(f"{value} lies outside the repository {root}")


def _scopes(config: Config, args: argparse.Namespace) -> list[str]:
    return sorted(set().union(*(_scope(config.root, args.directory, value) for value in args.paths)))


def _links(path: Path) -> Iterator[Path]:
    """
    Args:
        path: a path, possibly through symbolic links.

    Returns:
        Each link the kernel passes on the way to its file once every missing
        folder is there, named without `..`, up to the number it follows.
    """
    for _ in range(LINKS):
        steps = ((step, Path(os.path.normpath(step))) for step in (*reversed(path.parents), path))
        step, link = next((pair for pair in steps if pair[1].is_symlink()), (None, None))
        if link is None:
            return
        yield link
        path = link.parent / os.readlink(link) / path.relative_to(step)


def _write_plan(root: Path, given: Path, selected: dict[str, str]) -> None:
    """
    Args:
        root: the repository root.
        given: the plan file, whose missing folders are created; a way to it
            that passes a link git stores, in a submodule too, raises
            ConfigError.
        selected: test path to fingerprint.
    """
    path = Path.cwd() / given
    link = next((link for link in _links(path) if inside(root, link.parent) and stores_link(root, link)), None)
    if link is not None:
        raise ConfigError(f"the plan {given} passes {link}, a link git stores")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(selected, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def _select(config: Config, args: argparse.Namespace) -> int:
    scope = _scopes(config, args)
    ledger = Ledger(config.ledger)
    try:
        selection = plan(config, ledger, args.suite, scope, args.all)
    finally:
        ledger.close()
    if not selection.total:
        raise ConfigError(f"suite {args.suite!r} matches no test file{' in the given paths' if scope else ''}")
    unsafe = sorted(test for test in selection.selected if UNSAFE.search(test))
    if unsafe:
        raise ConfigError(f"test paths a runner would split or read as options: {unsafe!r}")
    if args.plan:
        _write_plan(config.root, args.plan, selection.selected)
    for test in sorted(selection.selected):
        print(test)
    print(
        _shown(
            f"passledger: {args.suite}: {len(selection.selected)} of {selection.total} selected, "
            f"{selection.cached} passed before, {selection.proven} proven by the base"
        ),
        file=sys.stderr,
    )
    return 0


def _plan_file(path: Path) -> dict[str, str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, RecursionError) as exc:
        raise ConfigError(f"{path} is no plan: {exc}") from exc
    if not isinstance(data, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in data.items()):
        raise ConfigError(f"{path} is no plan: a JSON object of test paths to fingerprints, as select --plan writes it")
    return data


def _passing(by_file: dict, fingerprints: dict[str, str], changed: set[str], suite: str) -> list[tuple]:
    return [
        (fingerprints[path], path, suite, result.duration)
        for path, result in sorted(by_file.items())
        if result.passed and result.cases and path in fingerprints and path not in changed
    ]


def _failing(by_file: dict, fingerprints: dict[str, str]) -> list[str]:
    failed = (fingerprints[path] for path, result in sorted(by_file.items()) if result.failed and path in fingerprints)
    return [fingerprint for fingerprint in failed if not fingerprint.startswith(ALWAYS)]


def _write(config: Config, failing: list[str], rows: list, planned: float) -> tuple[int, int]:
    ledger = Ledger(config.ledger)
    try:
        return ledger.revoke(failing), ledger.record(rows, planned)
    finally:
        ledger.close()


def _record(config: Config, args: argparse.Namespace) -> int:
    fingerprints = _plan_file(args.plan)
    planned = args.plan.stat()
    stale = [str(r) for r in args.reports if r.stat().st_mtime_ns <= planned.st_mtime_ns]
    if stale:
        print(_shown(f"passledger: {', '.join(stale)} not newer than the plan {args.plan}; nothing recorded"), file=sys.stderr)
        return 1
    by_file = results(args.reports, sorted(fingerprints), config.root)
    now = current(config, args.suite, sorted(fingerprints))
    always = {path for path, fingerprint in fingerprints.items() if fingerprint.startswith(ALWAYS)}
    changed = {path for path, fingerprint in fingerprints.items() if now.get(path) != fingerprint} - always
    rows = _passing(by_file, fingerprints, changed | always, args.suite)
    revoked, written = _write(config, _failing(by_file, fingerprints), rows, planned.st_mtime)
    if changed:
        print(_shown(f"passledger: inputs changed since the plan, not recorded: {', '.join(sorted(changed))}"), file=sys.stderr)
    print(
        _shown(
            f"passledger: {args.suite}: recorded {written} passing of {len(by_file)} reported test files, "
            f"revoked {revoked} earlier passes of failing ones"
        ),
        file=sys.stderr,
    )
    return 0


def _lint(config: Config, _args: argparse.Namespace) -> int:
    found = findings(config)
    for finding in found:
        print(_shown(finding))
    return 1 if found else 0


def _observe(config: Config, args: argparse.Namespace) -> int:
    scope = _scopes(config, args)
    observation = observe(config, args.suite, scope, args.check)
    found = lines(observation, args.check)
    for line in found:
        print(_shown(line))
    for path, values in writable(config.root, observation).items() if args.write else ():
        write(path, values)
    print(_shown(summary(observation, args.suite, args.check)), file=sys.stderr)
    return 1 if args.check and found else 0


def _prune(config: Config, args: argparse.Namespace) -> int:
    ledger = Ledger(config.ledger)
    try:
        removed = ledger.prune(args.older_than)
    finally:
        ledger.close()
    print(f"passledger: pruned {removed} rows", file=sys.stderr)
    return 0


def _durations(config: Config, args: argparse.Namespace) -> int:
    ledger = Ledger(config.ledger)
    try:
        print(json.dumps(ledger.durations(args.paths), indent=1, sort_keys=True))
    finally:
        ledger.close()
    return 0


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        super().error(_shown(message))


def parser() -> argparse.ArgumentParser:
    root = _Parser(prog="passledger", description="Run only the tests whose inputs changed since they last passed.")
    root.add_argument("--version", action="version", version=__version__)
    root.add_argument("-C", dest="directory", type=Path, default=Path.cwd(), help="repository to work in")  # nocheck: clean.default-value -- like git -C, the working directory unless given
    commands = root.add_subparsers(dest="command", required=True)

    select = commands.add_parser("select", help="print the test files to run")
    select.add_argument("--suite", required=True)
    select.add_argument("--all", action="store_true", help="select every test of the suite")
    select.add_argument("--plan", type=Path, help="write the selected files and fingerprints as JSON for record")
    select.add_argument("paths", nargs="*", help="limit the suite to these files or directories")
    select.set_defaults(handler=_select)

    record = commands.add_parser("record", help="fold JUnit reports into the ledger")
    record.add_argument("--suite", required=True)
    record.add_argument("--plan", type=Path, required=True, help="the plan file select wrote for this run")
    record.add_argument("reports", nargs="+", type=Path)
    record.set_defaults(handler=_record)

    lint = commands.add_parser("lint", help="fail untested sources and covers: values matching nothing")
    lint.set_defaults(handler=_lint)

    observing = commands.add_parser("observe", help="record what each test file reads and propose covers: lines")
    observing.add_argument("--suite", required=True)
    mode = observing.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="write the proposed covers: lines into the test files")
    mode.add_argument("--check", action="store_true", help="fail when a test file reads outside its declared inputs")
    observing.add_argument("paths", nargs="*", help="limit the suite to these files or directories")
    observing.set_defaults(handler=_observe)

    prune = commands.add_parser("prune", help="delete pass rows older than an age")
    prune.add_argument("--older-than", required=True, type=_age)
    prune.set_defaults(handler=_prune)

    durations = commands.add_parser("durations", help="print the last passing duration of test files as JSON")
    durations.add_argument("paths", nargs="+")
    durations.set_defaults(handler=_durations)
    return root


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="surrogateescape")
    collecting = gc.isenabled()
    gc.disable()
    try:
        config = load(toplevel(args.directory))
        return args.handler(config, args)
    except (ConfigError, OSError, ParseError, CalledProcessError, sqlite3.Error) as exc:
        print(f"passledger: {_shown(_message(exc))}", file=sys.stderr)
        return 2
    finally:
        if collecting:
            gc.enable()
