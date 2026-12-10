import os
import subprocess
import sys
import unittest
from unittest import mock

from tests.repo import ALL, CONFIG, FILES, Repo


class ConfigGuardTest(unittest.TestCase):
    def test_ledger_inside_the_repository_that_git_does_not_ignore_exits_2(self):
        repo = Repo(FILES, CONFIG.replace(".ledger/ledger.sqlite3", "ledger.sqlite3"))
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

    def test_absolute_python_root_exits_2(self):
        repo = Repo(FILES, CONFIG.replace('python-roots = ["."]', 'python-roots = ["/src"]'))
        self.addCleanup(repo.close)
        code, _, err = repo.run("select", "--suite", "unit")
        self.assertEqual(code, 2)
        self.assertIn("python-roots must be repository-relative", err)

    def test_lint_prints_a_source_whose_name_is_no_utf8(self):
        repo = Repo(FILES, CONFIG)
        self.addCleanup(repo.close)
        (repo.root / "src" / os.fsdecode(b"caf\xe9.py")).write_text("", encoding="utf-8")
        repo.commit("latin-1 source")
        argv = [sys.executable, "-m", "passledger", "-C", str(repo.root), "lint"]
        done = subprocess.run(argv, capture_output=True, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        self.assertEqual(done.returncode, 1)
        self.assertIn(b"src/caf\xe9.py", done.stdout)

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
