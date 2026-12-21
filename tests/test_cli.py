import contextlib
import io
import json
import os
import sqlite3
import subprocess
import sys
import unittest
from unittest import mock

from tests.repo import ALL, CONFIG, FILES, Repo


class SelectRecordTest(unittest.TestCase):
    def setUp(self):
        self.repo = Repo(FILES, CONFIG)

    def tearDown(self):
        self.repo.close()

    def record_selected(self, during=None):
        plan = self.repo.root / "build" / "plan.json"
        selected = self.repo.select("--plan", str(plan))
        self.repo.write(during or {})
        report = self.repo.junit("unit.xml", dict.fromkeys(selected, True))
        code, _, err = self.repo.run("record", "--suite", "unit", "--plan", str(plan), str(report))
        return code, err

    def pass_all(self):
        self.assertEqual(self.record_selected()[0], 0)

    def test_first_run_selects_every_test(self):
        self.assertEqual(self.repo.select(), ALL)

    def test_unchanged_rerun_selects_nothing(self):
        self.pass_all()
        self.assertEqual(self.repo.select(), [])

    def test_import_closure_change_selects_its_test(self):
        self.pass_all()
        self.repo.write({"src/util/helper.py": "VALUE = 2\n"})
        self.assertEqual(self.repo.select(), ["tests/test_calc.py"])

    def test_covers_glob_change_selects_its_test(self):
        self.pass_all()
        self.repo.write({"data/a.yml": "a: 2\n"})
        self.assertEqual(self.repo.select(), ["tests/test_other.py"])

    def test_mirrored_source_change_selects_its_test(self):
        self.pass_all()
        self.repo.write({"src/calc.py": "def add(a, b):\n    return b + a\n"})
        self.assertEqual(self.repo.select(), ["tests/XTest.php", "tests/test_calc.py"])

    def test_untracked_covered_file_selects_its_test(self):
        self.pass_all()
        self.repo.write({"data/b.yml": "b: 1\n"})
        self.assertEqual(self.repo.select(), ["tests/test_other.py"])

    def test_global_input_change_selects_every_test(self):
        self.pass_all()
        self.repo.write({"conftest.py": "import os\n"})
        self.assertEqual(self.repo.select(), ALL)

    def test_failed_test_is_selected_again(self):
        plan = self.repo.root / "build" / "plan.json"
        self.repo.select("--plan", str(plan))
        cases = dict.fromkeys(ALL, True) | {"tests/test_calc.py": False}
        report = self.repo.junit("unit.xml", cases)
        self.repo.run("record", "--suite", "unit", "--plan", str(plan), str(report))
        self.assertEqual(self.repo.select(), ["tests/test_calc.py"])

    def test_failure_under_a_passed_fingerprint_revokes_the_pass(self):
        self.pass_all()
        plan = self.repo.root / "build" / "plan.json"
        self.repo.select("--all", "--plan", str(plan))
        report = self.repo.junit("unit.xml", dict.fromkeys(ALL, True) | {"tests/test_calc.py": False})
        self.repo.run("record", "--suite", "unit", "--plan", str(plan), str(report))
        self.assertEqual(self.repo.select(), ["tests/test_calc.py"])

    def test_record_requires_a_plan(self):
        report = self.repo.junit("unit.xml", dict.fromkeys(ALL, True))
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            self.repo.run("record", "--suite", "unit", str(report))

    def test_report_older_than_the_plan_records_nothing(self):
        report = self.repo.junit("unit.xml", dict.fromkeys(ALL, True))
        plan = self.repo.root / "build" / "plan.json"
        self.repo.select("--plan", str(plan))
        os.utime(report, ns=(0, 0))
        code, _, err = self.repo.run("record", "--suite", "unit", "--plan", str(plan), str(report))
        self.assertEqual(code, 1)
        self.assertIn("not newer than the plan", err)
        self.assertEqual(self.repo.select(), ALL)

    def test_stale_report_name_is_escaped(self):
        report = self.repo.junit("unit\x1b[2J.xml", dict.fromkeys(ALL, True))
        plan = self.repo.root / "build" / "plan.json"
        self.repo.select("--plan", str(plan))
        os.utime(report, ns=(0, 0))
        _, _, err = self.repo.run("record", "--suite", "unit", "--plan", str(plan), str(report))
        self.assertIn("unit\\x1b[2J.xml", err)
        self.assertNotIn("\x1b", err)

    def test_plan_that_is_no_object_exits_2(self):
        plan = self.repo.root / "build" / "plan.json"
        self.repo.write({"build/plan.json": "[1, 2]\n"})
        report = self.repo.junit("unit.xml", dict.fromkeys(ALL, True))
        code, _, err = self.repo.run("record", "--suite", "unit", "--plan", str(plan), str(report))
        self.assertEqual(code, 2)
        self.assertIn("is no plan", err)

    def test_symlinked_input_selects_its_test_when_the_target_changes(self):
        (self.repo.root / "src/util/link.py").symlink_to("helper.py")
        self.repo.write({"tests/test_link.py": "from src.util.link import VALUE\n"})
        self.repo.commit("link")
        self.pass_all()
        self.repo.write({"src/util/helper.py": "VALUE = 3\n"})
        self.assertEqual(self.repo.select(), ["tests/test_calc.py", "tests/test_link.py"])

    def test_import_through_a_directory_symlink_selects_its_test_when_the_target_changes(self):
        (self.repo.root / "src/lib").symlink_to("util")
        self.repo.write({"tests/test_dirlink.py": "from src.lib.helper import VALUE\n"})
        self.repo.commit("directory link")
        self.pass_all()
        self.repo.write({"src/util/helper.py": "VALUE = 3\n"})
        self.assertEqual(self.repo.select(), ["tests/test_calc.py", "tests/test_dirlink.py"])

    def test_a_covered_directory_replaced_by_a_link_selects_its_test_when_the_target_changes(self):
        self.repo.write({"other/a.yml": "a: 1\n", "tests/test_tree.py": "# covers: data/**\n"})
        self.repo.commit("tree")
        (self.repo.root / "data/a.yml").unlink()
        (self.repo.root / "data").rmdir()
        (self.repo.root / "data").symlink_to("other")
        self.repo.commit("data becomes a link")
        self.pass_all()
        self.repo.write({"other/a.yml": "a: 2\n"})
        self.assertIn("tests/test_tree.py", self.repo.select())

    def test_import_through_nested_directory_symlinks_selects_its_test_when_the_target_changes(self):
        self.repo.write({"d/mod.py": "VALUE = 1\n", "tests/test_nested.py": "from a.c.mod import VALUE\n"})
        (self.repo.root / "b").mkdir()
        (self.repo.root / "b/c").symlink_to("../d")
        (self.repo.root / "a").symlink_to("b")
        self.repo.commit("nested links")
        self.pass_all()
        self.repo.write({"d/mod.py": "VALUE = 2\n"})
        self.assertEqual(self.repo.select(), ["tests/test_nested.py"])

    def test_executable_bit_change_selects_the_covering_test(self):
        self.pass_all()
        (self.repo.root / "data/a.yml").chmod(0o755)
        self.assertEqual(self.repo.select(), ["tests/test_other.py"])

    def test_change_a_conftest_imports_selects_the_python_tests_below(self):
        self.repo.write({"support/__init__.py": "", "support/db.py": "OK = 1\n", "tests/conftest.py": "import support.db\n"})
        self.repo.commit("conftest import")
        self.pass_all()
        self.repo.write({"support/db.py": "OK = 2\n"})
        self.assertEqual(self.repo.select(), ["tests/test_calc.py", "tests/test_other.py"])

    def test_change_a_sibling_conftest_selects_every_python_test(self):
        self.repo.write({"support/__init__.py": "", "support/db.py": "OK = 1\n", "lib/conftest.py": "import support.db\n"})
        self.repo.commit("sibling conftest")
        self.pass_all()
        self.repo.write({"support/db.py": "OK = 2\n"})
        self.assertEqual(self.repo.select(), ["tests/test_calc.py", "tests/test_other.py"])
        self.pass_all()
        self.repo.write({"lib/conftest.py": "import os\n"})
        self.assertEqual(self.repo.select(), ["tests/test_calc.py", "tests/test_other.py"])

    def test_import_resolves_beside_a_sibling_conftest(self):
        self.repo.write({"lib/conftest.py": "", "lib/helpers.py": "X = 1\n", "tests/test_sess.py": "import helpers\n"})
        self.repo.commit("import beside a sibling conftest")
        self.pass_all()
        self.repo.write({"lib/helpers.py": "X = 2\n"})
        self.assertEqual(self.repo.select(), ["tests/test_sess.py"])

    def test_change_of_any_stored_bytecode_selects_every_python_test(self):
        self.repo.write({"tests/__pycache__/stale.cpython-312.pyc": "\x00one"})
        self.repo.commit("tracked bytecode")
        self.pass_all()
        self.repo.write({"tests/__pycache__/stale.cpython-312.pyc": "\x00two"})
        self.assertEqual(self.repo.select(), ["tests/test_calc.py", "tests/test_other.py"])

    def test_bytecode_cache_python_writes_beside_untracked_selects_nothing(self):
        self.pass_all()
        self.repo.write({"tests/__pycache__/test_calc.cpython-312-pytest-8.3.0.pyc": "\x00one"})
        self.assertEqual(self.repo.select(), [])

    def test_test_with_its_own_stored_bytecode_always_runs(self):
        self.repo.write({"tests/__pycache__/test_calc.cpython-312.pyc": "\x00one"})
        self.repo.commit("tracked bytecode")
        self.pass_all()
        self.assertEqual(self.repo.select(), ["tests/test_calc.py"])

    def test_test_importing_a_compiled_module_always_runs(self):
        self.repo.write({"tests/fast.cpython-312-x86_64-linux-gnu.so": "\x7fELF\x00", "tests/test_fast.py": "import fast\n"})
        self.repo.commit("compiled import")
        self.pass_all()
        self.assertEqual(self.repo.select(), ["tests/test_fast.py"])

    def test_sibling_conftest_import_resolves_from_the_test_sys_path(self):
        self.repo.write({"tests/helpers.py": "X = 1\n", "lib/conftest.py": "import helpers\n"})
        self.repo.commit("sibling conftest import")
        self.pass_all()
        self.repo.write({"tests/helpers.py": "X = 2\n"})
        self.assertEqual(self.repo.select(), ["tests/test_calc.py", "tests/test_other.py"])

    def test_tracked_file_replaced_by_a_directory_selects_its_test(self):
        self.pass_all()
        (self.repo.root / "data/a.yml").unlink()
        self.repo.write({"data/a.yml/inner.txt": "x\n"})
        self.assertEqual(self.repo.select(), ["tests/test_other.py"])

    def test_executable_bit_change_counts_without_core_filemode(self):
        self.repo.git("config", "core.filemode", "false")
        self.pass_all()
        (self.repo.root / "data/a.yml").chmod(0o755)
        self.assertEqual(self.repo.select(), ["tests/test_other.py"])

    def test_change_an_index_flag_hides_from_git_selects_its_test(self):
        for flag in ("--skip-worktree", "--assume-unchanged"):
            with self.subTest(flag):
                self.repo.close()
                self.repo = Repo(FILES, CONFIG)
                self.pass_all()
                self.repo.git("update-index", flag, "src/util/helper.py")
                self.repo.write({"src/util/helper.py": "VALUE = 2\n"})
                self.assertEqual(self.repo.select(), ["tests/test_calc.py"])

    def test_record_skips_tests_whose_inputs_changed_since_the_plan(self):
        _, err = self.record_selected({"src/util/helper.py": "VALUE = 2\n"})
        self.assertIn("inputs changed since the plan, not recorded: tests/test_calc.py", err)
        self.repo.write({"src/util/helper.py": "VALUE = 1\n"})
        self.assertEqual(self.repo.select(), ["tests/test_calc.py"])

    def test_test_python_cannot_parse_always_runs(self):
        self.repo.write({"tests/test_broken.py": "def (:\n"})
        self.repo.commit("broken")
        self.pass_all()
        self.assertEqual(self.repo.select(), ["tests/test_broken.py"])

    def test_record_does_not_call_an_always_run_test_changed(self):
        self.repo.write({"tests/test_broken.py": "def (:\n"})
        self.repo.commit("broken")
        _, err = self.record_selected()
        self.assertNotIn("inputs changed", err)
        self.assertEqual(self.repo.select(), ["tests/test_broken.py"])

    def test_fingerprint_survives_a_checkout_round_trip(self):
        self.pass_all()
        self.repo.git("checkout", "-q", "-b", "other")
        self.repo.write({"data/a.yml": "a: 3\n"})
        self.repo.commit("other")
        self.repo.git("checkout", "-q", "main")
        self.assertEqual(self.repo.select(), [])

    def test_all_selects_every_test_despite_passes(self):
        self.pass_all()
        self.assertEqual(self.repo.select("--all"), ALL)

    def test_scope_limits_the_suite(self):
        self.assertEqual(self.repo.select("tests/test_other.py"), ["tests/test_other.py"])

    def test_unknown_suite_exits_2(self):
        code, _, err = self.repo.run("select", "--suite", "nope")
        self.assertEqual(code, 2)
        self.assertIn("unknown suite", err)

    def test_pass_under_one_suite_does_not_skip_another(self):
        repo = Repo(FILES, CONFIG + '\n[[tool.passledger.suite]]\nname = "again"\ntests = ["tests/**/test_*.py"]\n')
        self.addCleanup(repo.close)
        repo.pass_selected()
        _, out, _ = repo.run("select", "--suite", "again")
        self.assertEqual(out.split(), ["tests/test_calc.py", "tests/test_other.py"])

    def test_scope_resolves_like_a_path(self):
        self.assertEqual(self.repo.select("./tests/test_other.py"), ["tests/test_other.py"])
        self.assertEqual(self.repo.select("."), ALL)

    def test_scope_holding_no_test_exits_2(self):
        code, _, err = self.repo.run("select", "--suite", "unit", "data")
        self.assertEqual(code, 2)
        self.assertIn("matches no test file", err)

    def test_test_path_a_runner_would_split_exits_2(self):
        names = ("tests/test_z.py -ktest_good z.py", "tests/-k/test_x.py", "tests/test_\x7f.py", "tests/test_[a].py", "tests/test_@(a).py")
        for name in names:
            with self.subTest(name):
                self.repo.write({name: "import unittest\n"})
                code, out, err = self.repo.run("select", "--suite", "unit", "--all")
                self.assertEqual((code, out), (2, ""))
                self.assertIn("would split or read as options", err)
                (self.repo.root / name).unlink()

    def test_test_path_a_runner_would_read_as_an_argument_file_exits_2(self):
        self.repo.write({"pyproject.toml": CONFIG.replace('"tests/**/test_*.py"', '"**/test_*.py"'), "@x/test_a.py": ""})
        code, out, err = self.repo.run("select", "--suite", "unit", "--all")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("'@x/test_a.py'", err)

    def test_scope_that_does_not_exist_exits_2(self):
        code, _, err = self.repo.run("select", "--suite", "unit", "tests/test_missing.py")
        self.assertEqual(code, 2)
        self.assertIn("does not exist", err)

    def test_failure_with_changed_inputs_still_revokes_the_plan_fingerprint(self):
        self.pass_all()
        plan = self.repo.root / "build" / "plan.json"
        selected = self.repo.select("--all", "--plan", str(plan))
        self.repo.write({"data/a.yml": "a: 2\n"})
        report = self.repo.junit("unit.xml", {test: test != "tests/test_other.py" for test in selected})
        self.repo.run("record", "--suite", "unit", "--plan", str(plan), str(report))
        self.repo.write({"data/a.yml": "a: 1\n"})
        self.assertEqual(self.repo.select(), ["tests/test_other.py"])

    def test_malformed_pyproject_exits_2(self):
        repo = Repo(FILES, "[tool.passledger\n")
        self.addCleanup(repo.close)
        code, _, err = repo.run("select", "--suite", "unit")
        self.assertEqual(code, 2)
        self.assertIn("no TOML", err)

    def test_scope_outside_the_repository_exits_2(self):
        code, _, err = self.repo.run("select", "--suite", "unit", "/")
        self.assertEqual(code, 2)
        self.assertIn("outside the repository", err)

    def test_covers_value_that_is_no_regular_expression_exits_2(self):
        self.repo.write({"tests/test_bad.py": "# covers: re:(\n"})
        code, _, err = self.repo.run("select", "--suite", "unit")
        self.assertEqual(code, 2)
        self.assertIn("no regular expression", err)

    def test_malformed_report_exits_2_naming_the_report(self):
        plan = self.repo.root / "build" / "plan.json"
        self.repo.select("--plan", str(plan))
        report = self.repo.root / "build" / "cut.xml"
        report.write_text("<testsuite><testcase", encoding="utf-8")
        code, _, err = self.repo.run("record", "--suite", "unit", "--plan", str(plan), str(report))
        self.assertEqual(code, 2)
        self.assertIn(f"{report} is no JUnit XML", err)

    def test_durations_reports_the_last_pass(self):
        self.pass_all()
        _, out, _ = self.repo.run("durations", "tests/test_calc.py")
        self.assertEqual(json.loads(out), {"tests/test_calc.py": 0.5})

    def test_prune_removes_old_rows(self):
        self.pass_all()
        code, _, err = self.repo.run("prune", "--older-than", "0s")
        self.assertEqual(code, 0)
        self.assertIn("pruned 3 rows", err)
        self.assertEqual(self.repo.select(), ALL)

    def test_prune_keeps_rows_younger_than_the_age(self):
        self.pass_all()
        with contextlib.closing(sqlite3.connect(self.repo.root / ".ledger" / "ledger.sqlite3")) as db, db:
            db.execute("UPDATE passes SET passed_at = passed_at - 31 * 86400 WHERE test_path = 'tests/test_calc.py'")
        code, _, err = self.repo.run("prune", "--older-than", "30d")
        self.assertEqual(code, 0)
        self.assertIn("pruned 1 rows", err)
        self.assertEqual(self.repo.select(), ["tests/test_calc.py"])


