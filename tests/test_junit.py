import math
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from passledger.ledger.junit import results

REPORT = """<testsuites>
  <testsuite name="pytest">
    <testcase classname="tests.test_a" name="t1" time="1.0"/>
    <testcase classname="tests.test_a.Case" name="t2" time="2.0"/>
    <testcase classname="tests.test_b" name="t1" time="1.0"><skipped/></testcase>
  </testsuite>
  <testsuite name="php" file="{root}/tests/XTest.php">
    <testcase name="t" time="0.5"><failure/></testcase>
  </testsuite>
  <testsuite name="node">
    <testcase name="t" file="tests/y.test.js" time="0.25"/>
    <testcase classname="unknown" name="t"/>
  </testsuite>
</testsuites>
"""

UNOWNED = '<testsuite><testcase classname="elsewhere" name="t"><failure/></testcase></testsuite>'
SHARED = ["tests/test_a.py", "tests/test_a/TestX.py"]
OWNED = '<testsuite><testcase classname="tests.test_a" name="t" time="1"/></testsuite>'

ORPHANS = {
    "suite error": '<testsuite><error message="setup"/><testcase classname="tests.test_a" name="t" time="1"/></testsuite>',
    "suite counter": '<testsuite errors="1"><testcase classname="tests.test_a" name="t" time="1"/></testsuite>',
    "suite counter beside a rerun no counter holds": '<testsuite failures="1"><testcase classname="tests.test_a" name="t" time="1"/>'
    '<testcase classname="tests.test_b" name="t"><flakyFailure/></testcase></testsuite>',
    "unplaceable case": '<testsuite><testcase classname="tests.test_a" name="t" time="1"/>'
    '<testcase classname="elsewhere" name="t"><failure/></testcase></testsuite>',
    "case placed outside the plan": '<testsuite failures="1"><testcase classname="tests.test_a" name="t" time="1"/>'
    '<testcase classname="tests.test_a.Case" name="inherited" file="tests/base.py"><failure/></testcase></testsuite>',
    "inherited failure filed under its planned base file": '<testsuite failures="1">'
    '<testcase classname="tests.test_a" name="t" time="1"/>'
    '<testcase classname="tests.test_a.Child" name="inherited" file="tests/test_b.py"><failure/></testcase></testsuite>',
    "inherited failure filed under its base file inside the child's suite": '<testsuite failures="1" file="tests/test_a.py">'
    '<testcase classname="Tests.A" name="own" file="tests/test_a.py" time="1"/>'
    '<testcase classname="Tests.A" name="inherited" file="tests/test_b.py"><failure/></testcase></testsuite>',
    "inherited failure filed under its base file without a suite file": '<testsuite failures="1">'
    '<testcase classname="Tests.A" name="own" file="tests/test_a.py" time="1"/>'
    '<testcase classname="Tests.A" name="inherited" file="tests/test_b.py"><failure/></testcase></testsuite>',
    "negative failure counter": '<testsuite failures="-1" errors="1"><testcase classname="tests.test_a" name="t" time="1"/>'
    "</testsuite>",
    "unnormalised file path": '<testsuite><testcase classname="tests.test_a" name="t" time="1"/>'
    '<testcase name="u" file="tests/../tests/test_a.py"><failure/></testcase></testsuite>',
    "file of a runner rooted below the repository": '<testsuite><testcase classname="tests.test_a" name="t" time="1"/>'
    '<testcase name="u" file="../tests/test_b.py"><skipped/></testcase></testsuite>',
}


