import unittest

from tests._repo import Repo

CONFIG = """
[tool.passledger]
ledger = ".ledger/ledger.sqlite3"

[[tool.passledger.suite]]
name = "unit"
tests = ["tests/**/test_*.py"]

[[tool.passledger.default]]
test = '^tests/roles/(?P<role>[^/]+)/'
inputs = ["roles/{role}/**"]
"""

FILES = {
    "roles/web/tasks/main.yml": "",
    "tests/roles/web/test_web.py": "",
    "tests/roles/gone/test_gone.py": "",
    "tests/roles/gone/test_covered.py": "# covers: roles/web/**\n",
    "tests/test_plain.py": "",
}


class DefaultInputsTest(unittest.TestCase):
    def setUp(self):
        self.repo = Repo(FILES, CONFIG)
        self.addCleanup(self.repo.close)

    def lint(self):
        code, out, _ = self.repo.run("lint")
        return code, [line.split(": ", 1)[0] for line in out.splitlines()]

    def test_a_default_rule_whose_inputs_match_no_file_fails_its_test(self):
        self.assertEqual(self.lint(), (1, ["tests/roles/gone/test_gone.py"]))

    def test_an_input_field_follows_the_rules_of_a_mirror_field(self):
        for field, code in (("{role:snake}", 0), ("{role:s}", 2), ("{role!s}", 2)):
            with self.subTest(field):
                repo = Repo(FILES, CONFIG.replace("{role}", field))
                self.addCleanup(repo.close)
                self.assertEqual(repo.run("select", "--suite", "unit")[0], code)

    def test_a_folder_name_turns_no_glob_into_a_regular_expression(self):
        repo = Repo({"re:web/main.yml": "", "tests/roles/re:web/test_web.py": ""}, CONFIG.replace("roles/{role}/**", "{role}/main.yml"))
        self.addCleanup(repo.close)
        code, _, err = repo.run("select", "--suite", "unit")
        self.assertEqual(code, 2)
        self.assertIn("regular expression", err)

    def test_the_same_rule_passes_once_its_inputs_match_a_file(self):
        self.repo.write({"roles/gone/tasks/main.yml": ""})
        self.assertEqual(self.lint(), (0, []))
