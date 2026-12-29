import errno
import io
import os
import tempfile
import tokenize
import unittest
from pathlib import Path
from unittest import mock

from passledger.config import ConfigError
from passledger.observe.write import write
from passledger.patterns import declared


class WriteTest(unittest.TestCase):
    def named(self, name, data):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / name
        path.write_bytes(data)
        return path

    def file(self, data):
        return self.named("test_x.py", data)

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

    def test_the_file_is_replaced_whole_with_its_mode_and_no_leftover(self):
        path = self.file(b"import os\n")
        path.chmod(0o750)
        held = path.open("rb")
        self.addCleanup(held.close)
        write(path, ("data/a.yml",))
        self.assertEqual(held.read(), b"import os\n")
        left = sorted(entry.name for entry in path.parent.iterdir())
        self.assertEqual((path.stat().st_mode & 0o777, left), (0o750, ["test_x.py"]))
        self.assertEqual(declared(path), ["data/a.yml"])

    @unittest.skipIf(os.geteuid() == 0, "root may write a read-only file")
    def test_a_file_the_user_may_not_write_is_refused_untouched(self):
        path = self.file(b"import os\n")
        path.chmod(0o444)
        with self.assertRaises(PermissionError):
            write(path, ("data/a.yml",))
        self.assertEqual(path.read_bytes(), b"import os\n")

    @unittest.skipUnless(os.geteuid() == 0, "only root may give a file to another user")
    def test_the_file_keeps_its_owner_and_group(self):
        path = self.file(b"import os\n")
        try:
            os.chown(path, 1234, 2345)
        except OSError as exc:
            self.skipTest(f"this root may not give a file away: {exc}")
        write(path, ("data/a.yml",))
        self.assertEqual((path.stat().st_uid, path.stat().st_gid), (1234, 2345))
        self.assertEqual(declared(path), ["data/a.yml"])

    def test_a_file_whose_owner_cannot_be_kept_is_refused_untouched_without_leftover(self):
        path = self.file(b"import os\n")
        refused = PermissionError(errno.EPERM, "Operation not permitted")
        with mock.patch("os.fchown", side_effect=refused), self.assertRaisesRegex(PermissionError, "test_x.py"):
            write(path, ("data/a.yml",))
        self.assertEqual([entry.name for entry in path.parent.iterdir()], ["test_x.py"])
        self.assertEqual(path.read_bytes(), b"import os\n")

    def test_a_system_whose_files_have_no_owner_keeps_the_mode(self):
        path = self.file(b"import os\n")
        path.chmod(0o750)
        with mock.patch("os.fchown"), mock.patch("os.supports_fd", set()):
            del os.fchown
            write(path, ("data/a.yml",))
        self.assertEqual(path.stat().st_mode & 0o777, 0o750)
        self.assertEqual(declared(path), ["data/a.yml"])

    def test_a_link_put_in_place_of_the_new_file_never_changes_the_file_it_names(self):
        path = self.file(b"import os\n")
        path.chmod(0o666)
        other = path.parent / "other"
        other.touch()
        other.chmod(0o600)
        created = tempfile.mkstemp

        def swapped(*args, **kwargs):
            descriptor, name = created(*args, **kwargs)
            os.unlink(name)
            os.symlink(other, name)
            return descriptor, name

        with mock.patch("tempfile.mkstemp", swapped):
            write(path, ("data/a.yml",))
        self.assertEqual(other.stat().st_mode & 0o777, 0o600)

    def test_a_value_is_never_read_as_the_encoding_line(self):
        heads = (
            b"",
            b"#!/usr/bin/env python3\n",
            b"# covers: **\n",
            b"\n# covers: **\n",
            b"# covers: a\n# covers: b\n# coding: latin-1\n",
            b"# covers: **\n# -*- coding: utf-8 -*-\n",
            b"# its encoding: 'x'\n# covers: **\n",
        )
        for head in heads:
            with self.subTest(head=head):
                path = self.written(head + "X = '\N{EURO SIGN}'\n".encode(), ("data/coding=latin-1/a.yml",))
                write(path, ("data/coding=latin-1/a.yml",))
                self.assertEqual(tokenize.detect_encoding(io.BytesIO(path.read_bytes()).readline)[0], "utf-8")
                self.assertEqual(path.read_bytes().count(b"coding: utf-8"), 1)
                self.assertEqual(declared(path), ["data/coding=latin-1/a.yml"])

    def test_an_encoding_line_below_a_covers_line_keeps_its_effect(self):
        path = self.written(b"# covers: **\n# coding: latin-1\nX = 1\n", ("data/coding=utf-8/a.yml",))
        self.assertEqual(tokenize.detect_encoding(io.BytesIO(path.read_bytes()).readline)[0], "iso-8859-1")
        self.assertEqual(declared(path), ["data/coding=utf-8/a.yml"])

    def test_a_test_file_whose_name_nearly_fills_the_name_limit_is_written(self):
        path = self.named(f"test_{'x' * 242}.py", b"import os\n")
        write(path, ("data/a.yml",))
        self.assertEqual(declared(path), ["data/a.yml"])

    def test_a_linked_test_file_keeps_its_link_and_its_target_takes_the_line(self):
        target = self.file(b"import os\n")
        link = target.parent / "test_link.py"
        link.symlink_to(target.name)
        write(link, ("data/a.yml",))
        self.assertTrue(link.is_symlink())
        self.assertEqual(declared(target), ["data/a.yml"])

    def test_a_form_feed_or_line_separator_inside_a_line_keeps_the_line_whole(self):
        source = "X = '\x0c# covers: keep'\nY = '\N{LINE SEPARATOR}# covers: keep'\n".encode()
        path = self.written(source, ("data/a.yml",))
        self.assertEqual(path.read_bytes(), b"# covers: data/a.yml\n" + source)

    def test_a_file_that_is_no_utf8_is_refused_untouched(self):
        path = self.file(b"X = '\xff'\n")
        with self.assertRaises(ConfigError):
            write(path, ("data/a.yml",))
        self.assertEqual(path.read_bytes(), b"X = '\xff'\n")
