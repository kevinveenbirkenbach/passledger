import os
from unittest import TestCase, mock

from tests._repo import Repo
from tests.enforcement.naming import CONFIG

OPTIONS = {
    "one word": "addopts = '--import-mode=append'",
    "two words": "addopts = ['--import-mode', 'append']",
}
FILES = {"src/other.py": "", "tests/app/__init__.py": "", "tests/app/test_a.py": "", "tests/test_b.py": ""}
APPEARING = {
    "src/app/__init__.py": ["tests/app/test_a.py"],
    "src/app.py": ["tests/app/test_a.py"],
    "src/test_b.py": ["tests/test_b.py"],
}


class AppendModeTest(TestCase):
    def assert_appearing_selects(self, config, expected):
        for path, selected in expected.items():
            with self.subTest(path):
                repo = Repo(FILES, config)
                self.addCleanup(repo.close)
                self.assertEqual(repo.select_after({path: ""}), selected)

    def test_a_module_that_takes_the_name_of_a_test_selects_it(self):
        for name, option in OPTIONS.items():
            with self.subTest(name):
                self.assert_appearing_selects(f"{CONFIG}\n[tool.pytest.ini_options]\n{option}\n", APPEARING)

    def test_the_mode_counts_from_the_environment(self):
        with mock.patch.dict(os.environ, {"PYTEST_ADDOPTS": "--import-mode append"}):
            self.assert_appearing_selects(CONFIG, APPEARING)

    def test_without_the_mode_such_a_module_is_no_input(self):
        self.assert_appearing_selects(CONFIG, dict.fromkeys(APPEARING, []))
