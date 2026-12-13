import os
import unittest
from unittest import mock

from passledger.observe.write import write
from passledger.patterns import DIRECTIVE, declared
from tests.observe.fixtures import CONFIG, HEADER, observed, search_path
from tests.repo import Repo

NARROW = "# covers: data/a.yml\n"
READ_A = 'def test_read_a():\n    assert (ROOT / "data" / "a.yml").read_text()\n'
READ_B = 'def test_read_b():\n    assert (ROOT / "data" / "b.yml").read_text()\n'
SPAWN = 'import subprocess\n\n\ndef test_spawn():\n    subprocess.run([sys.executable, "--version"], check=True, capture_output=True)\n'
FILES = {
    "data/a.yml": "a: 1\n",
    "data/b.yml": "b: 1\n",
    "tests/test_wide.py": HEADER + READ_A,
    "tests/test_narrow_ok.py": NARROW + HEADER + READ_A,
    "tests/test_narrow_bad.py": NARROW + HEADER + READ_B,
    "tests/test_narrow_spawn.py": NARROW + HEADER + SPAWN,
}


def fixes(out):
    found = {}
    for line in out.splitlines():
        head, fix = line.rsplit("; fix: ", 1)
        found[head.split(": ", 1)[0]] = DIRECTIVE.match(fix).group(2).split()
    return found


class ObserveCommandTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.dict(os.environ, {"PYTHONPATH": search_path()}))
        self.repo = Repo(FILES, CONFIG)
        self.addCleanup(self.repo.close)

    def test_a_proposal_is_printed_per_test_whose_inputs_are_every_file_and_nothing_is_written(self):
        code, out, _ = self.repo.run("observe", "--suite", "unit")
        self.assertEqual((code, out.splitlines()), (0, ["tests/test_wide.py: covers: data/a.yml"]))
        self.assertEqual(declared(self.repo.root / "tests/test_wide.py"), [])

    def test_write_declares_the_proposal_and_leaves_narrower_tests_alone(self):
        code, _, _ = self.repo.run("observe", "--suite", "unit", "--write")
        self.assertEqual(code, 0)
        self.assertEqual(declared(self.repo.root / "tests/test_wide.py"), ["data/a.yml"])
        self.assertEqual(declared(self.repo.root / "tests/test_narrow_bad.py"), ["data/a.yml"])

    def test_check_fails_each_test_reading_outside_its_inputs_with_the_directive_that_fixes_it(self):
        code, out, _ = self.repo.run("observe", "--suite", "unit", "--check")
        self.assertEqual(code, 1)
        self.assertEqual(fixes(out), {"tests/test_narrow_bad.py": ["data/a.yml", "data/b.yml"], "tests/test_narrow_spawn.py": ["**"]})

    def test_check_passes_once_the_fix_is_declared(self):
        write(self.repo.root / "tests/test_narrow_bad.py", ("data/a.yml", "data/b.yml"))
        self.assertEqual(self.repo.run("observe", "--suite", "unit", "--check", "tests/test_narrow_bad.py")[:2], (0, ""))


class RunnerArgumentsTest(unittest.TestCase):
    def repo(self, value):
        repo = Repo({"data/a.yml": "a: 1\n", "tests/test_wide.py": HEADER + READ_A}, CONFIG.replace('["-q"]', value))
        self.addCleanup(repo.close)
        return repo

    def test_the_suite_runner_arguments_reach_pytest(self):
        with mock.patch.dict(os.environ, {"PYTHONPATH": search_path()}):
            (result,) = observed(self.repo('["-k", "nothing_matches"]'), False).results
        self.assertEqual(set(result.reasons), {"no tests"})

    def test_runner_arguments_that_are_no_strings_exit_2(self):
        self.assertEqual(self.repo("[1]").run("observe", "--suite", "unit")[0], 2)
