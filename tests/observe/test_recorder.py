import os
import py_compile
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

from passledger.observe import recorder
from passledger.observe.frames import Frames
from passledger.observe.links import Links
from passledger.observe.probes import CALLS_AUDITED
from tests.observe.fixtures import (
    CONFIG,
    DATA,
    HEADER,
    cached,
    library,
    observed,
    search_path,
)
from tests.repo import Repo

PROGRAMS = Path(__file__).parent / "bin"
PYC = f"__pycache__/config.{sys.implementation.cache_tag}.pyc"
START = 'sys.audit("passledger.glob", {})'
END = 'sys.audit("passledger.glob.end")'
YAML = '("data/*.yml",)'
NESTED_YAML = '("data/nested/*.yml",)'
LIST_DATA = 'assert sorted(os.listdir(ROOT / "data"))'
LIST_NESTED = 'assert os.listdir(ROOT / "data" / "nested")'


def scoped(patterns, *lines):
    return [START.format(patterns), "try:", *(f"    {line}" for line in lines), "finally:", f"    {END}"]


def body(name, *lines):
    return f"def test_{name}():\n" + "".join(f"    {line}\n" for line in lines)


BODIES = {
    "plain": "def test_plain():\n    assert ROOT\n",
    "probe_root": 'def test_probe_root():\n    assert not os.path.exists(ROOT / "pytest.ini")\n',
    "stat": 'def test_stat():\n    assert os.path.isfile(ROOT / "data" / "a.yml")\n',
    "listing": 'def test_listing():\n    assert sorted(os.listdir(ROOT / "data"))\n',
    "read": 'def test_read():\n    assert (ROOT / "data" / "a.yml").read_text()\n',
    "missing": 'def test_missing():\n    assert not (ROOT / "data" / "nested" / "gone.yml").exists()\n',
    "outside_link": (
        "def test_outside_link(tmp_path):\n"
        '    (tmp_path / "alias").symlink_to(ROOT / "data")\n'
        '    assert (tmp_path / "alias" / "a.yml").read_text()\n'
    ),
    "outside_chain": (
        "def test_outside_chain(tmp_path):\n"
        '    (tmp_path / "alias").symlink_to(ROOT / "pointer")\n'
        '    assert (tmp_path / "alias").read_text()\n'
    ),
    "chdir": 'def test_chdir(monkeypatch):\n    monkeypatch.chdir(ROOT / "data" / "nested")\n    with open("c.yml") as handle:\n        assert handle.read()\n',
    "relative": 'def test_relative():\n    assert not os.path.exists("c.yml")\n',
    "bypath": (
        "import importlib.util\n\n\ndef test_bypath():\n"
        '    spec = importlib.util.spec_from_file_location("bypath", ROOT / "lib" / "bypath.py")\n'
        "    module = importlib.util.module_from_spec(spec)\n    spec.loader.exec_module(module)\n    assert module.VALUE == 3\n"
    ),
    "mapped": f'def test_mapped():\n    assert (ROOT / "{cached("mapped")}").read_bytes()\n',
    "sourceless": f'def test_sourceless():\n    assert (ROOT / "{cached("gone")}").read_bytes()\n',
    "linked_sourceless": f'def test_linked_sourceless():\n    assert (ROOT / "hop" / ".." / ".." / "{cached("gone")}").read_bytes()\n',
    "pyc_write": 'def test_pyc_write():\n    assert (ROOT / "scratch.pyc").write_bytes(b"x")\n',
    "updir": 'def test_updir():\n    assert (ROOT / "hop" / ".." / "a.yml").read_text()\n',
    "updir_pyc": f'def test_updir_pyc():\n    assert (ROOT / "hop" / ".." / "{PYC}").read_bytes()\n',
    "closure": 'import importlib\n\nimport lib.static\n\n\ndef test_closure():\n    assert importlib.import_module("lib.dynamic").VALUE > lib.static.VALUE\n',
    "imports_only": "import lib.static\n\n\ndef test_imports_only():\n    assert lib.static.VALUE\n",
    "package_only": "import lib\n\n\ndef test_package_only():\n    assert lib\n",
    "linked_import": "import alias.static\n\n\ndef test_linked_import():\n    assert alias.static.VALUE\n",
    "linked_init": "import pkg.leaf\n\n\ndef test_linked_init():\n    assert pkg.leaf.VALUE\n",
    "linked_suffix": "import mod\n\n\ndef test_linked_suffix():\n    assert mod.VALUE\n",
    "process": 'import subprocess\n\n\ndef test_process():\n    subprocess.run([sys.executable, "--version"], check=True, capture_output=True)\n',
    "pool": (
        "import concurrent.futures\nimport multiprocessing\n\n\ndef test_pool():\n"
        '    context = multiprocessing.get_context("spawn")\n'
        "    with concurrent.futures.ProcessPoolExecutor(1, mp_context=context) as pool:\n"
        "        assert pool.submit(abs, -1).result() == 1\n"
    ),
    "sqlite": 'import sqlite3\n\n\ndef test_sqlite():\n    sqlite3.connect(":memory:").close()\n',
    "ctypes": "import ctypes\n\n\ndef test_ctypes():\n    assert ctypes.CDLL(None)\n",
    "lxml": "import lxml\n\n\ndef test_lxml():\n    assert lxml\n",
    "unresolvable": (
        "def test_unresolvable(tmp_path, monkeypatch):\n"
        '    gone = tmp_path / "gone"\n    gone.mkdir()\n    monkeypatch.chdir(gone)\n    gone.rmdir()\n'
        '    assert not os.path.exists("missing.txt")\n'
    ),
    "skipped": 'import pytest\n\n\ndef test_skipped():\n    pytest.skip("not here")\n',
    "xfailed": "import pytest\n\n\n@pytest.mark.xfail(strict=True)\ndef test_xfailed():\n    assert ROOT is None\n",
    "allowed": (
        "import ansible.utils.display\nimport ansible.utils.vars\n\n\n"
        "def test_allowed():\n    assert ansible.utils.display.PID and ansible.utils.vars.NODE\n"
    ),
    "selinux_load": "import ansible.module_utils.compat.selinux\n\n\ndef test_selinux_load():\n    assert ansible.module_utils.compat.selinux.LIB\n",
    "unlisted": "import vendorlib.probe\n\n\ndef test_unlisted():\n    assert vendorlib.probe.NAME\n",
    "self_probe": 'import ctypes.util\n\n\ndef test_self_probe():\n    assert ctypes.util.find_library("c")\n',
    "selinux_call": "from ansible.module_utils.compat import selinux\n\n\ndef test_selinux_call():\n    assert selinux.pid()\n",
    "ip_call": "from ansible.utils import vars as ansible_vars\n\n\ndef test_ip_call():\n    ansible_vars.link()\n",
    "glob_listing": body("glob_listing", *scoped(YAML, LIST_DATA)),
    "glob_walk": body("glob_walk", *scoped('["data/*.yml"]', 'assert [path for path, _, _ in os.walk(ROOT / "data") if os.path.isdir(path)]')),
    "glob_read": body("glob_read", *scoped(YAML, LIST_DATA, 'assert (ROOT / "data" / "a.yml").read_text()')),
    "glob_unended": body("glob_unended", START.format(YAML), LIST_DATA),
    "glob_nested": body("glob_nested", *scoped(YAML, LIST_DATA, *scoped(NESTED_YAML, LIST_NESTED))),
    "glob_nested_unended": body("glob_nested_unended", START.format(YAML), *scoped(NESTED_YAML, LIST_NESTED), LIST_DATA),
    "glob_invalid": body("glob_invalid", *scoped('("data/*.yml", "data/a b.yml")', LIST_DATA)),
    "glob_unstarted": body("glob_unstarted", END),
    "glob_absolute": body("glob_absolute", *scoped('("/data/*.yml",)', LIST_DATA)),
    "glob_dotdot": body("glob_dotdot", *scoped('("data/../lib/*.py",)', LIST_DATA)),
    "glob_linked": body("glob_linked", *scoped(YAML, LIST_DATA, 'assert os.listdir(ROOT / "hop")')),
    "returning_hop": body("returning_hop", 'assert open(f"/usr/..{ROOT}/hop/../a.yml").read()'),
    "glob_returning": body("glob_returning", *scoped(YAML, 'assert os.listdir(ROOT / ".." / ROOT.name / "data")')),
    "glob_linked_back": body("glob_linked_back", *scoped(YAML, 'assert os.listdir(ROOT / "alias" / ".." / "data")')),
    "glob_resumed": (
        f"def found():\n    {START.format(NESTED_YAML)}\n    yield 1\n    yield {LIST_NESTED[len('assert '):]}\n    {END}\n\n\n"
        f"def helper(walk):\n    {START.format(YAML)}\n    try:\n        return next(walk)\n    finally:\n        {END}\n\n\n"
        + body("glob_resumed", "walk = found()", "assert next(walk)", "assert helper(walk)")
    ),
    "glob_generator": (
        f"def found():\n    {START.format(YAML)}\n    try:\n        yield sorted(os.listdir(ROOT / 'data'))\n    finally:\n        {END}\n\n\n"
        + body("glob_generator", "walk = found()", "assert next(walk)", LIST_NESTED, "walk.close()")
    ),
}


class RecorderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = library()
        cls.addClassCleanup(folder.cleanup)
        outside = tempfile.TemporaryDirectory()
        cls.addClassCleanup(outside.cleanup)
        stray = Path(outside.name) / PYC
        stray.parent.mkdir()
        stray.write_bytes(b"compiled")
        reach = f'ROOT / ".." / "{Path(outside.name).name}" / "{PYC}"'
        bodies = BODIES | {"outside_pyc": f"def test_outside_pyc():\n    assert ({reach}).read_bytes()\n"}
        repo = Repo(DATA | {f"tests/test_{name}.py": HEADER + body for name, body in bodies.items()}, CONFIG)
        cls.addClassCleanup(repo.close)
        py_compile.compile(str(repo.root / "lib/bypath.py"), cfile=str(repo.root / cached("bypath")), doraise=True)
        repo.write({cached("mapped"): "compiled", cached("gone"): "compiled", f"data/{PYC}": "compiled", "data/config.py": "VALUE = 5\n"})
        (repo.root / "hop").symlink_to("data/nested")
        (repo.root / "alias").symlink_to("lib")
        repo.write({"pkg/leaf.py": "VALUE = 1\n", "package_body.py": "VALUE = 2\n", "mod_source.txt": "VALUE = 3\n"})
        (repo.root / "pkg/__init__.py").symlink_to("../package_body.py")
        (repo.root / "mod.py").symlink_to("mod_source.txt")
        (repo.root / "pointer").symlink_to("data/a.yml")
        repo.commit("hop")
        programs = os.pathsep.join([str(PROGRAMS), os.environ["PATH"]])
        with mock.patch.dict(os.environ, {"PYTHONPATH": search_path(folder.name), "PATH": programs}):
            cls.observation = observed(repo, False)
        cls.results = {result.test: result for result in cls.observation.results}

    def proposal(self, name):
        result = self.results[f"tests/test_{name}.py"]
        self.assertEqual(result.reasons, {})
        return list(result.values)

    def reasons(self, name):
        return set(self.results[f"tests/test_{name}.py"].reasons)

    def test_a_file_a_test_stats_is_proposed(self):
        self.assertEqual(self.proposal("stat"), ["data/a.yml"])

    def test_a_listing_widens_to_every_file_beneath_the_directory(self):
        self.assertEqual(self.proposal("listing"), ["data/**"])

    def test_a_read_alone_does_not_widen(self):
        self.assertEqual(self.proposal("read"), ["data/a.yml"])

    def test_a_read_through_a_link_outside_the_repository_is_proposed_where_the_link_leads(self):
        self.assertEqual(self.proposal("outside_link"), ["data/a.yml"])

    def test_a_link_outside_the_repository_to_a_link_inside_keeps_the_inner_link(self):
        self.assertEqual(self.proposal("outside_chain"), ["data/a.yml", "pointer"])

    def test_a_missing_path_widens_to_its_parent_directory(self):
        self.assertEqual(self.proposal("missing"), ["data/nested/**"])

    def test_a_relative_path_resolves_in_the_directory_the_test_changed_to(self):
        self.assertEqual(self.proposal("chdir"), ["data/nested/c.yml"])

    def test_a_relative_path_resolves_in_the_working_directory_otherwise(self):
        self.assertEqual(self.proposal("relative"), ["**"])

    def test_a_module_loaded_by_path_beside_a_warm_cache_proposes_its_source(self):
        self.assertEqual(self.proposal("bypath"), ["lib/bypath.py"])

    def test_an_opened_compiled_module_maps_to_its_source(self):
        self.assertEqual(self.proposal("mapped"), ["lib/mapped.py"])

    def test_a_compiled_module_without_source_is_unrecordable(self):
        self.assertIn("pyc without source", self.reasons("sourceless"))

    def test_writing_a_compiled_module_proposes_nothing(self):
        self.assertEqual(self.proposal("pyc_write"), ["tests/test_pyc_write.py"])

    def test_a_parent_step_after_a_link_resolves_where_the_link_leads(self):
        self.assertEqual(self.proposal("updir"), ["data/a.yml", "hop"])

    def test_a_compiled_module_read_after_a_link_and_a_parent_step_maps_to_the_source_where_the_link_leads(self):
        self.assertEqual(self.proposal("updir_pyc"), ["data/config.py", "hop"])

    def test_a_compiled_module_without_source_reached_by_a_parent_step_out_of_the_repository_proposes_nothing(self):
        self.assertEqual(self.proposal("outside_pyc"), ["tests/test_outside_pyc.py"])

    def test_a_compiled_module_without_source_reached_by_a_link_and_parent_steps_back_into_the_repository_is_unrecordable(self):
        self.assertIn("pyc without source", self.reasons("linked_sourceless"))

    def test_the_static_import_closure_is_dropped_but_a_dynamic_import_stays(self):
        self.assertEqual(self.proposal("closure"), ["lib/dynamic.py"])

    def test_a_test_reading_nothing_beyond_its_imports_is_proposed_the_modules_it_imports(self):
        self.assertEqual(self.proposal("imports_only"), ["lib/static.py"])

    def test_a_test_importing_only_a_package_is_proposed_its_init(self):
        self.assertEqual(self.proposal("package_only"), ["lib/__init__.py"])

    def test_a_module_imported_through_a_linked_package_is_proposed_where_the_link_leads(self):
        self.assertEqual(self.proposal("linked_import"), ["lib/static.py"])

    def test_a_linked_package_initializer_gives_way_to_the_module_imported_beneath_it(self):
        self.assertEqual(self.proposal("linked_init"), ["pkg/leaf.py"])

    def test_a_module_linked_to_a_file_without_a_python_suffix_is_proposed_that_file(self):
        self.assertEqual(self.proposal("linked_suffix"), ["mod_source.txt"])

    def test_probes_without_a_repository_frame_are_ignored(self):
        self.assertEqual(self.proposal("plain"), ["tests/test_plain.py"])

    def test_the_same_probe_from_a_repository_frame_counts(self):
        self.assertEqual(self.proposal("probe_root"), ["**"])

    def test_each_unrecordable_class_is_reported(self):
        classes = {
            "process": "process",
            "pool": "process",
            "sqlite": "sqlite",
            "ctypes": "ctypes",
            "lxml": "lxml",
            "unresolvable": "unresolvable",
            "skipped": "skipped",
            "xfailed": "xfailed",
        }
        for name, reason in classes.items():
            with self.subTest(name):
                self.assertIn(reason, self.reasons(name))

    def test_allowlisted_probes_of_a_library_frame_are_ignored_and_counted(self):
        self.assertEqual(self.proposal("allowed"), ["tests/test_allowed.py"])
        self.assertGreater(self.observation.ignored["ansible-core libc lookup"], 0)
        self.assertGreater(self.observation.ignored["ansible-core uuid.getnode"], 0)

    @unittest.skipUnless(CALLS_AUDITED, "Python before 3.14 raises no ctypes.call_function for an ordinary call")
    def test_a_load_only_probe_is_ignored_where_python_audits_foreign_calls(self):
        self.assertEqual(self.proposal("selinux_load"), ["tests/test_selinux_load.py"])
        self.assertGreater(self.observation.ignored["ansible-core libselinux load"], 0)

    @unittest.skipIf(CALLS_AUDITED, "Python 3.14 and later raise ctypes.call_function for an ordinary call")
    def test_a_load_only_probe_counts_where_python_hides_foreign_calls(self):
        self.assertIn("ctypes", self.reasons("selinux_load"))

    def test_the_same_probe_from_an_unlisted_library_counts(self):
        self.assertIn("process", self.reasons("unlisted"))

    def test_the_same_probe_from_the_test_itself_counts(self):
        self.assertIn("process", self.reasons("self_probe"))

    def test_a_listing_inside_an_ended_glob_scope_is_proposed_as_the_glob(self):
        self.assertEqual(self.proposal("glob_listing"), ["data/*.yml"])

    def test_a_walk_with_stats_inside_an_ended_glob_scope_is_proposed_as_the_glob(self):
        self.assertEqual(self.proposal("glob_walk"), ["data/*.yml"])

    def test_a_read_inside_a_glob_scope_stays_beside_the_glob(self):
        self.assertEqual(self.proposal("glob_read"), ["data/*.yml", "data/a.yml"])

    def test_a_glob_scope_never_ended_records_its_listing_as_usual(self):
        self.assertEqual(self.proposal("glob_unended"), ["data/**"])

    def test_nested_ended_glob_scopes_each_replace_their_own_listing(self):
        self.assertEqual(self.proposal("glob_nested"), ["data/*.yml", "data/nested/*.yml"])

    def test_an_inner_glob_beneath_the_listing_of_an_outer_scope_never_ended_is_dropped(self):
        self.assertEqual(self.proposal("glob_nested_unended"), ["data/**"])

    def test_an_invalid_glob_or_an_end_without_start_is_unrecordable(self):
        self.assertIn("glob", self.reasons("glob_invalid"))
        self.assertIn("glob", self.reasons("glob_unstarted"))

    def test_an_absolute_glob_or_one_with_a_dot_part_is_unrecordable(self):
        self.assertIn("glob", self.reasons("glob_absolute"))
        self.assertIn("glob", self.reasons("glob_dotdot"))

    def test_a_listing_through_a_link_inside_a_glob_scope_records_as_usual(self):
        self.assertEqual(self.proposal("glob_linked"), ["data/*.yml", "data/nested/**", "hop"])

    def test_a_link_behind_an_entry_without_a_link_is_an_input(self):
        self.assertEqual(self.proposal("returning_hop"), ["data/a.yml", "hop"])

    def test_a_listing_that_leaves_the_repository_and_returns_without_a_link_is_proposed_as_the_glob(self):
        self.assertEqual(self.proposal("glob_returning"), ["data/*.yml"])

    def test_a_listing_through_a_link_that_a_later_dot_dot_leaves_records_as_usual(self):
        self.assertIn("alias", self.proposal("glob_linked_back"))

    def test_a_resumed_generator_holds_its_listing_in_its_own_scope(self):
        self.assertEqual(self.proposal("glob_resumed"), ["data/*.yml", "data/nested/**"])

    def test_a_listing_between_two_yields_of_a_generator_helper_records_as_usual(self):
        self.assertEqual(self.proposal("glob_generator"), ["data/*.yml", "data/nested/**"])

    def test_an_allowlisted_library_counts_beyond_its_probe(self):
        self.assertIn("ctypes", self.reasons("selinux_call"))
        self.assertIn("process", self.reasons("ip_call"))