class JunitTest(unittest.TestCase):
    def fold(self, xml):
        return self.fold_planned(xml, ["tests/test_a.py", "tests/test_b.py"])

    def fold_planned(self, xml, known):
        return self.fold_reports([xml], known)

    def fold_reports(self, xmls, known):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            reports = [root / f"r{index}.xml" for index in range(len(xmls))]
            for report, xml in zip(reports, xmls, strict=True):
                report.write_text(xml, encoding="utf-8")
            return results(reports, known, root)

    def test_a_failure_no_file_owns_fails_the_report(self):
        for name, xml in ORPHANS.items():
            with self.subTest(name):
                self.assertFalse(self.fold(xml)["tests/test_a.py"].passed)

    def test_a_case_inherited_from_a_file_outside_the_repository_is_no_failure(self):
        xml = (
            '<testsuite><testcase classname="tests.test_a" name="own" file="tests/test_a.py" time="1"/>'
            '<testcase classname="tests.test_a" name="inherited" file="../../usr/lib/python3/site-packages/suite.py"/>'
            "</testsuite>"
        )
        self.assertTrue(self.fold(xml)["tests/test_a.py"].passed)

    def test_a_test_under_a_dot_directory_passes(self):
        xml = '<testsuite><testcase classname=".github.scripts.test_r" name="t" time="1"/></testsuite>'
        self.assertTrue(self.fold_planned(xml, [".github/scripts/test_r.py", "tests/test_a.py"])[".github/scripts/test_r.py"].passed)

    def test_a_report_in_an_encoding_expat_cannot_read_is_refused(self):
        for encoding in ("x-nope", "Shift_JIS"):
            with self.subTest(encoding), self.assertRaisesRegex(ET.ParseError, "is no JUnit XML"):
                self.fold(f'<?xml version="1.0" encoding="{encoding}"?><testsuite/>')

    def test_a_failure_whose_classname_fits_two_files_fails_the_report(self):
        xml = (
            '<testsuite failures="1"><testcase classname="tests.test_a" name="ok" time="1"/>'
            '<testcase classname="tests.test_a.TestX" name="bad"><failure/></testcase></testsuite>'
        )
        self.assertFalse(self.fold_planned(xml, SHARED)["tests/test_a.py"].passed)

    def test_a_filed_failure_whose_classname_fits_two_files_fails_the_report(self):
        xml = (
            '<testsuite failures="1"><testcase classname="tests.test_a" name="own" file="tests/test_a.py" time="1"/>'
            '<testcase classname="tests.test_a.TestX" name="inherited" file="tests/test_a/TestX.py">'
            "<failure/></testcase></testsuite>"
        )
        self.assertFalse(self.fold_planned(xml, SHARED)["tests/test_a.py"].passed)

    def test_a_passing_case_whose_classname_fits_two_files_counts_for_neither(self):
        xml = '<testsuite><testcase classname="tests.test_a.TestX" name="ok" time="1"/></testsuite>'
        self.assertEqual(self.fold_planned(xml, SHARED), {})

    def test_an_unowned_failure_in_one_report_fails_the_other_reports(self):
        by_file = self.fold_reports([UNOWNED, OWNED], ["tests/test_a.py", "tests/test_b.py"])
        self.assertFalse(by_file["tests/test_a.py"].passed)

    def test_a_collection_error_fails_a_planned_file_no_case_names(self):
        xml = '<testsuite errors="1"><testcase classname="" name="tests.test_b"><error/></testcase></testsuite>'
        self.assertFalse(self.fold(xml)["tests/test_b.py"].passed)

    def test_a_failing_classname_in_one_report_fails_its_owner_in_another(self):
        inherited = (
            '<testsuite failures="1"><testcase classname="Tests.A" name="inherited" file="tests/test_b.py">'
            "<failure/></testcase></testsuite>"
        )
        own = '<testsuite><testcase classname="Tests.A" name="own" file="tests/test_a.py" time="1"/></testsuite>'
        by_file = self.fold_reports([inherited, own], ["tests/test_a.py", "tests/test_b.py"])
        self.assertFalse(by_file["tests/test_a.py"].passed)

    def test_counted_failures_of_owned_cases_fail_only_their_file(self):
        xml = (
            '<testsuite failures="1"><testcase classname="tests.test_a" name="t"><failure/></testcase>'
            '<testcase classname="tests.test_b" name="t"/></testsuite>'
        )
        by_file = self.fold(xml)
        self.assertEqual((by_file["tests/test_a.py"].passed, by_file["tests/test_b.py"].passed), (False, True))

    def test_a_skip_takes_the_pass_but_marks_nothing_failed(self):
        xml = (
            '<testsuite><testcase classname="tests.test_a" name="t"><skipped/></testcase>'
            '<testcase classname="tests.test_b" name="t"><failure/></testcase></testsuite>'
        )
        by_file = self.fold(xml)
        outcomes = {path: (r.passed, r.failed) for path, r in by_file.items()}
        self.assertEqual(outcomes, {"tests/test_a.py": (False, False), "tests/test_b.py": (False, True)})

    def test_a_module_level_skip_no_file_owns_counts_for_nothing(self):
        xml = (
            '<testsuite skipped="1"><testcase classname="" name="tests.test_gpu"><skipped/></testcase>'
            '<testcase classname="tests.test_a" name="t" time="1"/></testsuite>'
        )
        result = self.fold(xml)["tests/test_a.py"]
        self.assertEqual((result.passed, result.failed), (True, False))

    def test_an_inherited_skip_filed_under_its_base_file_takes_the_child_pass(self):
        xml = (
            '<testsuite file="tests/test_a.py">'
            '<testcase classname="Tests.A" name="own" file="tests/test_a.py" time="1"/>'
            '<testcase classname="Tests.A" name="inherited" file="tests/base.py"><skipped/></testcase></testsuite>'
        )
        result = self.fold(xml)["tests/test_a.py"]
        self.assertEqual((result.passed, result.failed), (False, False))

    def test_an_absolute_file_through_an_alias_of_the_root_is_placed(self):
        with tempfile.TemporaryDirectory() as tmp:
            real = Path(tmp, "real")
            (real / "tests").mkdir(parents=True)
            Path(tmp, "alias").symlink_to(real)
            report = real / "r.xml"
            report.write_text(
                f'<testsuite><testcase name="t" file="{tmp}/alias/tests/XTest.php" time="1"/></testsuite>',
                encoding="utf-8",
            )
            by_file = results([report], ["tests/XTest.php"], real)
        self.assertTrue(by_file["tests/XTest.php"].passed)

    def test_setup_and_teardown_errors_of_one_case_fail_only_its_file(self):
        xml = (
            '<testsuite errors="2"><testcase classname="tests.test_a" name="t"><error/><error/></testcase>'
            '<testcase classname="tests.test_b" name="t"/></testsuite>'
        )
        by_file = self.fold(xml)
        self.assertEqual((by_file["tests/test_a.py"].failed, by_file["tests/test_b.py"].passed), (True, True))

    def test_a_report_declaring_a_document_type_is_refused(self):
        laughs = '<!DOCTYPE t [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">]>'
        with self.assertRaisesRegex(ET.ParseError, "is no JUnit XML"):
            self.fold(laughs + '<testsuite><testcase classname="tests.test_a" name="&b;"/></testsuite>')

    def test_a_failure_counter_above_deeply_nested_suites_fails_the_report(self):
        depth = 3000
        xml = '<testsuite errors="1">' + "<testsuite>" * depth + OWNED + "</testsuite>" * depth + "</testsuite>"
        self.assertFalse(self.fold(xml)["tests/test_a.py"].passed)

    def test_a_rerun_failure_fails_its_file(self):
        for tag in ("flakyFailure", "flakyError", "rerunFailure", "rerunError"):
            with self.subTest(tag):
                xml = f'<testsuite><testcase classname="tests.test_a" name="t"><{tag}/></testcase></testsuite>'
                result = self.fold(xml)["tests/test_a.py"]
                self.assertEqual((result.passed, result.failed), (False, True))

    def test_a_state_attribute_other_than_a_pass_takes_the_pass(self):
        states = {
            'status="run"': (True, False),
            'result="Passed"': (True, False),
            'status="skipped"': (False, False),
            'result="NotRun"': (False, False),
            'status="disabled"': (False, False),
            'result="Failed"': (False, True),
            'status="error"': (False, True),
        }
        for attribute, expected in states.items():
            with self.subTest(attribute):
                result = self.fold(f'<testsuite><testcase classname="tests.test_a" name="t" {attribute}/></testsuite>')
                self.assertEqual((result["tests/test_a.py"].passed, result["tests/test_a.py"].failed), expected)

    def test_durations_too_large_to_add_stay_finite(self):
        case = '<testcase classname="tests.test_a" name="t" time="1e308"/>'
        xml = f"<testsuite>{case}{case}</testsuite>"
        by_file = self.fold_reports([xml, xml], ["tests/test_a.py"])
        self.assertTrue(math.isfinite(by_file["tests/test_a.py"].duration))

    def test_a_classname_with_many_dots_is_placed_by_its_start(self):
        xml = f'<testsuite><testcase classname="tests.test_a.{"x." * 50000}y" name="t" time="1"/></testsuite>'
        self.assertTrue(self.fold(xml)["tests/test_a.py"].passed)

    def test_unreadable_times_add_no_duration(self):
        for value in ("nan", "inf", "-3", "soon"):
            with self.subTest(value):
                xml = f'<testsuite><testcase classname="tests.test_a" name="t" time="{value}"/></testsuite>'
                self.assertEqual(self.fold(xml)["tests/test_a.py"].duration, 0.0)

    def test_cases_are_folded_per_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report = root / "r.xml"
            report.write_text(REPORT.format(root=root), encoding="utf-8")
            known = ["tests/test_a.py", "tests/test_b.py", "tests/XTest.php", "tests/y.test.js"]
            by_file = results([report], known, root)
        summary = {path: (r.passed, r.cases, r.duration) for path, r in by_file.items()}
        self.assertEqual(
            summary,
            {
                "tests/test_a.py": (True, 2, 3.0),
                "tests/test_b.py": (False, 1, 1.0),
                "tests/XTest.php": (False, 1, 0.5),
                "tests/y.test.js": (True, 1, 0.25),
            },
        )
