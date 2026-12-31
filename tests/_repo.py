from __future__ import annotations

import contextlib
import io
import os
import subprocess
import tempfile
import time
from pathlib import Path

from passledger.cli import main
from passledger.gitfs import commit_blobs, commit_links, worktree_blobs, worktree_links

GIT_ENV = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "passledger",
    "GIT_AUTHOR_EMAIL": "passledger@example.invalid",
    "GIT_COMMITTER_NAME": "passledger",
    "GIT_COMMITTER_EMAIL": "passledger@example.invalid",
}
LOCAL_GIT_ENV = frozenset(
    subprocess.run(["git", "rev-parse", "--local-env-vars"], capture_output=True, text=True, check=True).stdout.split()
)

CONFIG = """
[tool.passledger]
ledger = ".ledger/ledger.sqlite3"
global = ["conftest.py"]
python-roots = ["."]
exempt = 'nocheck:\\s*mirrored-unit-test\\b[ \\t\\-:]*\\S.{9,}'

[[tool.passledger.suite]]
name = "unit"
tests = ["tests/**/test_*.py", "tests/**/*Test.php"]

[[tool.passledger.mirror]]
source = '^src/(?P<dir>(?:.*/)?)(?P<stem>[^/]+)\\.py$'
test = "tests/{dir}test_{stem}.py"
"""

FILES = {
    "conftest.py": "",
    "src/calc.py": "def add(a, b):\n    return a + b\n",
    "src/util/__init__.py": "",
    "src/util/helper.py": "VALUE = 1\n",
    "data/a.yml": "a: 1\n",
    "tests/test_calc.py": "from src.util.helper import VALUE\n",
    "tests/test_other.py": "# covers: data/*.yml\n",
    "tests/XTest.php": "<?php\n// covers: src/calc.py\n",
}
ALL = ["tests/XTest.php", "tests/test_calc.py", "tests/test_other.py"]


class Repo:
    """
    Args:
        files: repository-relative path to content of the first commit.
        config: the `pyproject.toml` text.
    """

    def __init__(self, files: dict[str, str], config: str) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.write({".gitignore": ".ledger/\nbuild/\n", "pyproject.toml": config, **files})
        self.git("init", "-q", "-b", "main")
        self.commit("initial")

    def close(self) -> None:
        self._tmp.cleanup()

    def git(self, *args: str) -> str:
        env = {key: value for key, value in os.environ.items() if key not in LOCAL_GIT_ENV} | GIT_ENV
        done = subprocess.run(["git", *args], cwd=self.root, env=env, capture_output=True, text=True, check=True)
        return done.stdout.strip()

    def write(self, files: dict[str, str]) -> None:
        for path, text in files.items():
            target = self.root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")

    def commit(self, message: str) -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "--no-gpg-sign", "-m", message)
        return self.git("rev-parse", "HEAD")

    def sides(self, base: str) -> dict[str, tuple]:
        """
        Args:
            base: the commit of the base side.

        Returns:
            the `Tree` arguments of the worktree and of `base`, by side name.
        """
        worktree = worktree_blobs(self.root)
        return {
            "worktree": (worktree, worktree_links(self.root, worktree), self.root, True),
            "base": (commit_blobs(self.root, base), commit_links(self.root, base), self.root, False),
        }

    def run(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(["-C", str(self.root), *argv])
        return code, out.getvalue(), err.getvalue()

    def select(self, *argv: str) -> list[str]:
        code, out, _ = self.run("select", "--suite", "unit", *argv)
        assert code == 0, code
        return out.split()

    def pass_selected(self) -> None:
        plan = self.root / "build" / "plan.json"
        selected = self.select("--plan", str(plan))
        self.run("record", "--suite", "unit", "--plan", str(plan), str(self.junit("unit.xml", dict.fromkeys(selected, True))))

    def select_after(self, change: dict[str, str]) -> list[str]:
        """
        Args:
            change: the files written once every test passed.

        Returns:
            what `select` lists then; before the change it lists none.
        """
        self.pass_selected()
        before = self.select()
        assert before == [], before
        self.write(change)
        return self.select()

    def junit(self, name: str, cases: dict[str, bool]) -> Path:
        rows = []
        for path, ok in cases.items():
            body = "" if ok else "<failure message='boom'/>"
            rows.append(f'<testcase classname="{path}" name="t" file="{path}" time="0.5">{body}</testcase>')
        report = self.root / "build" / name
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(f"<testsuites><testsuite>{''.join(rows)}</testsuite></testsuites>", encoding="utf-8")
        later = time.time_ns() + 10**9
        os.utime(report, ns=(later, later))
        return report
