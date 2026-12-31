import unittest

from tests._repo import Repo
from tests.enforcement.naming import CONFIG

MIRRORED = f"""{CONFIG}
[[tool.passledger.mirror]]
source = '^src/(?P<dir>(?:.*/)?)(?P<stem>[^/]+)\\.py$'
test = "tests/{{dir}}test_{{stem}}.py"

[tool.pytest.ini_options]
consider_namespace_packages = true
"""


class MirroredSourceTest(unittest.TestCase):
    def test_one_the_option_finds_too_counts_with_its_imports(self):
        files = {"src/app/__init__.py": "import app.core\n", "src/app/core.py": "import settings\n", "src/settings.py": "", "tests/app/test_core.py": ""}
        repo = Repo(files, MIRRORED)
        self.addCleanup(repo.close)
        self.assertEqual(repo.select_after({"src/settings.py": "X = 1\n"}), ["tests/app/test_core.py"])

    def test_one_that_only_another_test_imports_does_not_keep_its_test_running(self):
        files = {"src/calc.py": "import sys\nsys.path.append('x')\n", "tests/test_all.py": "import calc\n", "tests/test_calc.py": ""}
        repo = Repo(files, MIRRORED)
        self.addCleanup(repo.close)
        repo.pass_selected()
        self.assertEqual(repo.select(), ["tests/test_all.py"])
