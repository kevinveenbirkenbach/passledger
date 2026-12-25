from __future__ import annotations

import argparse
import statistics
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

from passledger.config import Config, load
from passledger.fingerprint import Inputs
from passledger.gitfs import commit_blobs, commit_links, toplevel
from passledger.imports.tree import Tree
from passledger.patterns import matcher
from passledger.plan import candidates


class Count(NamedTuple):
    """
    Args:
        sha: the replayed commit.
        without: test files selected from its own `covers:` and default rules.
        with_proposals: test files selected when the proposals replace those.
        always: test files that always run, being not fully parsed.
    """

    sha: str
    without: int
    with_proposals: int
    always: int


def proposals(text: str) -> tuple[dict[str, tuple[str, ...]], dict[str, str]]:
    """
    Args:
        text: what `passledger observe` printed without `--write` or `--check`.

    Returns:
        The proposed `covers:` values per test file, and the reason per test
        file it reported as unrecordable.
    """
    covers: dict[str, tuple[str, ...]] = {}
    unrecordable: dict[str, str] = {}
    for line in text.splitlines():
        test, _, rest = line.partition(": ")
        kind, _, value = rest.partition(": ")
        if kind == "covers":
            covers[test] = tuple(value.split())
        elif kind == "unrecordable":
            unrecordable[test] = value
    return covers, unrecordable


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True).stdout


def first_parents(root: Path, count: int) -> list[str]:
    """
    Args:
        root: the repository root.
        count: how many first-parent commits of HEAD to replay.

    Returns:
        Those of them that have a parent, oldest first.
    """
    return list(reversed(_git(root, "rev-list", "--first-parent", "--min-parents=1", f"--max-count={count}", "HEAD").split()))


def _hit(values: tuple[str, ...], changed: list[str]) -> bool:
    compiled = [matcher(value) for value in values]
    return any(pattern.search(path) for pattern in compiled for path in changed)


def replay(config: Config, suite: str, sha: str, covers: dict[str, tuple[str, ...]]) -> Count:
    """
    Args:
        config: the repository's configuration.
        suite: the suite whose selection is counted.
        sha: the commit to replay against its first parent.
        covers: the proposed `covers:` values per test file.

    Returns:
        The selection of the commit's own change, once with each test's
        declared inputs and once with the proposals in their place; a change
        to a global input selects every test file.
    """
    tree = Tree(commit_blobs(config.root, sha), commit_links(config.root, sha), config.root, False)
    inputs = Inputs(config, tree)
    changed = _git(config.root, "diff", "--name-only", "--no-renames", f"{sha}^1", sha).split()
    tests = candidates(config, suite, set(tree.blobs), [])
    if _hit(config.global_inputs, changed):
        return Count(sha, len(tests), len(tests), 0)
    without = with_proposals = always = 0
    for test in tests:
        needs = inputs.of(test)
        if not needs.parsed:
            always += 1
            without += 1
            with_proposals += 1
            continue
        own = not set(changed).isdisjoint(needs.own)
        without += own or _hit(needs.patterns, changed)
        with_proposals += own or _hit(covers[test] if test in covers else needs.patterns, changed)
    return Count(sha, without, with_proposals, always)


def report(counts: list[Count], unrecordable: dict[str, str]) -> list[str]:
    """
    Args:
        counts: the replayed commits, oldest first.
        unrecordable: the reason per test file observe could not record.

    Returns:
        One line per commit, the medians over all selected test files and over
        those without an `always-` fingerprint, and one line per unrecordable
        test file.
    """
    lines = [f"{c.sha[:12]} without {c.without} ({c.without - c.always} not always-) with {c.with_proposals} ({c.with_proposals - c.always} not always-)" for c in counts]
    if counts:
        without = statistics.median(c.without for c in counts)
        rest_without = statistics.median(c.without - c.always for c in counts)
        with_proposals = statistics.median(c.with_proposals for c in counts)
        rest_with = statistics.median(c.with_proposals - c.always for c in counts)
        lines.append(f"median without {without} ({rest_without} not always-) with {with_proposals} ({rest_with} not always-)")
    lines += [f"unrecordable {test}: {reason}" for test, reason in sorted(unrecordable.items())]
    return lines


def main(argv: list[str] | None = None) -> int:
    """
    Args:
        argv: `--proposals <observe output> --suite <name> --commits <n>`;
            the repository is the one the current directory lies in.

    Returns:
        The exit status.
    """
    parser = argparse.ArgumentParser(prog="python -m passledger.observe.spike")
    parser.add_argument("--proposals", type=Path, required=True)
    parser.add_argument("--suite", required=True)
    parser.add_argument("--commits", type=int, required=True)
    args = parser.parse_args(argv)
    config = load(toplevel(Path.cwd()))
    covers, unrecordable = proposals(args.proposals.read_text(encoding="utf-8"))
    counts = [replay(config, args.suite, sha, covers) for sha in first_parents(config.root, args.commits)]
    print("\n".join(report(counts, unrecordable)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
