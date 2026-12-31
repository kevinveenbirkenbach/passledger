import unittest

from tests._repo import Repo

CONFIG = """
[tool.passledger]
ledger = ".ledger/ledger.sqlite3"

[[tool.passledger.suite]]
name = "unit"
tests = ["tests/**/test_*.py"]
require-covers = true

[[tool.passledger.mirror]]
source = '^src/(?P<stem>[^/]+)\\.py$'
test = "tests/test_{stem}.py"

[[tool.passledger.default]]
test = '^tests/'
inputs = ["**"]
"""

FILES = {
    "data/x.yml": "x: 1\n",
    "src/mirrored.py": "",
    "src/narrowed.py": "",
    "tests/test_mirrored.py": "",
    "tests/test_narrowed.py": "# covers: data/x.yml\n",
    "tests/test_star.py": "# covers: **\n",
    "tests/test_globstar.py": "# covers: **/*\n",
    "tests/test_anything.py": "# covers: re:.*\n",
    "tests/test_start.py": "# covers: re:^\n",
    "tests/test_reasoned.py": "# covers: ** reason: it walks the whole tree\n",
    "tests/test_unreasoned.py": "# covers: ** reason:\n",
    "tests/test_narrow.py": "# covers: data/x.yml\n",
}


def lint(config):
    repo = Repo(FILES, config)
    try:
        code, out, _ = repo.run("lint")
    finally:
        repo.close()
    return code, [line.split(": ", 1)[0] for line in out.splitlines()]


class RequireCoversTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.code, cls.failing = lint(CONFIG)

    def test_values_that_match_every_path_fail(self):
        for name in ("star", "globstar", "anything", "start"):
            with self.subTest(name):
                self.assertIn(f"tests/test_{name}.py", self.failing)

    def test_a_mirrored_source_does_not_narrow_a_default_of_every_file(self):
        self.assertIn("tests/test_mirrored.py", self.failing)

    def test_a_mirrored_source_with_narrower_covers_passes(self):
        self.assertNotIn("tests/test_narrowed.py", self.failing)

    def test_a_reason_lets_every_file_pass_but_an_empty_one_does_not(self):
        self.assertNotIn("tests/test_reasoned.py", self.failing)
        self.assertIn("tests/test_unreasoned.py", self.failing)

    def test_narrower_covers_pass(self):
        self.assertNotIn("tests/test_narrow.py", self.failing)

    def test_lint_fails_once_per_failing_test_file(self):
        self.assertEqual((self.code, len(self.failing)), (1, 6))

    def test_without_require_covers_the_same_tree_passes(self):
        self.assertEqual(lint(CONFIG.replace("require-covers = true\n", "")), (0, []))
