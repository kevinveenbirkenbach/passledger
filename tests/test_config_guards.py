import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.repo import ALL, CONFIG, FILES, Repo


class ConfigGuardTest(unittest.TestCase):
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

    def test_base_proof_that_is_no_string_exits_2(self):
        config = CONFIG.replace("[tool.passledger]\n", '[tool.passledger]\nbase = "main"\nbase-proof = ["true"]\n', 1)
        repo = Repo(FILES, config)
        self.addCleanup(repo.close)
        code, _, err = repo.run("select", "--suite", "unit")
        self.assertEqual(code, 2)
        self.assertIn("base-proof must be a string", err)
