from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import unittest
from pathlib import Path

from tests.repo import CONFIG, FILES, Repo

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "spike.py"


def _spike():
    spec = importlib.util.spec_from_file_location("spike", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


class SpikeTest(unittest.TestCase):
    def setUp(self):
        self.repo = Repo(FILES, CONFIG)
        self.addCleanup(self.repo.close)
        self.repo.write({"data/a.yml": "a: 2\n"})
        self.repo.commit("data")
        self.repo.write({"src/calc.py": "def add(a, b):\n    return b + a\n"})
        self.repo.commit("calc")
        self.observed = self.repo.root / "build" / "observe.txt"
        self.observed.parent.mkdir(parents=True, exist_ok=True)
        self.observed.write_text(
            "passledger: unit: observed 2 test files: 1 narrower proposals, 1 unrecordable\n"
            "tests/test_other.py: covers: data/b.yml\n"
            "tests/test_calc.py: unrecordable: starts a process (subprocess.run)\n",
            encoding="utf-8",
        )

    def _run(self) -> list[str]:
        out = io.StringIO()
        cwd = Path.cwd()
        os.chdir(self.repo.root)
        self.addCleanup(os.chdir, cwd)
        with contextlib.redirect_stdout(out):
            code = _spike().main(["--proposals", str(self.observed)])
        self.assertEqual(code, 0)
        return out.getvalue().splitlines()

    def test_three_commits_report_both_medians(self):
        lines = self._run()
        self.assertEqual(len(lines), 4)
        self.assertIn("without 1 (1 not always-) with 0 (0 not always-)", lines[0])
        self.assertIn("without 2 (2 not always-) with 2 (2 not always-)", lines[1])
        self.assertEqual(lines[2], "median without 1.5 (1.5 not always-) with 1.0 (1.0 not always-)")

    def test_unrecordable_test_files_are_listed_with_their_reason(self):
        self.assertEqual(self._run()[3], "unrecordable tests/test_calc.py: starts a process (subprocess.run)")

    def test_a_changed_global_input_selects_every_test_file(self):
        self.repo.write({"conftest.py": "VALUE = 2\n"})
        self.repo.commit("global")
        self.assertIn("without 3 (3 not always-) with 3 (3 not always-)", self._run()[2])


if __name__ == "__main__":
    unittest.main()
