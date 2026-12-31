import os
import tempfile
import unittest
from pathlib import Path

from passledger.config import load
from passledger.fingerprint import Inputs
from passledger.imports import ImportGraph
from passledger.imports.tree import Tree
from passledger.plan import candidates
from tests._repo import CONFIG, Repo

FILES = {
    "pkg/__init__.py": "",
    "pkg/a.py": "from . import b\nfrom .sub.c import X\n",
    "pkg/b.py": "import pkg.d\n",
    "pkg/d.py": "import os\n",
    "pkg/sub/__init__.py": "",
    "pkg/sub/c.py": "X = 1\n",
    "lone.py": "this is not python(\n",
    "app/__init__.py": "",
    "app/mod.py": "X = 1\n",
    "app/tests/__init__.py": "",
    "app/tests/test_a.py": "from ..mod import X\n",
    "star/__init__.py": '__all__ = ["one", "inner"]\n',
    "star/one.py": "",
    "star/inner/__init__.py": "",
    "star/inner/deep.py": "",
    "uses_star.py": "from star import *\n",
    "loose/test_x.py": "import helpers\n",
    "loose/helpers.py": "",
    "suite/conftest.py": "",
    "suite/shared.py": "",
    "suite/unit/test_y.py": "import shared\n",
    "shared/sub/__init__.py": "",
    "uses_vendor.py": "import vendor.mod\n",
    "plugged.py": 'pytest_plugins = ["pkg.d"]\n',
    "plugged_dynamic.py": "pytest_plugins = make()\n",
    "plugged_csv.py": 'pytest_plugins = "pkg.d, pkg.b"\n',
    "plugged_aug.py": 'pytest_plugins = []\npytest_plugins += ["pkg.d"]\n',
    "deep/pkg/test_a.py": "import helper\n",
    "deep/helper.py": "",
    "linked/test_z.py": "",
    "unit/test_t.py": "import testlib.fake\n",
    "unit/unit_fixtures.py": "",
    "testlib/__init__.py": "",
    "testlib/fake.py": "import unit_fixtures\n",
    "fixt/conftest.py": "import factories\n",
    "fixt/unit/test_f.py": "",
    "fixt/unit/factories.py": "",
    "dang/unit/test_x.py": "import helpers\n",
    "dang/unit/helpers.py": "",
    "plugged_alias.py": "from pkg.d import X as pytest_plugins\n",
    "plugged_globals.py": 'globals()["pytest_plugins"] = ["pkg.d"]\n',
    "plugged_getattr.py": "def __getattr__(name):\n    return name\n",
    "plugged_nfkc.py": 'for \uff50ytest_plugins in [["pkg.d"]]:\n    pass\n',
    "plugged_escape.py": 'globals()["pytest\\x5fplugins"] = ["pkg.d"]\n',
    "plugged_concat.py": 'globals()["pytest_" "plugins"] = ["pkg.d"]\n',
    "plugged_lambda.py": '__getattr__ = lambda name: ["pkg.d"]\n',
    "method_getattr.py": "class Proxy:\n    def __getattr__(self, name):\n        return name\n",
    "hy-dir/__init__.py": "",
    "hy-dir/test_h.py": "import helpers\n",
    "hy-dir/helpers.py": "",
    "native/test_n.py": "import fast\nimport old\nimport cached\nimport viaplug.speed\nfrom starbin import *\nfrom cpkg import *\n",
    "native/cpkg/helper.py": "",
    "native/cpkg/test_c.py": "",
    "native/fast.cpython-312-x86_64-linux-gnu.so": "\x7fELF\x00",
    "native/old.pyc": "\x00pyc",
    "native/cached.py": "",
    "native/__pycache__/cached.cpython-312.pyc": "\x00pyc",
    "native/cpkg/__init__.cpython-312-x86_64-linux-gnu.so": "\x7fELF\x00",
    "native/starbin/__init__.py": "",
    "native/starbin/ext.cpython-312-x86_64-linux-gnu.so": "\x7fELF\x00",
    "vendored/speed.cpython-312-x86_64-linux-gnu.so": "\x7fELF\x00",
    "selfpyc/test_s.py": "",
    "selfpyc/__pycache__/test_s.cpython-312.pyc": "\x00pyc",
    "linkedcache/test_l.py": "import mod\n",
    "linkedcache/mod.py": "",
    "pyc/linkedcache/mod.cpython-312.pyc": "\x00pyc",
    "uses_sub.py": "from sub.lib.core import parse\n",
    "pathed_insert.py": "import sys\nsys.path.insert(0, 'scripts')\n",
    "pathed_alias.py": "import sys as s\n",
    "pathed_from.py": "from sys import path\n",
    "pathed_site.py": "import site\nsite.addsitedir('scripts')\n",
    "pathed_space.py": "import sys\nsys .path.insert(0, 'scripts')\n",
    "pathed_nfkc.py": "import sys\nsys.\U0001d429ath.insert(0, 'scripts')\n",
    "pathed_getattr.py": "import sys\ngetattr(sys, 'pa' + 'th').insert(0, 'scripts')\n",
    "pathed_other.py": "from os import sys\n",
    "pathed_attr.py": "import os\nos.sys.path.insert(0, 'scripts')\n",
    "pathed_package.py": "__path__.append('extras')\n",
    "pathed_prepend.py": "def test_x(monkeypatch):\n    monkeypatch.syspath_prepend('scripts')\n",
    "pathed_pytester.py": "def test_x(pytester):\n    pytester.syspathinsert('scripts')\n",
    "pathed_monkeypatch.py": "import sys\ndef test_x(monkeypatch):\n    monkeypatch.setattr(sys, 'path', ['scripts'])\n",
    "pathed_patch.py": "from unittest import mock\nmock.patch('sys.path', ['scripts'])\n",
    "pathed_meta.py": "import sys\nsys.meta_path.insert(0, object())\n",
    "pathed_alias_package.py": "paths = __path__\npaths.append('extras')\n",
    "pathed_extend.py": "import pkgutil\n__path__ = pkgutil.extend_path(__path__, __name__)\n",
    "pathed_listed.py": "import mod\nmod.register(list(mod.__path__))\n",
    "pathed_string_package.py": "import mod\ngetattr(mod, '__path__').append('extras')\n",
    "unpathed.py": "import sys\nprint(sys.argv)\n",
    "unpathed_local.py": "def find(meta_path, syspathinsert=None):\n    addsitedir = meta_path\n    return addsitedir\n",
    "unpathed_child.py": "import os\nENV = {**os.environ, 'PYTHONPATH': 'scripts'}\nPYTHONPATH = 'scripts'\n",
    "pathed_walk.py": "import pkgutil\nNAMES = [info.name for info in pkgutil.walk_packages(__path__, prefix='x.')]\n",
    "pathed_def_package.py": "import functools\n@functools.cache\ndef __path__():\n    return ['extras']\n",
    "unpathed_list.py": "import pkgutil\nNAMES = [info.name for info in pkgutil.iter_modules(__path__, prefix='x.')]\n",
    "unpathed_iterate.py": "import mod\nDIRS = [entry for entry in mod.__path__]\nfor entry in __path__:\n    print(entry)\n",
    "hooks/user.py": "import hooked\nimport plain\nimport pytest\nfrom plain import schema\n",
    "hooks/pytest.ini": "[pytest]\n",
    "hooks/plain/schema.json": "{}\n",
    "hooks/hooked.pyx": "X = 1\n",
    "hooks/plain.py": "",
    "hooks/plain.yaml": "x: 1\n",
}
LINKS = {
    "star/linked": "../shared/sub",
    "star/away": "../../outside",
    "vendor": "../../outside",
    "linked/conftest.py": "../../away.py",
    "deep/pkg/__init__.py": "../../../outside/__init__.py",
    "dang/unit/__init__.py": "missing.py",
    "native/viaplug": "../vendored",
    "linkedcache/__pycache__": "../pyc/linkedcache",
}
SHARED = {
    ".gitignore": ".ledger/\nbuild/\ngenerated.py\n",
    "conftest.py": 'pytest_plugins = ["tests.plugins.fixtures"]\n',
    "tests/__init__.py": "",
    "tests/conftest.py": "from src.util import *\n",
    "tests/plugins/__init__.py": "",
    "tests/plugins/fixtures.py": "import src.util.helper\n",
    "tests/test_calc.py": "from src.calc import add\nimport src.legacy\n",
    "tests/test_native.py": "import src.fast\nfrom src import cached\nimport src.generated\n",
    "tests/test_pathed.py": "import sys\nsys.path.insert(0, 'src')\nimport calc\n",
    "tests/test_broken.py": "def broken(:\n",
    "tests/unit/test_deep.py": "from ..test_calc import add\nimport missing\nimport linked\nimport lib.helper\n",
    "tests/alpha/test_a.py": "import helper\nimport shared\n",
    "tests/alpha/helper.py": "import os\n",
    "tests/beta/test_b.py": "import helper\nimport shared\n",
    "tests/beta/helper.py": "import src.calc\n",
    "shared.py": "import helper\n",
    "src/calc.py": "import src.util.helper\n",
    "src/legacy.py": "",
    "src/cached.py": "",
    "src/generated.py": "",
    "src/util/__init__.py": '__all__ = ["helper"]\n',
    "src/util/helper.py": "VALUE = 1\n",
    "src/util/extra.py": "",
    "src/fast.cpython-312-x86_64-linux-gnu.so": "\x7fELF\x00",
    "src/__pycache__/cached.cpython-312.pyc": "\x00pyc",
}
SHARED_LINKS = {"tests/unit/lib": "../../src/util", "tests/unit/linked.py": "../../src/util/extra.py", "tests/unit/missing.py": "nowhere.py"}
QUERIES = (
    lambda inputs, test: inputs.graph.direct(test, ()),
    lambda inputs, test: inputs.graph.closure(test, test),
    lambda inputs, test: inputs.of(test),
)


