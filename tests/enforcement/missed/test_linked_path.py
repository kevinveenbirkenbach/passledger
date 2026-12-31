import unittest

from tests._repo import CONFIG, Repo

FILES = {"conftest.py": "", "shared/check.py": "", "tests/unit/test_plain.py": ""}
LINKED = "tests/unit/test_linked.py"
PLAIN = "tests/unit/test_plain.py"


class LinkedPathTest(unittest.TestCase):
    def setUp(self):
        self.repo = Repo(FILES, CONFIG)
        self.addCleanup(self.repo.close)
        (self.repo.root / LINKED).symlink_to("../../shared/check.py")
        (self.repo.root / "unit").symlink_to("tests/unit")
        self.repo.commit("links")

    def test_a_path_naming_a_linked_test_file_selects_it(self):
        self.assertEqual(self.repo.select(LINKED, PLAIN), [LINKED, PLAIN])
        self.assertEqual(self.repo.select(LINKED), [LINKED])

    def test_a_linked_test_file_reached_through_a_linked_folder_is_selected(self):
        self.assertEqual(self.repo.select("unit/test_linked.py", PLAIN), [LINKED, PLAIN])
        self.assertEqual(self.repo.select("unit"), [LINKED, PLAIN])

    def test_a_dotted_path_names_only_what_the_kernel_reaches(self):
        self.repo.write({"other/deep/x.txt": "", "other/test_u.py": "", "tests/test_u.py": ""})
        (self.repo.root / "tests" / "folder").symlink_to("../other/deep")
        code, _, err = self.repo.run("select", "--suite", "unit", "tests/folder/../test_u.py")
        self.assertEqual((code, "matches no test file" in err), (2, True))

    def test_a_path_leading_above_the_repository_still_exits_2(self):
        for path in ("..", "tests/../.."):
            with self.subTest(path):
                code, _, err = self.repo.run("select", "--suite", "unit", path)
                self.assertEqual(code, 2)
                self.assertIn("outside the repository", err)
