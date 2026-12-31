import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest import TestCase, mock

from passledger.cli import main
from passledger.config import load
from passledger.ledger import Ledger
from tests._repo import ALL, CONFIG, FILES, Repo


class ConfigGuardTest(TestCase):
    def test_ledger_inside_the_repository_that_git_does_not_ignore_exits_2(self):
        repo = Repo(FILES, CONFIG.replace(".ledger/ledger.sqlite3", "ledger.sqlite3"))
        self.addCleanup(repo.close)
        code, _, err = repo.run("select", "--suite", "unit")
        self.assertEqual(code, 2)
        self.assertIn("must be a path git ignores", err)

    def test_ledger_spelled_as_pathspec_magic_is_checked_literally(self):
        repo = Repo(FILES, CONFIG.replace(".ledger/ledger.sqlite3", ":.ledger/ledger.sqlite3"))
        self.addCleanup(repo.close)
        code, _, err = repo.run("select", "--suite", "unit")
        self.assertEqual(code, 2)
        self.assertIn("must be a path git ignores", err)

    def test_ledger_whose_wal_file_git_does_not_ignore_exits_2(self):
        files = FILES | {".gitignore": ".ledger/\nbuild/\nledger.sqlite3\n"}
        repo = Repo(files, CONFIG.replace(".ledger/ledger.sqlite3", "ledger.sqlite3"))
        self.addCleanup(repo.close)
        code, _, err = repo.run("select", "--suite", "unit")
        self.assertEqual(code, 2)
        self.assertIn("-wal", err)

    def test_ledger_from_the_environment_inside_the_repository_must_be_ignored(self):
        repo = Repo(FILES, CONFIG)
        self.addCleanup(repo.close)
        with mock.patch.dict(os.environ, {"PASSLEDGER_DB": "ledger.sqlite3"}):
            code, _, err = repo.run("select", "--suite", "unit")
        self.assertEqual(code, 2)
        self.assertIn("must be a path git ignores", err)

    def test_a_plan_that_names_half_a_character_is_shown_escaped(self):
        repo = Repo(FILES, CONFIG)
        self.addCleanup(repo.close)
        repo.write({"build/plan.json": '{"\\ud800": "x"}\n'})
        code, _, err = repo.run("record", "--suite", "unit", "--plan", str(repo.root / "build/plan.json"), str(repo.junit("unit.xml", {})))
        self.assertEqual(code, 0)
        self.assertIn("not recorded: \\ud800", err)

    def test_a_test_path_that_turns_the_direction_of_the_text_exits_2(self):
        repo = Repo(FILES | {"tests/test_\u202ea.py": ""}, CONFIG)
        self.addCleanup(repo.close)
        code, out, _ = repo.run("select", "--suite", "unit")
        self.assertEqual((code, out), (2, ""))

    def test_a_test_path_with_a_mark_of_a_right_to_left_script_is_selected(self):
        path = "tests/test_\u200f\u05d0.py"
        repo = Repo(FILES | {path: ""}, CONFIG)
        self.addCleanup(repo.close)
        self.assertIn(path, repo.select())

    def test_a_template_field_that_is_more_than_a_group_exits_2(self):
        cases = (
            ("{stem:>9}", "neither snake nor pascal"),
            ("{stem.__doc__}", "stem.__doc__"),
            ("{stem!r}", "takes no conversion"),
            ("{stem:{dir}}", "names another field"),
        )
        for field, reason in cases:
            with self.subTest(field):
                repo = Repo(FILES, CONFIG.replace("test_{stem}.py", f"test_{field}.py"))
                self.addCleanup(repo.close)
                code, _, err = repo.run("lint")
                self.assertEqual(code, 2)
                self.assertIn(reason, err)

    def test_an_unknown_argument_is_shown_escaped(self):
        argv = [sys.executable, "-m", "passledger", "select", "--suite", "unit", "-x\n::error::a"]
        done = subprocess.run(argv, capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 2)
        self.assertIn("-x\\x0a::error::a", done.stderr)

    def test_suite_that_is_no_table_exits_2(self):
        repo = Repo(FILES, '[tool.passledger]\nledger = ".ledger/ledger.sqlite3"\nsuite = ["tests/**"]\n')
        self.addCleanup(repo.close)
        code, _, err = repo.run("select", "--suite", "unit")
        self.assertEqual(code, 2)
        self.assertIn("wrong type", err)

    def test_pytest_pythonpath_joins_the_python_roots(self):
        cases = (
            ("[tool.pytest.ini_options]", '["src", "../outside"]', "src"),
            ("[tool.pytest]", '["src", "../outside"]', "src"),
            ("[tool.pytest.ini_options]", "\"'my src' ../outside\"", "my src"),
        )
        for table, value, root in cases:
            with self.subTest(table=table, value=value):
                files = FILES | {f"{root}/mypkg/__init__.py": "", f"{root}/mypkg/helpers.py": "X = 1\n", "tests/test_mod.py": "from mypkg.helpers import X\n"}
                repo = Repo(files, CONFIG + f"\n{table}\npythonpath = {value}\n")
                self.addCleanup(repo.close)
                repo.pass_selected()
                repo.write({f"{root}/mypkg/helpers.py": "X = 2\n"})
                self.assertIn("tests/test_mod.py", repo.select())

    def test_unbalanced_quote_in_pytest_pythonpath_exits_2(self):
        repo = Repo(FILES, CONFIG + "\n[tool.pytest.ini_options]\npythonpath = \"'src\"\n")
        self.addCleanup(repo.close)
        code, _, err = repo.run("select", "--suite", "unit")
        self.assertEqual(code, 2)
        self.assertIn("pytest pythonpath cannot be split", err)

    def test_absolute_python_root_exits_2(self):
        repo = Repo(FILES, CONFIG.replace('python-roots = ["."]', 'python-roots = ["/src"]'))
        self.addCleanup(repo.close)
        code, _, err = repo.run("select", "--suite", "unit")
        self.assertEqual(code, 2)
        self.assertIn("python-roots must be repository-relative", err)

    def test_lint_escapes_the_bytes_of_a_source_name_that_is_no_utf8(self):
        repo = Repo(FILES, CONFIG)
        self.addCleanup(repo.close)
        (repo.root / "src" / os.fsdecode(b"\x9b2J.py")).write_text("", encoding="utf-8")
        repo.commit("latin-1 source")
        argv = [sys.executable, "-m", "passledger", "-C", str(repo.root), "lint"]
        done = subprocess.run(argv, capture_output=True, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        self.assertEqual(done.returncode, 1)
        self.assertIn(b"src/\\x9b2J.py", done.stdout)
        self.assertNotIn(b"\x9b", done.stdout)

    def test_select_escapes_a_path_argument_in_its_error(self):
        repo = Repo(FILES, CONFIG)
        self.addCleanup(repo.close)
        code, _, err = repo.run("select", "--suite", "unit", "gone\x1b]0;title\x07.py")
        self.assertEqual(code, 2)
        self.assertIn("gone\\x1b]0;title\\x07.py does not exist", err)
        self.assertNotIn("\x1b", err)

    def test_git_failure_names_the_reason_git_gives(self):
        outside = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, outside)
        argv = [sys.executable, "-m", "passledger", "-C", str(outside), "lint"]
        done = subprocess.run(argv, capture_output=True, text=True, env={**os.environ, "GIT_CEILING_DIRECTORIES": str(outside.parent), "LC_ALL": "C"})
        self.assertEqual(done.returncode, 2)
        self.assertIn("not a git repository", done.stderr)

    def test_lint_escapes_control_characters_of_a_path(self):
        repo = Repo(FILES, CONFIG)
        self.addCleanup(repo.close)
        repo.write({"src/bad\x1b[2Jname.py": ""})
        code, out, _ = repo.run("lint")
        self.assertEqual(code, 1)
        self.assertIn("src/bad\\x1b[2Jname.py", out)
        self.assertNotIn("\x1b", out)

    def test_input_whose_name_is_no_utf8_is_hashed(self):
        repo = Repo(FILES, CONFIG.replace('global = ["conftest.py"]', 'global = ["conftest.py", "data/**"]'))
        self.addCleanup(repo.close)
        (repo.root / "data" / os.fsdecode(b"caf\xe9.txt")).write_text("one", encoding="utf-8")
        repo.commit("latin-1 name")
        self.assertEqual(repo.select(), ALL)

    def test_base_that_looks_like_an_option_exits_2(self):
        config = CONFIG.replace("[tool.passledger]\n", '[tool.passledger]\nbase = "--all"\n', 1)
        repo = Repo(FILES, config)
        self.addCleanup(repo.close)
        code, _, err = repo.run("select", "--suite", "unit")
        self.assertEqual(code, 2)
        self.assertIn("must be a git ref", err)

    def test_a_null_byte_in_a_python_root_a_base_or_a_base_proof_exits_2(self):
        proof = '[tool.passledger]\nbase = "main"\nbase-proof = "tr\\u0000ue"\n'
        configs = {
            "python-roots": CONFIG.replace('python-roots = ["."]', 'python-roots = ["sr\\u0000c"]'),
            "base": CONFIG.replace("[tool.passledger]\n", '[tool.passledger]\nbase = "ma\\u0000in"\nbase-proof = "true"\n'),
            "pythonpath": CONFIG + '\n[tool.pytest.ini_options]\npythonpath = ["sr\\u0000c"]\n',
            "base-proof": CONFIG.replace("[tool.passledger]\n", proof, 1),
        }
        for name, config in configs.items():
            with self.subTest(name):
                repo = Repo(FILES, config)
                self.addCleanup(repo.close)
                code, _, err = repo.run("select", "--suite", "unit")
                self.assertEqual(code, 2, err)

    def test_a_suite_name_is_escaped_in_the_summaries(self):
        config = CONFIG.replace('name = "unit"', 'name = "u\\u001b[2Jnit"')
        repo = Repo(FILES, config)
        self.addCleanup(repo.close)
        plan = repo.root / "build" / "plan.json"
        selected = repo.run("select", "--suite", "u\x1b[2Jnit", "--plan", str(plan))
        report = repo.junit("unit.xml", dict.fromkeys(ALL, True))
        recorded = repo.run("record", "--suite", "u\x1b[2Jnit", "--plan", str(plan), str(report))
        for code, _, err in (selected, recorded):
            self.assertEqual(code, 0, err)
            self.assertIn("u\\x1b[2Jnit", err)
            self.assertNotIn("\x1b", err)

    def test_a_selected_path_pytest_would_read_as_a_node_id_exits_2(self):
        repo = Repo(FILES | {"tests/test_a::b.py": ""}, CONFIG)
        self.addCleanup(repo.close)
        code, _, err = repo.run("select", "--suite", "unit")
        self.assertEqual(code, 2)
        self.assertIn("tests/test_a::b.py", err)

    def test_a_plan_nested_too_deep_exits_2(self):
        repo = Repo(FILES, CONFIG)
        self.addCleanup(repo.close)
        repo.write({"build/plan.json": "[" * 100000 + "]" * 100000})
        report = repo.junit("unit.xml", dict.fromkeys(ALL, True))
        plan = repo.root / "build" / "plan.json"
        code, _, err = repo.run("record", "--suite", "unit", "--plan", str(plan), str(report))
        self.assertEqual(code, 2)
        self.assertIn("is no plan", err)

    def test_a_ledger_inside_the_repository_under_another_spelling_must_be_ignored(self):
        repo = Repo(FILES, CONFIG)
        self.addCleanup(repo.close)
        spelled = str(repo.root.resolve()).upper()

        def same(one, other):
            return os.fspath(one).lower() == os.fspath(other).lower()

        with mock.patch.dict(os.environ, {"PASSLEDGER_DB": f"{spelled}/ledger.sqlite3"}):
            with mock.patch("os.path.samefile", same):
                code, _, err = repo.run("select", "--suite", "unit")
        self.assertEqual(code, 2)
        self.assertIn("must be a path git ignores", err)

    def test_an_age_too_long_to_count_is_refused(self):
        repo = Repo(FILES, CONFIG)
        self.addCleanup(repo.close)
        with self.assertRaises(SystemExit) as raised, contextlib.redirect_stderr(io.StringIO()) as err:
            main(["-C", str(repo.root), "prune", "--older-than", "9" * 400 + "d"])
        self.assertEqual(raised.exception.code, 2)
        self.assertIn("longer than any age", err.getvalue())

    def test_a_failure_marked_after_the_plan_keeps_a_pass_from_being_recorded(self):
        repo = Repo(FILES, CONFIG)
        self.addCleanup(repo.close)
        plan = repo.root / "build" / "plan.json"
        repo.select("--plan", str(plan))
        fingerprint = json.loads(plan.read_text(encoding="utf-8"))["tests/test_calc.py"]
        ledger = Ledger(repo.root / ".ledger" / "ledger.sqlite3")
        ledger.revoke([fingerprint])
        ledger.close()
        earlier = time.time() - 60
        os.utime(plan, (earlier, earlier))
        report = repo.junit("unit.xml", dict.fromkeys(ALL, True))
        code, _, err = repo.run("record", "--suite", "unit", "--plan", str(plan), str(report))
        self.assertEqual(code, 0, err)
        self.assertEqual(repo.select(), ["tests/test_calc.py"])

    def test_a_relative_cache_home_is_ignored(self):
        repo = Repo(FILES, CONFIG.replace('ledger = ".ledger/ledger.sqlite3"\n', ""))
        self.addCleanup(repo.close)
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": "relative/cache"}):
            os.environ.pop("PASSLEDGER_DB", None)
            ledger = load(repo.root).ledger
        self.assertTrue(ledger.is_absolute())
        self.assertEqual(ledger, Path.home() / ".cache" / "passledger" / "ledger.sqlite3")

    def test_base_proof_that_is_no_string_exits_2(self):
        config = CONFIG.replace("[tool.passledger]\n", '[tool.passledger]\nbase = "main"\nbase-proof = ["true"]\n', 1)
        repo = Repo(FILES, config)
        self.addCleanup(repo.close)
        code, _, err = repo.run("select", "--suite", "unit")
        self.assertEqual(code, 2)
        self.assertIn("base-proof must be a string", err)
