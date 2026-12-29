import codecs
import os
import tempfile
from pathlib import Path
from unittest import TestCase, mock

from passledger.config import ConfigError
from passledger.patterns import declared, matcher, matching, select, text

SOURCE = """<?php
// covers: src/a.php
#   covers: re:^vars/.*\\.yml$
-- covers: db/schema.sql
; covers: conf.ini
 * covers: lib/*.js
{# covers: templates/x.j2 #}
<!-- covers: docs/**/*.md -->
{# covers: templates/y.j2#}
<!-- covers: docs/x.md-->
/* covers: src/b.c*/
// covers: re:^a/.*/
$text = "no covers: here";
"""
SEPARATORS = ("\N{LINE SEPARATOR}", "\N{PARAGRAPH SEPARATOR}", "\x85", "\x0b", "\x0c", "\x1c")


class GlobTest(TestCase):
    def test_star_stays_in_one_directory(self):
        self.assertTrue(matcher("roles/*/tests").search("roles/a/tests"))
        self.assertFalse(matcher("roles/*/tests").search("roles/a/b/tests"))

    def test_double_star_crosses_directories(self):
        self.assertTrue(matcher("tests/**/test_*.py").search("tests/test_a.py"))
        self.assertTrue(matcher("tests/**/test_*.py").search("tests/x/y/test_a.py"))

    def test_double_star_crosses_a_newline_in_a_name(self):
        self.assertTrue(matcher("**").search("data/x\ny"))
        self.assertTrue(matcher("data/**").search("data/x\ny"))

    def test_trailing_double_star_also_matches_the_entry_itself(self):
        self.assertTrue(matcher("data/nested/**").search("data/nested"))
        self.assertFalse(matcher("data/nested/**").search("data/nestedX"))

    def test_a_run_of_trailing_double_stars_also_matches_the_entry_itself(self):
        self.assertTrue(matcher("data/**/**").search("data"))
        self.assertTrue(matcher("data/**/**").search("data/x/y"))
        self.assertFalse(matcher("data/**/**").search("dataX"))

    def test_glob_is_anchored_at_both_ends(self):
        self.assertFalse(matcher("a.py").search("x/a.py"))
        self.assertFalse(matcher("a.py").search("a.pyc"))

    def test_re_prefix_is_a_regular_expression(self):
        self.assertTrue(matcher(r"re:^docs/.*\.md$").search("docs/a/b.md"))
        self.assertFalse(matcher(r"re:^docs/.*\.md$").search("src/b.md"))

    def test_select_sorts_and_filters(self):
        self.assertEqual(select(["*.md", "re:^b"], ["c.md", "b.txt", "a.py"]), ["b.txt", "c.md"])

    def test_select_by_literal_part_finds_what_a_full_scan_finds(self):
        paths = ["data", "data/x/y", "dataX", "data.py", "a.py", "a.pyc", "x/a.py", "docs/a/b.md", "src/b.md", "d/e?f"]
        values = ["data/**", "data/**/**", "data", "a.py", "*.py", "**/a.py", "**", "d/e?f", "re:b\\.md$", "docs/*/b.md", "zz/**"]
        for value in values:
            with self.subTest(value=value):
                self.assertEqual(select([value], paths), sorted(path for path in paths if matcher(value).search(path)))

    def test_an_invalid_expression_raises_even_after_an_earlier_value_matches(self):
        with self.assertRaises(ConfigError):
            next(matching(["a.py", "re:["], ["a.py"]))


class DeclaredTest(TestCase):
    def test_every_comment_prefix_and_no_closer(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "XTest.php"
            path.write_text(SOURCE, encoding="utf-8")
            self.assertEqual(
                declared(path),
                [
                    "src/a.php",
                    r"re:^vars/.*\.yml$",
                    "db/schema.sql",
                    "conf.ini",
                    "lib/*.js",
                    "templates/x.j2",
                    "docs/**/*.md",
                    "templates/y.j2",
                    "docs/x.md",
                    "src/b.c",
                    "re:^a/.*/",
                ],
            )

    def test_every_value_of_a_line_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test_x.py"
            path.write_text("# covers: config/app.yml config/db.yml\n<!-- covers: a.md b.md-->\n", encoding="utf-8")
            self.assertEqual(declared(path), ["config/app.yml", "config/db.yml", "a.md", "b.md"])

    def test_a_byte_order_mark_never_hides_a_directive(self):
        text = "# covers: data/a.yml\n"
        encoded = {"utf-8-sig": text.encode("utf-8-sig"), "utf-16": text.encode("utf-16"), "utf-32": text.encode("utf-32")}
        marks = {
            "utf-16-be": codecs.BOM_UTF16_BE,
            "utf-16-le": codecs.BOM_UTF16_LE,
            "utf-32-be": codecs.BOM_UTF32_BE,
            "utf-32-le": codecs.BOM_UTF32_LE,
        }
        encoded |= {name: mark + text.encode(name) for name, mark in marks.items()}
        for name, data in encoded.items():
            with self.subTest(encoding=name), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "test_x.py"
                path.write_bytes(data)
                self.assertEqual(declared(path), ["data/a.yml"])

    def test_only_a_newline_or_carriage_return_starts_a_line(self):
        for separator in SEPARATORS:
            with self.subTest(separator=hex(ord(separator))), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "test_x.py"
                path.write_text(f"X = 1{separator}# covers: data/a.yml\r# covers: data/b.yml\r\n", encoding="utf-8")
                self.assertEqual(declared(path), ["data/b.yml"])

    def test_a_file_that_is_no_regular_one_is_never_read(self):
        with mock.patch.object(Path, "read_bytes", side_effect=AssertionError):
            self.assertEqual(text(Path(os.devnull)), "")

    def test_missing_file_declares_nothing(self):
        self.assertEqual(declared(Path("/nonexistent/test_x.py")), [])