def proof_config(command):
    return CONFIG.replace("[tool.passledger]\n", f'[tool.passledger]\nbase = "main"\nbase-proof = "{command}"\n', 1)


class BaseProofTest(unittest.TestCase):
    def repo_with_proof(self, command):
        repo = Repo(FILES, proof_config(command))
        repo.git("checkout", "-q", "-b", "feature")
        repo.write({"data/a.yml": "a: 9\n"})
        self.addCleanup(repo.close)
        return repo

    def test_green_base_proves_unchanged_tests(self):
        self.assertEqual(self.repo_with_proof("true").select(), ["tests/test_other.py"])

    def test_red_base_proves_nothing(self):
        self.assertEqual(self.repo_with_proof("false").select(), ALL)

    def test_test_seen_failing_is_not_proven_by_the_base(self):
        repo = self.repo_with_proof("true")
        plan = repo.root / "build" / "plan.json"
        selected = repo.select("--all", "--plan", str(plan))
        report = repo.junit("unit.xml", {test: test != "tests/test_calc.py" for test in selected})
        repo.run("record", "--suite", "unit", "--plan", str(plan), str(report))
        self.assertEqual(repo.select(), ["tests/test_calc.py"])
        repo.run("prune", "--older-than", "0s")
        self.assertIn("tests/test_calc.py", repo.select())

    def test_proof_command_output_stays_out_of_the_selection(self):
        repo = self.repo_with_proof("echo tests/test_calc.py")
        argv = [sys.executable, "-m", "passledger", "-C", str(repo.root), "select", "--suite", "unit"]
        out = subprocess.run(argv, capture_output=True, text=True, check=True).stdout
        self.assertEqual(out.split(), ["tests/test_other.py"])

    def test_proof_command_receives_the_suite(self):
        repo = self.repo_with_proof("sh -c 'test {suite} = $PASSLEDGER_SUITE'")
        self.assertEqual(repo.select(), ["tests/test_other.py"])

    def test_proof_command_with_an_open_quote_exits_2(self):
        code, _, err = self.repo_with_proof("true 'open").run("select", "--suite", "unit")
        self.assertEqual(code, 2)
        self.assertIn("no command line", err)

    def test_proof_command_that_cannot_run_exits_2(self):
        code, _, err = self.repo_with_proof("passledger-no-such-program").run("select", "--suite", "unit")
        self.assertEqual(code, 2)
        self.assertIn("cannot run", err)

    def test_proof_command_does_not_run_for_tests_that_always_run(self):
        repo = self.repo_with_proof("passledger-no-such-program")
        repo.write({"tests/test_broken.py": "def (:\n"})
        plan = repo.root / "build" / "plan.json"
        selected = repo.select("--all", "--plan", str(plan))
        repo.run("record", "--suite", "unit", "--plan", str(plan), str(repo.junit("unit.xml", dict.fromkeys(selected, True))))
        self.assertEqual(repo.select(), ["tests/test_broken.py"])

    def test_proof_command_receives_the_ledger_path(self):
        repo = self.repo_with_proof("sh -c 'test -f $(dirname $PASSLEDGER_DB)/../pyproject.toml'")
        self.assertEqual(repo.select(), ["tests/test_other.py"])

    def test_proof_command_never_receives_a_hook_git_variable(self):
        repo = self.repo_with_proof("sh -c 'test -z $GIT_INDEX_FILE$GIT_DIR'")
        hook = {"GIT_INDEX_FILE": str(repo.root / ".git" / "hook-index"), "GIT_DIR": str(repo.root / ".git")}
        with mock.patch.dict(os.environ, hook):
            self.assertEqual(repo.select(), ["tests/test_other.py"])

    def test_proof_command_receives_the_base_sha(self):
        repo = self.repo_with_proof("git cat-file -e {sha}")
        self.assertEqual(repo.select(), ["tests/test_other.py"])

    def test_deleted_input_is_not_proven_by_the_base(self):
        repo = self.repo_with_proof("true")
        (repo.root / "src/util/helper.py").unlink()
        self.assertEqual(repo.select(), ["tests/test_calc.py", "tests/test_other.py"])

    def test_deleted_directory_link_is_not_proven_by_the_base(self):
        repo = Repo(FILES | {"tests/test_dirlink.py": "from src.lib.helper import VALUE\n"}, proof_config("true"))
        self.addCleanup(repo.close)
        (repo.root / "src/lib").symlink_to("util")
        repo.commit("directory link")
        repo.git("checkout", "-q", "-b", "feature")
        (repo.root / "src/lib").unlink()
        self.assertIn("tests/test_dirlink.py", repo.select())

    def test_deleted_global_input_is_not_proven_by_the_base(self):
        repo = self.repo_with_proof("true")
        (repo.root / "conftest.py").unlink()
        self.assertEqual(repo.select(), ALL)

    def test_changed_configuration_is_not_proven_by_the_base(self):
        repo = self.repo_with_proof("true")
        repo.write({"pyproject.toml": proof_config("true").replace('global = ["conftest.py"]', "global = []")})
        self.assertEqual(repo.select(), ALL)

    def test_changed_configuration_behind_a_link_is_not_proven_by_the_base(self):
        repo = Repo(FILES | {"config/pyproject.toml": proof_config("true")}, proof_config("true"))
        self.addCleanup(repo.close)
        (repo.root / "pyproject.toml").unlink()
        (repo.root / "pyproject.toml").symlink_to("config/pyproject.toml")
        repo.commit("linked configuration")
        repo.git("checkout", "-q", "-b", "feature")
        self.assertEqual(repo.select(), [])
        repo.write({"config/pyproject.toml": proof_config("true").replace('global = ["conftest.py"]', "global = []")})
        self.assertEqual(repo.select(), ALL)


