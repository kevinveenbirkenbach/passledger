import os
import unittest
from unittest import mock

from tests.repo import CONFIG, GIT_ENV, Repo

POINTER = "version https://git-lfs.github.com/spec/v1\noid sha256:0\nsize 3\n"
BASE = CONFIG.replace("python-roots", 'base = "main"\nbase-proof = "true"\npython-roots')
FILES = {"conftest.py": "", "tests/test_a.py": "# covers: data/**\n", ".gitattributes": "data/*.bin filter=lfs\n"}


class LfsPointerTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.dict(os.environ, GIT_ENV))

    def repository(self, config):
        repo = Repo(FILES, config)
        self.addCleanup(repo.close)
        (repo.root / ".git" / "pointer").write_text(POINTER, encoding="utf-8")
        repo.git("config", "filter.lfs.clean", "cat .git/pointer")
        repo.write({"data/a.bin": "one"})
        repo.commit("a file whose blob is its pointer")
        return repo

    def test_a_file_replaced_by_its_pointer_selects_its_test(self):
        repo = self.repository(CONFIG)
        repo.pass_selected()
        self.assertEqual(repo.select(), [])
        repo.write({"data/a.bin": POINTER})
        self.assertEqual(repo.git("hash-object", "data/a.bin"), repo.git("rev-parse", "HEAD:data/a.bin"))
        self.assertEqual(repo.select(), ["tests/test_a.py"])
        repo.pass_selected()
        self.assertEqual(repo.select(), [])

    def test_the_base_never_proves_a_test_that_reads_a_pointer(self):
        repo = self.repository(BASE)
        self.assertEqual(repo.select(), [])
        repo.write({"data/a.bin": POINTER})
        self.assertEqual(repo.select(), ["tests/test_a.py"])

    def test_a_pipe_in_place_of_the_file_never_blocks(self):
        repo = self.repository(CONFIG)
        repo.pass_selected()
        (repo.root / "data/a.bin").unlink()
        os.mkfifo(repo.root / "data/a.bin")
        self.assertEqual(repo.select(), ["tests/test_a.py"])