def _cold(config, side, tests):
    answers, unparsed = [], set()
    for test in tests:
        for query in QUERIES:
            inputs = Inputs(config, Tree(*side))
            answers.append(query(inputs, test))
            unparsed |= inputs.graph.unparsed
    return answers, unparsed


def _warm(config, side, tests):
    inputs = Inputs(config, Tree(*side))
    return [query(inputs, test) for test in tests for query in QUERIES], inputs.graph.unparsed


class ImportGraphTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        for path, text in FILES.items():
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            (self.root / path).write_text(text, encoding="utf-8")
        self.graph = ImportGraph(self.root, Tree(dict.fromkeys([*FILES, *LINKS], "blob"), LINKS, self.root, True), (".",))

    def tearDown(self):
        self.tmp.cleanup()

    def test_closure_follows_relative_absolute_and_transitive_imports(self):
        self.assertEqual(
            self.graph.closure("pkg/a.py", "pkg/a.py"),
            {"pkg/__init__.py", "pkg/b.py", "pkg/d.py", "pkg/sub/__init__.py", "pkg/sub/c.py"},
        )

    def test_stdlib_imports_add_only_their_package(self):
        self.assertEqual(self.graph.closure("pkg/d.py", "pkg/d.py"), {"pkg/__init__.py"})
        self.assertEqual(self.graph.unparsed, set())

    def test_unparsable_file_is_marked(self):
        self.graph.closure("lone.py", "lone.py")
        self.assertEqual(self.graph.unparsed, {"lone.py"})

    def test_a_module_linked_to_a_device_is_marked_and_never_read(self):
        module = self.root / "pkg" / "d.py"
        module.unlink()
        module.symlink_to(os.devnull)
        self.graph.closure("pkg/d.py", "pkg/d.py")
        self.assertEqual(self.graph.unparsed, {"pkg/d.py"})

    def test_star_import_takes_every_direct_submodule(self):
        self.assertEqual(
            self.graph.closure("uses_star.py", "uses_star.py"),
            {"star/__init__.py", "star/one.py", "star/inner/__init__.py", "star/linked/__init__.py", "star/away"},
        )

    def test_import_through_a_link_leaving_the_tree_keeps_the_link(self):
        self.assertEqual(self.graph.closure("uses_vendor.py", "uses_vendor.py"), {"vendor"})

    def test_absolute_import_resolves_beside_a_file_outside_packages(self):
        self.assertEqual(self.graph.closure("loose/test_x.py", "loose/test_x.py"), {"loose/helpers.py"})

    def test_compiled_modules_count_and_mark_their_importer_unparsed(self):
        self.assertEqual(
            self.graph.closure("native/test_n.py", "native/test_n.py"),
            {
                "native/fast.cpython-312-x86_64-linux-gnu.so",
                "native/old.pyc",
                "native/cached.py",
                "native/__pycache__/cached.cpython-312.pyc",
                "native/cpkg/__init__.cpython-312-x86_64-linux-gnu.so",
                "native/cpkg/helper.py",
                "native/cpkg/test_c.py",
                "native/viaplug",
                "vendored/speed.cpython-312-x86_64-linux-gnu.so",
                "native/starbin/__init__.py",
                "native/starbin/ext.cpython-312-x86_64-linux-gnu.so",
            },
        )
        self.assertEqual(
            self.graph.unparsed,
            {
                "native/fast.cpython-312-x86_64-linux-gnu.so",
                "native/old.pyc",
                "native/__pycache__/cached.cpython-312.pyc",
                "native/cpkg/__init__.cpython-312-x86_64-linux-gnu.so",
                "vendored/speed.cpython-312-x86_64-linux-gnu.so",
                "native/starbin/ext.cpython-312-x86_64-linux-gnu.so",
            },
        )

    def test_compiled_form_of_the_file_itself_counts_and_is_unparsed(self):
        self.assertEqual(
            self.graph.closure("selfpyc/test_s.py", "selfpyc/test_s.py"),
            {"selfpyc/__pycache__/test_s.cpython-312.pyc"},
        )
        self.assertEqual(self.graph.unparsed, {"selfpyc/__pycache__/test_s.cpython-312.pyc"})

    def test_bytecode_in_a_linked_pycache_counts_and_is_unparsed(self):
        self.assertEqual(
            self.graph.closure("linkedcache/test_l.py", "linkedcache/test_l.py"),
            {"linkedcache/mod.py", "linkedcache/__pycache__", "pyc/linkedcache/mod.cpython-312.pyc"},
        )
        self.assertEqual(self.graph.unparsed, {"pyc/linkedcache/mod.cpython-312.pyc"})

    def test_import_inside_a_submodule_counts_its_gitlink_unparsed(self):
        blobs = {**dict.fromkeys([*FILES, *LINKS], "blob"), "sub/lib": "160000:" + "0" * 40}
        graph = ImportGraph(self.root, Tree(blobs, LINKS, self.root, True), (".",))
        self.assertEqual(graph.closure("uses_sub.py", "uses_sub.py"), {"sub/lib"})
        self.assertEqual(graph.unparsed, {"sub/lib"})

    def test_compiled_init_of_the_file_package_counts(self):
        self.assertEqual(
            self.graph.closure("native/cpkg/test_c.py", "native/cpkg/test_c.py"),
            {"native/cpkg/__init__.cpython-312-x86_64-linux-gnu.so"},
        )

    def test_absolute_import_resolves_beside_a_conftest_above(self):
        self.assertEqual(self.graph.closure("suite/unit/test_y.py", "suite/unit/test_y.py"), {"suite/shared.py", "shared/__path__"})

    def test_conftests_are_every_conftest_above(self):
        self.assertEqual(self.graph.conftests("suite/unit/test_y.py"), {"suite/conftest.py"})

    def test_conftest_linked_outside_the_tree_still_counts(self):
        self.assertEqual(self.graph.conftests("linked/test_z.py"), {"linked/conftest.py"})

    def test_pytest_plugins_count_as_imports(self):
        self.assertEqual(self.graph.closure("plugged.py", "plugged.py"), {"pkg/__init__.py", "pkg/d.py"})

    def test_pytest_plugins_that_is_no_literal_is_unparsed(self):
        self.graph.closure("plugged_dynamic.py", "plugged_dynamic.py")
        self.assertEqual(self.graph.unparsed, {"plugged_dynamic.py"})

    def test_pytest_plugins_string_splits_on_commas(self):
        self.assertEqual(self.graph.closure("plugged_csv.py", "plugged_csv.py"), {"pkg/__init__.py", "pkg/b.py", "pkg/d.py"})

    def test_pytest_plugins_changed_after_assignment_is_unparsed(self):
        self.graph.closure("plugged_aug.py", "plugged_aug.py")
        self.assertEqual(self.graph.unparsed, {"plugged_aug.py"})

    def test_package_init_linked_outside_the_tree_moves_the_import_base(self):
        self.assertEqual(self.graph.closure("deep/pkg/test_a.py", "deep/pkg/test_a.py"), {"deep/pkg/__init__.py", "deep/helper.py"})

    def test_transitive_import_resolves_from_the_test_sys_path(self):
        self.assertEqual(
            self.graph.closure("unit/test_t.py", "unit/test_t.py"),
            {"testlib/__init__.py", "testlib/fake.py", "unit/unit_fixtures.py"},
        )

    def test_conftest_closure_resolves_from_the_test_sys_path(self):
        self.assertEqual(self.graph.closure("fixt/conftest.py", "fixt/unit/test_f.py"), {"fixt/unit/factories.py"})

    def test_init_link_reaching_no_file_keeps_its_directory_on_the_import_path(self):
        self.assertEqual(
            self.graph.closure("dang/unit/test_x.py", "dang/unit/test_x.py"),
            {"dang/unit/__init__.py", "dang/unit/helpers.py"},
        )

    def test_pytest_plugins_set_other_than_by_plain_assignment_is_unparsed(self):
        plugged = ("alias", "globals", "getattr", "nfkc", "escape", "concat", "lambda")
        for path in (f"plugged_{name}.py" for name in plugged):
            with self.subTest(path):
                self.graph.closure(path, path)
                self.assertIn(path, self.graph.unparsed)

    def test_file_that_may_change_the_import_path_is_unparsed(self):
        pathed = (
            "insert",
            "alias",
            "from",
            "site",
            "space",
            "nfkc",
            "getattr",
            "other",
            "attr",
            "package",
            "prepend",
            "pytester",
            "monkeypatch",
            "patch",
            "meta",
            "alias_package",
            "extend",
            "listed",
            "string_package",
            "walk",
            "def_package",
        )
        for path in (f"pathed_{name}.py" for name in pathed):
            with self.subTest(path):
                self.graph.closure(path, path)
                self.assertIn(path, self.graph.unparsed)

    def test_plain_sys_import_stays_parsed(self):
        self.graph.closure("unpathed.py", "unpathed.py")
        self.assertEqual(self.graph.unparsed, set())

    def test_reading_or_naming_import_path_words_stays_parsed(self):
        for name in ("local", "child", "list", "iterate"):
            path = f"unpathed_{name}.py"
            with self.subTest(path):
                self.graph.closure(path, path)
                self.assertNotIn(path, self.graph.unparsed)

    def test_getattr_method_of_a_class_stays_parsed(self):
        self.graph.closure("method_getattr.py", "method_getattr.py")
        self.assertEqual(self.graph.unparsed, set())

    def test_directory_named_no_identifier_is_the_import_base(self):
        self.assertEqual(
            self.graph.closure("hy-dir/test_h.py", "hy-dir/test_h.py"),
            {"hy-dir/__init__.py", "hy-dir/helpers.py"},
        )

    def test_module_found_only_as_another_file_counts_and_is_unparsed(self):
        closure = self.graph.closure("hooks/user.py", "hooks/user.py")
        self.assertIn("hooks/hooked.pyx", closure)
        for other in ("hooks/plain.yaml", "hooks/pytest.ini", "hooks/plain/schema.json"):
            self.assertNotIn(other, closure)
        self.assertIn("hooks/hooked.pyx", self.graph.unparsed)

    def test_module_file_on_disk_but_no_tree_file_counts_and_only_a_binary_is_unparsed(self):
        tag = ".cpython-399-other.so"
        binaries = ["hooks/plain" + tag, "hooks/uses" + tag, "star/inner/__init__" + tag, "pkg/sub/__init__.pyd"]
        generated = ["hooks/generated.py", "star/gen_only.py", "star/gen_pkg/__init__.py"]
        others = ["hooks/plain.json", "hooks/plainer.py", "star/notes.txt"]
        for path in binaries + generated + others:
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            (self.root / path).write_bytes(b"")
        (self.root / "hooks/uses.py").write_text("import plain\nimport generated\nfrom star import *\n", encoding="utf-8")
        files = dict.fromkeys([*FILES, *LINKS, "hooks/uses.py"], "blob")
        for disk in (True, False):
            with self.subTest(disk=disk):
                graph = ImportGraph(self.root, Tree(files, LINKS, self.root, disk), (".",))
                closure = graph.closure("hooks/uses.py", "hooks/uses.py") | graph.closure("pkg/sub/c.py", "pkg/sub/c.py")
                self.assertIn("hooks/plain.py", closure)
                for path in binaries + generated:
                    self.assertEqual(path in closure, disk, path)
                for path in binaries:
                    self.assertEqual(path in graph.unparsed, disk, path)
                self.assertEqual(set(graph.disk_sources), set(generated) if disk else set())
                for path in generated + others:
                    self.assertNotIn(path, graph.unparsed)
                for path in others:
                    self.assertNotIn(path, closure)

    def test_a_debug_build_extension_module_counts_for_its_module(self):
        stored = ["dbg/fast_d.cp312-win_amd64.pyd", "dbg/slow_d.pyd"]
        (self.root / "dbg").mkdir()
        (self.root / "dbg/test_d.py").write_text("import fast\nimport slow\nimport built\n", encoding="utf-8")
        (self.root / "dbg/built_d.pyd").write_bytes(b"")
        tree = Tree(dict.fromkeys(["dbg/test_d.py", *stored], "blob"), {}, self.root, True)
        graph = ImportGraph(self.root, tree, (".",))
        closure = graph.closure("dbg/test_d.py", "dbg/test_d.py")
        self.assertLessEqual({*stored, "dbg/built_d.pyd"}, closure)
        self.assertLessEqual({*stored, "dbg/built_d.pyd"}, graph.unparsed)

    def test_setting_or_deleting_an_import_path_through_a_dunder_method_is_unparsed(self):
        sources = {
            "dunder/set.py": "import sys\nsys.__setattr__('pa' + 'th', ['scripts'])\n",
            "dunder/unset.py": "import site\nsite.__delattr__('ENABLE_' + 'USER_SITE')\n",
        }
        (self.root / "dunder").mkdir()
        for path, text in sources.items():
            (self.root / path).write_text(text, encoding="utf-8")
        graph = ImportGraph(self.root, Tree(dict.fromkeys(sources, "blob"), {}, self.root, True), (".",))
        for path in sources:
            with self.subTest(path):
                graph.closure(path, path)
                self.assertIn(path, graph.unparsed)

    def test_root_package_leaves_every_file_unparsed(self):
        files = dict.fromkeys(["__init__.py", "plugged.py", "pkg/__init__.py", "pkg/d.py"], "blob")
        graph = ImportGraph(self.root, Tree(files, {}, self.root, True), (".",))
        graph.closure("plugged.py", "plugged.py")
        self.assertIn("plugged.py", graph.unparsed)

    def test_root_package_leaves_a_module_without_absolute_imports_unparsed(self):
        files = dict.fromkeys(["__init__.py", *(path for path in FILES if path.startswith("pkg/"))], "blob")
        graph = ImportGraph(self.root, Tree(files, {}, self.root, True), (".",))
        graph.closure("pkg/a.py", "pkg/a.py")
        self.assertIn("pkg/sub/c.py", graph.unparsed)

    def test_closure_holds_every_package_init_python_runs(self):
        self.assertEqual(
            self.graph.closure("app/tests/test_a.py", "app/tests/test_a.py"),
            {"app/__init__.py", "app/mod.py", "app/tests/__init__.py"},
        )


class SharedGraphTest(unittest.TestCase):
    def test_one_graph_queried_in_sequence_answers_as_a_fresh_graph_per_query(self):
        for rooted in ({}, {"__init__.py": ""}):
            repo = Repo({**SHARED, **rooted}, CONFIG)
            self.addCleanup(repo.close)
            for link, target in SHARED_LINKS.items():
                (repo.root / link).symlink_to(target)
            base = repo.commit("links")
            repo.write({"tests/test_new.py": "import src.util.extra\n", "src/calc.py": "import src.util.extra\n"})
            (repo.root / "src/legacy.py").unlink()
            config = load(repo.root)
            sides = repo.sides(base)
            worktree = sides["worktree"][0]
            tests = [test for test in candidates(config, "unit", set(worktree), []) if test.endswith(".py")]
            for name, side in sides.items():
                with self.subTest(rooted=bool(rooted), side=name):
                    self.assertEqual(_cold(config, side, tests), _warm(config, side, tests))
