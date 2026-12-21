import tempfile
import unittest
from pathlib import Path

from passledger.observe.run import _parsed


class ParsedTest(unittest.TestCase):
    def test_a_malformed_recording_report_makes_the_file_unrecordable(self):
        reports = ("not json", "[]", "{}", '{"reasons": {}, "exitstatus": "x"}', "[" * 100000)
        for text in reports:
            with self.subTest(text=text[:40]), tempfile.TemporaryDirectory() as tmp:
                report = Path(tmp) / "report.json"
                report.write_text(text, encoding="utf-8")
                recording = _parsed(report, 0, "output")
                self.assertEqual((set(recording.reasons), recording.accesses), ({"error"}, {}))
