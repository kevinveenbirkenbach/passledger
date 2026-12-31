import os
from unittest import TestCase, mock

from tests._repo import Repo
from tests.observe._fixtures import CONFIG, HEADER, observed, search_path

READ = 'def test_read():\n    assert (ROOT / "data" / "a.yml").read_text()\n'
FILES = {
    "data/a.yml": "a: 1\n",
    "tests/test_wide.py": HEADER + READ,
    "tests/test_reasoned.py": "# covers: ** reason: it reads whatever the tree holds\n" + HEADER + READ,
}


class ObserveReasonTest(TestCase):
    def test_observe_passes_over_a_test_file_whose_covers_line_gives_a_reason(self):
        repo = Repo(FILES, CONFIG)
        self.addCleanup(repo.close)
        with mock.patch.dict(os.environ, {"PYTHONPATH": search_path()}):
            observation = observed(repo, False)
        self.assertEqual(([result.test for result in observation.results], observation.passed_over), (["tests/test_wide.py"], ("tests/test_reasoned.py",)))
