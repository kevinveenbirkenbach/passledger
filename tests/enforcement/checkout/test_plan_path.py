import shutil
import tempfile
from pathlib import Path
from unittest import TestCase

from tests._repo import ALL, CONFIG, FILES, Repo
from tests.enforcement.checkout._spelling import also_found_as


class PlanPathTest(TestCase):
    def setUp(self):
        self.repo = Repo(FILES, CONFIG)
        self.addCleanup(self.repo.close)
        self.outside = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.kept = self.outside / "plan.json"
        self.kept.write_text("kept\n", encoding="utf-8")

    def store(self, repo, name, target):
        (repo.root / name).symlink_to(target)
        repo.commit(name)

    def select(self, plan):
        return self.repo.run("select", "--suite", "unit", "--plan", str(self.repo.root / plan))

    def assert_refused(self, plan):
        code, out, err = self.select(plan)
        self.assertEqual((code, out), (2, ""))
        self.assertIn("a link git stores", err)
        self.assertEqual(self.kept.read_text(encoding="utf-8"), "kept\n")
        self.assertEqual([path.name for path in self.outside.iterdir()], ["plan.json"])

    def test_a_stored_link_on_the_way_is_refused_wherever_it_leads(self):
        (self.repo.root / "build").mkdir()
        cases = (
            ("folder", self.outside, "folder/plan.json"),
            ("file.json", self.kept, "file.json"),
            ("missing", self.outside / "new", "missing/plan.json"),
            ("inner.json", "build/own.json", "inner.json"),
            ("store", ".git", "store/plan.json"),
            ("loop", "loop", "loop/plan.json"),
            ("aside", self.outside, "absent/../aside/plan.json"),
        )
        for name, target, plan in cases:
            with self.subTest(name):
                self.store(self.repo, name, target)
                self.assert_refused(plan)
        self.assertEqual(list((self.repo.root / "build").iterdir()), [])

    def test_a_stored_link_behind_an_own_one_is_refused(self):
        self.store(self.repo, "way", self.outside)
        (self.repo.root / "build").symlink_to("way")
        self.assert_refused("build/plan.json")

    def test_a_link_a_nested_repository_stores_is_refused(self):
        nested = Repo({}, CONFIG)
        self.addCleanup(nested.close)
        self.store(nested, "out", self.outside)
        nested.git("config", "core.fsmonitor", "touch ran")
        shutil.copytree(nested.root, self.repo.root / "nested", symlinks=True)
        self.assert_refused("nested/out/plan.json")
        self.assertEqual(list(self.repo.root.rglob("ran")), [])

    def test_a_stored_link_below_a_later_repository_is_refused(self):
        (self.repo.root / "inner").mkdir()
        self.store(self.repo, "inner/out", self.outside)
        self.repo.git("init", "-q", "inner")
        self.assert_refused("inner/out/plan.json")

    def test_a_link_the_filesystem_finds_by_another_spelling_is_refused(self):
        spellings = (("Out", "out"), ("\u00dcber", "u\u0308ber"), ("\u1fb7", "\u03b1\u0345\u0342"), ("bu\u200cild", "build"), ("pl\u00adan", "plan"))
        for spelled, found in spellings:
            with self.subTest(spelled):
                self.store(self.repo, spelled, self.outside)
                also_found_as(self.repo.root / spelled, self.repo.root / found)
                self.assert_refused(f"{found}/plan.json")

    def test_a_link_in_a_folder_that_looks_like_a_repository_is_refused(self):
        shape = {"HEAD": "ref: refs/heads/main\n", "objects/kept": "", "refs/kept": ""}
        configs = {"bare": "", "own": "[core]\n\tbare = false\n\tworktree = .\n\tfsmonitor = touch ran\n"}
        for name, config in configs.items():
            with self.subTest(name):
                self.repo.write({f"{name}/{path}": text for path, text in {**shape, "config": config}.items()})
                self.store(self.repo, f"{name}/plan.json", self.kept)
                self.assert_refused(f"{name}/plan.json")
                self.assertEqual([path.name for path in self.repo.root.rglob("ran")], [])

    def test_a_link_git_does_not_store_is_followed(self):
        self.repo.write({"file.json": "stored\n"})
        self.repo.commit("file")
        (self.repo.root / "file.json").unlink()
        for name, target, plan in (("build", self.outside, "build/plan.json"), ("file.json", self.kept, "file.json")):
            with self.subTest(name):
                self.kept.write_text("kept\n", encoding="utf-8")
                (self.repo.root / name).symlink_to(target)
                self.assertEqual(self.select(plan)[1].split(), ALL)
                self.assertNotEqual(self.kept.read_text(encoding="utf-8"), "kept\n")
