import os
import unittest
from unittest import mock

from passledger.patterns import declared
from tests.observe.fixtures import CONFIG, HEADER, search_path
from tests.repo import Repo

READS = HEADER + 'def test_beside():\n    assert (pathlib.Path(__file__).parent / "data.txt").read_text()\n'
STARTS = 'import subprocess\n\n\ndef test_process():\n    if "/a/" in __file__:\n        subprocess.run(["true"], check=True)\n'


NARROW = "[[tool.passledger.default]]\ntest = '^tests/a/'\ninputs = [\"tests/a/**\"]\n\n[[tool.passledger.default]]"


class LinkedWriteTest(unittest.TestCase):
    def write(self, body, config):
        files = {"tests/a/data.txt": "a\n", "tests/b/data.txt": "b\n", "tests/b/test_target.py": body}
        repo = Repo(files, config)
        self.addCleanup(repo.close)
        (repo.root / "tests/a/test_link.py").symlink_to("../b/test_target.py")
        repo.commit("link")
        with mock.patch.dict(os.environ, {"PYTHONPATH": search_path()}):
            code, _, err = repo.run("observe", "--suite", "unit", "--write")
        self.assertEqual(code, 0, err)
        return declared(repo.root / "tests/b/test_target.py")

    def test_a_file_two_tests_share_takes_the_values_of_both(self):
        self.assertEqual(self.write(READS, CONFIG), ["tests/a/data.txt", "tests/b/data.txt"])

    def test_a_file_shared_with_an_unrecordable_test_takes_none(self):
        self.assertEqual(self.write(READS + STARTS, CONFIG), [])

    def test_a_file_shared_with_a_test_whose_default_rule_is_narrower_takes_none(self):
        self.assertEqual(self.write(READS, CONFIG.replace("[[tool.passledger.default]]", NARROW)), [])
