import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree

from passledger.patterns import declared, misspelled, reasoned

SYNTAXES = (("#", ""), ("//", ""), ("--", ""), (";", ""), ("*", " */"), ("/*", " */"), ("{#", " #}"), ("<!--", " -->"))
CLOSED = SYNTAXES[4:]


class ReasonTest(unittest.TestCase):
    def file(self, text):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "test_x"
        path.write_text(text, encoding="utf-8")
        return path

    def parsed(self, text):
        path = self.file(text)
        return declared(path), reasoned(path)

    def test_the_values_stop_at_the_reason_in_every_comment_syntax(self):
        for opener, closer in SYNTAXES:
            with self.subTest(opener):
                parsed = self.parsed(f"{opener} covers: data/a.yml data/b.yml reason: reads both{closer}\n")
                self.assertEqual(parsed, (["data/a.yml", "data/b.yml"], True))

    def test_a_line_without_a_reason_gives_none(self):
        for opener, closer in SYNTAXES:
            with self.subTest(opener):
                self.assertEqual(self.parsed(f"{opener} covers: data/a.yml{closer}\n"), (["data/a.yml"], False))

    def test_a_closer_against_the_reason_belongs_to_the_comment(self):
        for opener, closer in CLOSED:
            with self.subTest(opener):
                self.assertEqual(self.parsed(f"{opener} covers: data/a.yml reason: why{closer.strip()}\n"), (["data/a.yml"], True))
                self.assertEqual(self.parsed(f"{opener} covers: data/a.yml reason:{closer.strip()}\n"), (["data/a.yml"], False))

    def test_an_xml_file_with_a_reasoned_directive_still_parses(self):
        path = self.file('<?xml version="1.0"?>\n<!-- covers: data/a.yml reason: the suite reads it -->\n<suite/>\n')
        self.assertEqual(ElementTree.parse(path).getroot().tag, "suite")
        self.assertEqual((declared(path), reasoned(path)), (["data/a.yml"], True))

    def test_a_line_that_starts_with_the_reason_declares_nothing_and_lint_names_it(self):
        path = self.file("# covers: reason: the values are missing\n# covers: data/a.yml reason: fine\n")
        self.assertEqual((declared(path), misspelled(path)), (["data/a.yml"], [1]))