class DefaultRuleTest(unittest.TestCase):
    def repo_with_default(self, rule, files):
        repo = Repo(FILES | files, CONFIG + "\n[[tool.passledger.default]]\n" + rule)
        self.addCleanup(repo.close)
        plan = repo.root / "build" / "plan.json"
        selected = repo.select("--plan", str(plan))
        report = repo.junit("unit.xml", dict.fromkeys(selected, True))
        repo.run("record", "--suite", "unit", "--plan", str(plan), str(report))
        return repo

    def test_default_inputs_apply_only_without_covers(self):
        repo = self.repo_with_default("test = '^tests/'\ninputs = ['docs/**']\n", {"docs/a.md": "a\n"})
        repo.write({"docs/a.md": "b\n"})
        self.assertEqual(repo.select(), ["tests/test_calc.py"])

    def test_default_inputs_take_the_named_groups(self):
        rule = "test = '^tests/test_(?P<stem>[a-z]+)\\.py$'\ninputs = ['data/{stem}.yml']\n"
        repo = self.repo_with_default(rule, {"data/calc.yml": "c: 1\n"})
        repo.write({"data/calc.yml": "c: 2\n"})
        self.assertEqual(repo.select(), ["tests/test_calc.py", "tests/test_other.py"])

    def test_default_without_inputs_exits_2(self):
        repo = Repo(FILES, CONFIG + "\n[[tool.passledger.default]]\ntest = '^tests/'\ninputs = []\n")
        self.addCleanup(repo.close)
        code, _, err = repo.run("select", "--suite", "unit")
        self.assertEqual(code, 2)
        self.assertIn("non-empty list", err)
