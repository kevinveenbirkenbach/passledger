import tempfile
import unittest
from pathlib import Path

from passledger.imports import ImportGraph
from passledger.imports.tree import Tree

CHANGING = {
    "match_class.py": "import sys\nimport types\nmatch sys:\n    case types.ModuleType(path=entries):\n        entries.insert(0, 'extras')\n",
    "match_tuple.py": "import sys\nimport types\nmatch (sys, 1):\n    case (types.ModuleType(path=entries), _):\n        entries.append('extras')\n",
    "site_package.py": "import site\nsite.addpackage('extras', 'x.pth', None)\n",
    "site_packages.py": "import site\nsite.addsitepackages(set())\n",
    "site_user.py": "import site\nsite.addusersitepackages(set())\n",
    "site_main.py": "import site\nsite.main()\n",
    "site_venv.py": "import site\nsite.venv(set())\n",
    "spec_locations.py": "import pkg\npkg.__spec__.submodule_search_locations.append('extras')\n",
    "getattribute.py": "import sys\nsys.__getattribute__('pa' + 'th').insert(0, 'extras')\n",
}
KEEPING = {
    "match_argv.py": "import sys\nmatch sys.argv[1:]:\n    case [str(name)]:\n        print(name)\n",
    "match_request.py": "class Request:\n    path = '/'\nmatch Request():\n    case Request(path='/'):\n        pass\n",
    "site_read.py": "import site\nDIRS = site.getsitepackages()\n",
    "own_main.py": "def main():\n    return 1\nmain()\n",
}


class ImportPathChangeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        files = {**CHANGING, **KEEPING}
        for path, text in files.items():
            (root / path).write_text(text, encoding="utf-8")
        self.graph = ImportGraph(root, Tree(dict.fromkeys(files, "blob"), {}, root, True), (".",))

    def test_a_file_reaching_the_import_path_this_way_is_unparsed(self):
        for path in CHANGING:
            with self.subTest(path):
                self.graph.closure(path, path)
                self.assertIn(path, self.graph.unparsed)

    def test_a_match_or_site_call_that_leaves_the_import_path_stays_parsed(self):
        for path in KEEPING:
            with self.subTest(path):
                self.graph.closure(path, path)
                self.assertNotIn(path, self.graph.unparsed)
