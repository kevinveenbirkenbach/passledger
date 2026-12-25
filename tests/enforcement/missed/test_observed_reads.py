import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.observe.fixtures import CONFIG, DATA, HEADER, observed, search_path
from tests.repo import Repo

PLUGIN = """
import os
import shutil
import threading

import pytest


def look(path, done):
    os.stat(path)
    done.release()


def pytest_collection_finish(session):
    if session.items[0].name == "test_outside":
        thread = threading.Thread(target=(session.config.rootpath / "data" / "a.yml").read_text)
        thread.start()
        thread.join()


def pytest_sessionfinish(session):
    if session.items[0].name == "test_finished":
        (session.config.rootpath / "data" / "a.yml").read_text()


@pytest.fixture
def copied(request, tmp_path):
    return shutil.copytree(request.path.parents[1] / "data", tmp_path / "data")
"""
A = '(ROOT / "data" / "a.yml")'
THREADS = {
    "pool": f"from concurrent.futures import ThreadPoolExecutor\n\n\ndef test_pool():\n    with ThreadPoolExecutor() as pool:\n        assert list(pool.map(pathlib.Path.read_text, [{A}]))\n",
    "pool_stat": f"from concurrent.futures import ThreadPoolExecutor\n\n\ndef test_pool_stat():\n    with ThreadPoolExecutor() as pool:\n        assert list(pool.map(os.path.getsize, [{A}]))\n",
    "to_thread": f"import asyncio\n\n\ndef test_to_thread():\n    assert asyncio.run(asyncio.to_thread({A}.read_text))\n",
    "target": f'import shutil\nimport threading\n\n\ndef test_target(tmp_path):\n    thread = threading.Thread(target=shutil.copyfile, args=({A}, tmp_path / "b"))\n    thread.start()\n    thread.join()\n',
    "bare": f"import _thread\n\nimport copying\n\n\ndef test_bare():\n    done = _thread.allocate_lock()\n    done.acquire()\n    _thread.start_new_thread(copying.look, ({A}, done))\n    assert done.acquire(timeout=60)\n",
}
PROCESS = (
    "import subprocess\nimport threading\n\n\ndef test_process():\n"
    '    thread = threading.Thread(target=subprocess.run, args=([sys.executable, "--version"],))\n    thread.start()\n    thread.join()\n'
)
FIXTURE = 'def test_fixture(copied):\n    assert (copied / "a.yml").read_text()\n'
EXPECTED = {
    **dict.fromkeys([*THREADS, "outside"], ("data/a.yml",)),
    "finished": ("tests/test_finished.py",),
    "fixture": ("data/**",),
}


class ObservedReadsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        Path(folder.name, "copying.py").write_text(PLUGIN, encoding="utf-8")
        empty = {name: f"def test_{name}():\n    pass\n" for name in ("outside", "finished")}
        bodies = THREADS | empty | {"process": PROCESS, "fixture": FIXTURE}
        files = {f"tests/test_{name}.py": HEADER + body for name, body in bodies.items()}
        repo = Repo(DATA | files, CONFIG.replace('["-q"]', '["-q", "-p", "copying"]'))
        cls.addClassCleanup(repo.close)
        with mock.patch.dict(os.environ, {"PYTHONPATH": search_path(folder.name)}):
            cls.results = {Path(result.test).stem.removeprefix("test_"): result for result in observed(repo, False).results}

    def assert_proposed(self, names):
        for name in names:
            with self.subTest(name):
                self.assertEqual((self.results[name].reasons, self.results[name].values), ({}, EXPECTED[name]))

    def test_what_a_library_function_reads_in_a_thread_is_proposed(self):
        self.assert_proposed(THREADS)

    def test_a_thread_of_a_plugin_outside_every_case_is_proposed(self):
        self.assert_proposed(["outside"])

    def test_what_a_plugin_reads_after_the_last_case_is_not_proposed(self):
        self.assert_proposed(["finished"])

    def test_a_process_a_library_function_starts_in_a_thread_is_unrecordable(self):
        self.assertIn("process", self.results["process"].reasons)

    def test_what_a_fixture_of_an_installed_plugin_reads_is_proposed(self):
        self.assert_proposed(["fixture"])
