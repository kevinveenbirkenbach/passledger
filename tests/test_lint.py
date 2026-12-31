import tempfile
import unittest
from pathlib import Path

from tests._repo import CONFIG, Repo

MIRROR = CONFIG.replace("(?P<stem>[^/]+)", "(?P<stem>(?!__init__)[^/]+)").replace('global = ["conftest.py"]\n', "")


class LintTest(unittest.TestCase):
    def lint(self, files, config):
        repo = Repo(files, config)
        self.addCleanup(repo.close)
        code, out, _ = repo.run("lint")
        return code, out.splitlines()

    def test_clean_tree_passes(self):
        code, out = self.lint({"src/a.py": "", "src/pkg/__init__.py": "", "tests/test_a.py": ""}, MIRROR)
        self.assertEqual((code, out), (0, []))

    def test_untested_source_fails(self):
        code, out = self.lint({"src/a.py": ""}, MIRROR)
        self.assertEqual(code, 1)
        self.assertEqual(out, ["src/a.py: no test at its mirrored path"])

    def test_exempt_source_passes(self):
        code, _ = self.lint({"src/a.py": "# nocheck: mirrored-unit-test - live console only\n"}, MIRROR)
        self.assertEqual(code, 0)

    def test_exemption_without_rationale_does_not_exempt(self):
        code, out = self.lint({"src/a.py": "# nocheck: mirrored-unit-test\n"}, MIRROR)
        self.assertEqual(code, 1)
        self.assertEqual(out, ["src/a.py: no test at its mirrored path"])

    def test_pascal_and_snake_name_the_mirrored_test(self):
        config = MIRROR + (
            "\n[[tool.passledger.mirror]]\n"
            "source = '^lib/(?P<stem>[^/]+)\\.php$'\n"
            'test = "tests/{stem:pascal}Test.php"\n'
            "\n[[tool.passledger.mirror]]\n"
            "source = '^bin/(?P<stem>[^/]+)\\.py$'\n"
            'test = "tests/test_{stem:snake}.py"\n'
        )
        files = {"lib/realign_admin-password.php": "", "tests/RealignAdminPasswordTest.php": ""}
        files |= {"bin/pull-host.py": "", "tests/test_pull_host.py": ""}
        self.assertEqual(self.lint(files, config), (0, []))

    def test_exemption_beside_a_test_fails(self):
        code, out = self.lint({"src/a.py": "# nocheck: mirrored-unit-test - live console only\n", "tests/test_a.py": ""}, MIRROR)
        self.assertEqual(code, 1)
        self.assertIn("drop the exemption", out[0])

    def test_dangling_covers_fails(self):
        code, out = self.lint({"tests/test_x.py": "# covers: nowhere/*.yml\n"}, MIRROR)
        self.assertEqual(code, 1)
        self.assertEqual(out, ["tests/test_x.py: covers: nowhere/*.yml matches no file"])

    def test_a_covers_line_that_is_no_directive_fails_with_its_line(self):
        lines = [
            "# covers: src/*.py",
            "## covers: a.yml",
            "# Covers: b.yml",
            "# covers : c.yml",
            "# covers:",
            "/** covers: d.yml */",
            "{#- covers: e.yml -#}",
            "<!--- covers: f.yml -->",
            "# - covers: g.yml",
            "// @covers: h.yml",
            " * @covers: i.yml",
            "-- | covers: j.yml",
            "# cover: k.yml",
            "# covers： l.yml",
            'assert "covers:" in out',
            "# this test covers: the parser",
            '$text = "no covers: here"',
            "*   covers: src/*.py",
        ]
        self.assert_near_misses(lines, range(2, 15))

    def assert_near_misses(self, lines, numbers):
        code, out = self.lint({"src/a.py": "", "tests/test_a.py": "\n".join(lines) + "\n"}, MIRROR)
        found = [line.split(": ", 1)[0] for line in out]
        self.assertEqual((code, found), (1, [f"tests/test_a.py:{n}" for n in numbers]))

    def test_a_phpunit_annotation_or_a_line_opting_out_is_no_near_miss(self):
        lines = [
            "# covers: src/*.py",
            " * @covers ::add",
            " * @covers \\App\\Calc::add",
            "{covers: 'x.yml'}  // nocheck: covers",
            "- covers: y.yml  # nocheck: covers",
            "## covers: z.yml",
        ]
        self.assert_near_misses(lines, [6])

    def test_a_python_root_holding_no_file_fails(self):
        config = MIRROR.replace('python-roots = ["."]', 'python-roots = [".", "src", "scr", "linked"]')
        repo = Repo({"src/a.py": "", "tests/test_a.py": ""}, config)
        self.addCleanup(repo.close)
        (repo.root / "linked").symlink_to("src")
        repo.commit("linked root")
        code, out, _ = repo.run("lint")
        expected = ["pyproject.toml: python-roots entry scr holds no file; fix the entry"]
        self.assertEqual((code, out.splitlines()), (1, expected))

    def test_a_python_root_with_dot_dot_is_resolved_the_way_the_kernel_follows_it(self):
        roots = '"linked/../generated", "missing/../src", "./src/"'
        config = MIRROR.replace('python-roots = ["."]', f"python-roots = [{roots}]")
        files = {"src/pkg/a.py": "", "src/generated/b.py": "", "tests/pkg/test_a.py": "", "tests/generated/test_b.py": ""}
        repo = Repo(files, config)
        self.addCleanup(repo.close)
        (repo.root / "linked").symlink_to("src/pkg")
        repo.commit("linked root")
        expected = "pyproject.toml: python-roots entry missing/../src holds no file; fix the entry\n"
        self.assertEqual(repo.run("lint"), (1, expected, ""))

    def test_a_python_root_holding_only_a_git_ignored_generated_module_passes(self):
        config = MIRROR.replace('python-roots = ["."]', 'python-roots = ["generated"]')
        repo = Repo({"src/a.py": "", "tests/test_a.py": "", ".gitignore": ".ledger/\nbuild/\ngenerated/\n"}, config)
        self.addCleanup(repo.close)
        (repo.root / "generated").mkdir()
        (repo.root / "generated" / "proto_pb2.py").write_text("VALUE = 1\n", encoding="utf-8")
        self.assertEqual(repo.run("lint"), (0, "", ""))

    def test_covers_naming_only_the_test_itself_fails(self):
        code, out = self.lint({"src/a.py": "", "tests/test_a.py": "# covers: tests/test_a.py\n"}, MIRROR)
        self.assertEqual(code, 1)
        self.assertEqual([line.split(": ", 1)[0] for line in out], ["tests/test_a.py"])
        self.assertIn("names only the test itself", out[0])

    def test_covers_naming_the_test_and_another_file_passes(self):
        files = {"src/a.py": "", "data/x.yml": "", "tests/test_a.py": "# covers: tests/test_a.py data/x.yml\n"}
        self.assertEqual(self.lint(files, MIRROR), (0, []))

    def test_self_exempt_lets_a_self_only_covers_pass(self):
        config = MIRROR.replace("[tool.passledger]\n", "[tool.passledger]\nself-exempt = 'nocheck:\\s*self-covers\\b'\n", 1)
        test = "# covers: tests/test_a.py\n# nocheck: self-covers\n"
        self.assertEqual(self.lint({"src/a.py": "", "tests/test_a.py": test}, config), (0, []))

    def test_covers_pattern_matching_only_the_test_itself_fails(self):
        code, out = self.lint({"src/a.py": "", "tests/test_a.py": "# covers: re:^tests/test_a\\.py$\n"}, MIRROR)
        self.assertEqual(code, 1)
        self.assertEqual([line.split(": ", 1)[0] for line in out], ["tests/test_a.py"])

    def test_covers_naming_only_a_linked_test_and_its_target_fails(self):
        repo = Repo({"src/a.py": "", "tests/impl.py": "# covers: tests/test_a.py\n"}, MIRROR)
        self.addCleanup(repo.close)
        (repo.root / "tests/test_a.py").symlink_to("impl.py")
        repo.commit("linked test")
        code, out, _ = repo.run("lint")
        self.assertEqual(code, 1)
        self.assertIn("tests/test_a.py: covers: names only the test itself", out)

    def test_self_exempt_marker_in_a_utf16_test_passes(self):
        config = MIRROR.replace("[tool.passledger]\n", "[tool.passledger]\nself-exempt = 'nocheck:\\s*self-covers\\b'\n", 1)
        repo = Repo({"src/a.py": ""}, config)
        self.addCleanup(repo.close)
        (repo.root / "tests").mkdir()
        (repo.root / "tests/test_a.py").write_bytes("# covers: tests/test_a.py\n# nocheck: self-covers\n".encode("utf-16"))
        repo.commit("utf-16 test")
        code, out, _ = repo.run("lint")
        self.assertEqual((code, out), (0, ""))

    def test_baseline_tolerates_listed_gaps_only(self):
        config = MIRROR.replace("[tool.passledger]\n", '[tool.passledger]\nbaseline = "baseline.txt"\n', 1)
        code, out = self.lint({"src/a.py": "", "src/b.py": "", "baseline.txt": "src/a.py\n"}, config)
        self.assertEqual(code, 1)
        self.assertEqual(out, ["src/b.py: no test at its mirrored path"])

    def test_stale_baseline_entry_fails(self):
        config = MIRROR.replace("[tool.passledger]\n", '[tool.passledger]\nbaseline = "baseline.txt"\n', 1)
        code, out = self.lint({"src/a.py": "", "tests/test_a.py": "", "baseline.txt": "src/a.py\n"}, config)
        self.assertEqual(code, 1)
        self.assertIn("src/a.py is listed but needs no entry", out[0])

    def test_baseline_entry_of_an_exempt_source_names_the_exemption(self):
        config = MIRROR.replace("[tool.passledger]\n", '[tool.passledger]\nbaseline = "baseline.txt"\n', 1)
        files = {"src/a.py": "# nocheck: mirrored-unit-test - live console only\n", "baseline.txt": "src/a.py\n"}
        code, out = self.lint(files, config)
        self.assertEqual(code, 1)
        self.assertIn("is exempt", out[0])

    def test_baseline_that_is_no_utf8_exits_2(self):
        config = MIRROR.replace("[tool.passledger]\n", '[tool.passledger]\nbaseline = "baseline.txt"\n', 1)
        repo = Repo({"src/a.py": ""}, config)
        self.addCleanup(repo.close)
        (repo.root / "baseline.txt").write_bytes(b"\xff\n")
        code, _, err = repo.run("lint")
        self.assertEqual(code, 2)
        self.assertIn("no UTF-8", err)

    def test_baseline_outside_the_repository_exits_2(self):
        config = MIRROR.replace("[tool.passledger]\n", '[tool.passledger]\nbaseline = "../outside.txt"\n', 1)
        code, _ = self.lint({"src/a.py": ""}, config)
        self.assertEqual(code, 2)

    def test_a_name_that_would_steer_the_reader_of_the_output_is_escaped(self):
        config = MIRROR.replace("tests/**/test_*.py", "**/*.case")
        shown = {
            "::error::a.case": "\\x3a:error::a.case",
            " ::error::b.case": "\\x20\\x3a:error::b.case",
            "c##[error]c.case": "c\\x23#[error]c.case",
            "d\u202ed.case": "d\\u202ed.case",
            "f\u200ff.case": "f\\u200ff.case",
            "e::e.case": "e::e.case",
        }
        code, out = self.lint(dict.fromkeys(shown, "# covers: nowhere.yml\n"), config)
        self.assertEqual(code, 1)
        self.assertCountEqual(out, [f"{name}: covers: nowhere.yml matches no file" for name in shown.values()])

    def test_a_test_that_links_to_itself_is_not_read(self):
        repo = Repo({}, MIRROR)
        self.addCleanup(repo.close)
        (repo.root / "tests").mkdir()
        (repo.root / "tests/test_a.py").symlink_to("test_a.py")
        repo.commit("loop")
        self.assertEqual(repo.run("lint"), (0, "", ""))

    def test_linked_test_outside_the_repository_is_not_read(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        (Path(outside.name) / "secret.py").write_text("# covers: MARKER\n", encoding="utf-8")
        repo = Repo({}, MIRROR)
        self.addCleanup(repo.close)
        (repo.root / "tests").mkdir()
        (repo.root / "tests/test_x.py").symlink_to(Path(outside.name) / "secret.py")
        repo.commit("link")
        code, out, _ = repo.run("lint")
        self.assertEqual((code, out), (0, ""))
