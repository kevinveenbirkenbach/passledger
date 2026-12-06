import tempfile
import unittest
from pathlib import Path

from passledger.imports import ImportGraph

FILES = {
    "pkg/__init__.py": "",
    "pkg/a.py": "from . import b\nfrom .sub.c import X\n",
    "pkg/b.py": "import pkg.d\n",
    "pkg/d.py": "import os\n",
    "pkg/sub/__init__.py": "",
    "pkg/sub/c.py": "X = 1\n",
    "lone.py": "this is not python(\n",
}


class ImportGraphTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        for path, text in FILES.items():
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            (self.root / path).write_text(text, encoding="utf-8")
        self.graph = ImportGraph(self.root, set(FILES), (".",))

    def tearDown(self):
        self.tmp.cleanup()

    def test_closure_follows_relative_absolute_and_transitive_imports(self):
        self.assertEqual(
            self.graph.closure("pkg/a.py"),
            {"pkg/__init__.py", "pkg/b.py", "pkg/d.py", "pkg/sub/__init__.py", "pkg/sub/c.py"},
        )

    def test_stdlib_and_broken_files_add_nothing(self):
        self.assertEqual(self.graph.closure("pkg/d.py"), set())
        self.assertEqual(self.graph.closure("lone.py"), set())
