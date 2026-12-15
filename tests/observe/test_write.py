import io
import tempfile
import tokenize
import unittest
from pathlib import Path

from passledger.config import ConfigError
from passledger.observe.write import write
from passledger.patterns import declared


class WriteTest(unittest.TestCase):
    def file(self, data):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "test_x.py"
        path.write_bytes(data)
        return path

    def written(self, data, values):
        path = self.file(data)
        write(path, values)
        return path

    def test_the_directive_declares_every_value(self):
        path = self.written(b"import os\n", ("data/a.yml", "lib/**"))
        self.assertEqual(declared(path), ["data/a.yml", "lib/**"])
        compile(path.read_bytes(), str(path), "exec")

    def test_every_earlier_covers_line_is_replaced(self):
        path = self.written(b"import os\n# covers: **\nX = 1\n// covers: old.yml\n", ("data/a.yml",))
        self.assertEqual(declared(path), ["data/a.yml"])

    def test_a_shebang_and_encoding_line_stay_first(self):
        path = self.written(b"#!/usr/bin/env python3\n# -*- coding: latin-1 -*-\nX = 1\n", ("data/a.yml",))
        encoding, head = tokenize.detect_encoding(io.BytesIO(path.read_bytes()).readline)
        self.assertEqual((encoding, head[0]), ("iso-8859-1", b"#!/usr/bin/env python3\n"))
        self.assertEqual(declared(path), ["data/a.yml"])

    def test_a_shebang_without_a_line_end_keeps_its_line(self):
        path = self.written(b"#!/usr/bin/env python3", ("data/a.yml",))
        self.assertEqual(declared(path), ["data/a.yml"])
        self.assertEqual(path.read_bytes().splitlines()[0], b"#!/usr/bin/env python3")

    def test_line_ends_and_a_byte_order_mark_are_kept(self):
        path = self.written(b"\xef\xbb\xbfimport os\r\nX = 1\r\n", ("data/a.yml",))
        data = path.read_bytes()
        self.assertEqual(data.count(b"\r\n"), len(data.splitlines()))
        self.assertEqual(data[:3], b"\xef\xbb\xbf")
        self.assertEqual(declared(path), ["data/a.yml"])

    def test_a_file_that_is_no_utf8_is_refused_untouched(self):
        path = self.file(b"X = '\xff'\n")
        with self.assertRaises(ConfigError):
            write(path, ("data/a.yml",))
        self.assertEqual(path.read_bytes(), b"X = '\xff'\n")
