from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import passledger
from passledger.config import load
from passledger.observe.session import Observation, observe
from tests._repo import Repo

CONFIG = """
[tool.passledger]
ledger = ".ledger/ledger.sqlite3"
global = ["conftest.py"]

[[tool.passledger.suite]]
name = "unit"
tests = ["tests/**/test_*.py"]
runner-args = ["-q"]

[[tool.passledger.default]]
test = '^tests/'
inputs = ["**"]
"""

HEADER = "import os\nimport pathlib\nimport sys\n\nROOT = pathlib.Path(__file__).parents[1]\n\n\n"

DATA = {
    "data/a.yml": "a: 1\n",
    "data/b.yml": "b: 1\n",
    "data/nested/c.yml": "c: 1\n",
    "lib/__init__.py": "",
    "lib/static.py": "VALUE = 1\n",
    "lib/dynamic.py": "VALUE = 2\n",
    "lib/bypath.py": "VALUE = 3\n",
    "lib/mapped.py": "VALUE = 4\n",
}

LIBRARY = {
    "ansible/__init__.py": "",
    "ansible/utils/__init__.py": "",
    "ansible/utils/display.py": 'import ctypes.util\n\nLIBC = ctypes.cdll.LoadLibrary(ctypes.util.find_library("c"))\nPID = LIBC.getpid()\n',
    "ansible/utils/vars.py": (
        "import os\nimport shutil\nimport subprocess\nimport uuid\n\n"
        'IP = shutil.which("ip", path=os.pathsep.join([os.environ["PATH"], "/sbin", "/usr/sbin"]))\n'
        "uuid._GETTERS[:] = [uuid._ip_getnode]\nNODE = uuid.getnode()\n\n\n"
        'def link():\n    return subprocess.run([IP, "link"], capture_output=True, check=False).returncode\n'
    ),
    "ansible/module_utils/__init__.py": "",
    "ansible/module_utils/compat/__init__.py": "",
    "ansible/module_utils/compat/selinux.py": "import ctypes\n\nLIB = ctypes.CDLL(None)\n\n\ndef pid():\n    return LIB.getpid()\n",
    "vendorlib/__init__.py": "",
    "vendorlib/probe.py": 'import ctypes.util\n\nNAME = ctypes.util.find_library("c")\n',
    "lxml/__init__.py": "",
}


def cached(name: str) -> str:
    """
    Args:
        name: a module of the fixture's `lib` package.

    Returns:
        The repository path of its compiled form in `lib/__pycache__`.
    """
    return f"lib/__pycache__/{name}.{sys.implementation.cache_tag}.pyc"


def library() -> tempfile.TemporaryDirectory:
    """
    Returns:
        A directory outside any fixture repository holding fake installed
        packages: ansible-core modules that start allowlisted probes, a
        library that starts the same probe without being listed, and lxml.
    """
    folder = tempfile.TemporaryDirectory()
    for path, text in LIBRARY.items():
        target = Path(folder.name) / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    return folder


def search_path(*folders: str) -> str:
    """
    Args:
        folders: directories the interpreters observe starts import from first.

    Returns:
        A `PYTHONPATH` for those interpreters that holds the folders, then the
        passledger under test, then the current `PYTHONPATH`.
    """
    current = [os.environ.get("PYTHONPATH")]
    return os.pathsep.join([*folders, str(Path(passledger.__file__).resolve().parents[1]), *filter(None, current)])


def observed(repo: Repo, check: bool) -> Observation:
    """
    Args:
        repo: a fixture repository whose suite is `unit`.
        check: check the narrower test files instead of proposing for the rest.

    Returns:
        What observe finds over the whole suite.
    """
    return observe(load(repo.root), "unit", [], check)