def _wrapper(hook):
    hook(recorder.FORK_EXEC, ("prog",))


def _caller(wrapper, hook):
    wrapper(hook)


def _relabelled(function, filename):
    return types.FunctionType(function.__code__.replace(co_filename=filename), function.__globals__)


class WrapperFrameTest(unittest.TestCase):
    root = Path(recorder.__file__).resolve().parents[3]

    def reasons(self, caller_file):
        observer = recorder.Recorder(str(self.root), os.devnull)
        wrapper = _relabelled(_wrapper, recorder.__file__)
        thread = threading.Thread(target=_relabelled(_caller, caller_file), args=(wrapper, observer._hook))
        thread.start()
        thread.join()
        return set(observer.reasons)

    def test_a_process_started_by_a_caller_outside_the_repository_is_ignored(self):
        self.assertNotIn("process", self.reasons("/nonexistent-plugin/plugin.py"))

    def test_a_process_started_by_a_repository_caller_through_the_wrapper_counts(self):
        self.assertIn("process", self.reasons(str(self.root / "tests" / "caller.py")))


class LinksTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.frames = Frames(str(self.root))
        self.links = Links(self.frames, str(self.root), os.readlink)

    def test_a_long_path_is_put_together_once_and_once_more_for_each_link(self):
        (self.root / "real").mkdir()
        (self.root / "link").symlink_to("real")
        tail = "/".join(["gone"] * 500)
        for path, ways, times in ((f"real/{tail}", [], 1), (f"link/{tail}", [f"real/{tail}"], 2)):
            with self.subTest(path[:4]), mock.patch.object(self.frames, "relative", wraps=self.frames.relative) as relative:
                self.assertEqual(list(self.links.ways(f"{self.root}/{path}")), ways)
                self.assertEqual(relative.call_count, times + 1)

    def test_a_link_beneath_folders_without_one_is_followed(self):
        (self.root / "a/b").mkdir(parents=True)
        (self.root / "a/b/link").symlink_to("../c")
        self.assertEqual(list(self.links.ways(f"{self.root}/a/b/link/x.txt")), ["a/c/x.txt"])


class ReasonTest(unittest.TestCase):
    def details(self, event, *args):
        observer = recorder.Recorder(str(Path(recorder.__file__).resolve().parents[3]), os.devnull)
        observer._event(event, args, sys._getframe())
        return str(observer.reasons)

    def test_a_reason_never_holds_the_data_of_a_call(self):
        calls = {
            "os.system": ("curl --header token=hunter2",),
            "ctypes.create_string_buffer": (b"hunter2", 7),
            "ctypes.create_unicode_buffer": ("hunter2", 7),
            "open": ({"token": "hunter2"}, "r", 0),
        }
        for event, args in calls.items():
            with self.subTest(event):
                self.assertNotIn("hunter2", self.details(event, *args))

    def test_a_reason_names_the_program_or_library_of_a_call(self):
        for event in ("subprocess.Popen", "os.exec", "os.posix_spawn", recorder.FORK_EXEC, "ctypes.dlopen"):
            with self.subTest(event):
                self.assertIn(f"{event} /opt/tool at ", self.details(event, "/opt/tool", ["tool", "hunter2"]))
