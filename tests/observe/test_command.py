import contextlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from passledger.observe.write import write
from passledger.patterns import DIRECTIVE, declared
from tests.observe.fixtures import CONFIG, HEADER, observed, search_path
from tests.repo import Repo

NARROW = "# covers: data/a.yml\n"
READ_A = 'def test_read_a():\n    assert (ROOT / "data" / "a.yml").read_text()\n'
READ_B = 'def test_read_b():\n    assert (ROOT / "data" / "b.yml").read_text()\n'
SPAWN = 'import subprocess\n\n\ndef test_spawn():\n    subprocess.run([sys.executable, "--version"], check=True, capture_output=True)\n'
UNCONFIGURE_READ = 'import pathlib\n\n\ndef pytest_unconfigure(config):\n    assert (pathlib.Path(__file__).parents[1] / "data" / "b.yml").read_text()\n'
EXIT_AFTER_CLEANUP = "import os\n\n\ndef pytest_configure(config):\n    config.add_cleanup(lambda: os._exit(3))\n"
GLOB_WALK = (
    'def test_walk():\n    sys.audit("passledger.glob", ("data/*.yml",))\n    try:\n'
    '        assert os.listdir(ROOT / "data")\n    finally:\n        sys.audit("passledger.glob.end")\n'
)
GLOB_COVERS = {"same": "data/*.yml", "tree": "data/**", "unrelated": "data/a.yml"}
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


class GlobCheckTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.dict(os.environ, {"PYTHONPATH": search_path()}))
        files = {f"tests/test_{name}.py": f"# covers: {value}\n" + HEADER + GLOB_WALK for name, value in GLOB_COVERS.items()}
        self.repo = Repo({"data/a.yml": "a: 1\n", "data/b.yml": "b: 1\n", **files}, CONFIG)
        self.addCleanup(self.repo.close)

    def test_check_fails_only_the_test_whose_inputs_hold_no_announced_glob(self):
        code, out, _ = self.repo.run("observe", "--suite", "unit", "--check")
        self.assertEqual(code, 1)
        self.assertEqual(fixes(out), {"tests/test_unrelated.py": ["data/*.yml", "data/a.yml"]})
        self.assertIn("reads outside its inputs: data/*.yml;", out)


class OutsideTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.dict(os.environ, {"PYTHONPATH": search_path()}))
        self.repo = Repo({"data/a.yml": "a: 1\n", "tests/test_wide.py": HEADER + READ_A}, CONFIG)
        self.addCleanup(self.repo.close)

    def test_a_test_file_linked_outside_the_repository_is_neither_run_nor_written(self):
        target = Path(self.enterContext(tempfile.TemporaryDirectory())) / "test_ext.py"
        target.write_text(HEADER + READ_A, encoding="utf-8")
        (self.repo.root / "tests/test_ext.py").symlink_to(target)
        self.repo.commit("link")
        code, out, _ = self.repo.run("observe", "--suite", "unit", "--write")
        self.assertEqual((code, out.splitlines()), (0, ["tests/test_wide.py: covers: data/a.yml"]))
        self.assertEqual(target.read_text(encoding="utf-8"), HEADER + READ_A)

    def test_a_relative_import_path_is_read_from_the_caller_and_handed_on_from_the_root(self):
        self.repo.write({"lib/helper.py": "VALUE = 1\n", "tests/test_wide.py": "import helper\n" + HEADER + READ_A})
        self.repo.commit("helper")
        self.enterContext(contextlib.chdir(self.repo.root / "tests"))
        with mock.patch.dict(os.environ, {"PYTHONPATH": os.pathsep.join(["../lib", search_path()])}):
            (result,) = observed(self.repo, False).results
        self.assertEqual(result.reasons, {})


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

    def test_runner_arguments_that_call_no_case_leave_the_test_unrecordable(self):
        with mock.patch.dict(os.environ, {"PYTHONPATH": search_path()}):
            (result,) = observed(self.repo('["--collect-only"]'), False).results
        self.assertIn("no calls", result.reasons)


class SessionEndTest(unittest.TestCase):
    def result(self, conftest):
        repo = Repo({"data/a.yml": "a: 1\n", "data/b.yml": "b: 1\n", "tests/test_wide.py": HEADER + READ_A, "tests/conftest.py": conftest}, CONFIG)
        self.addCleanup(repo.close)
        with mock.patch.dict(os.environ, {"PYTHONPATH": search_path()}):
            (result,) = observed(repo, False).results
        return result

    def test_a_read_of_a_conftest_unconfigure_hook_is_recorded(self):
        self.assertEqual(self.result(UNCONFIGURE_READ).values, ("data/a.yml", "data/b.yml"))

    def test_an_exit_status_beyond_the_reported_one_leaves_the_test_unrecordable(self):
        self.assertIn("error", self.result(EXIT_AFTER_CLEANUP).reasons)
