import subprocess
import sys
import unittest

from passledger.observe.probes import CALLS_AUDITED

ORDINARY_CALL = (
    "import ctypes, ctypes.util, sys\n"
    "seen = []\n"
    "libc = ctypes.CDLL(ctypes.util.find_library('c'))\n"
    "getpid = libc.getpid\n"
    "sys.addaudithook(lambda event, args: seen.append(event))\n"
    "getpid()\n"
    "print('ctypes.call_function' in seen)\n"
)


class ProbesTest(unittest.TestCase):
    def test_the_audit_bound_matches_whether_this_python_audits_an_ordinary_foreign_call(self):
        result = subprocess.run([sys.executable, "-I", "-c", ORDINARY_CALL], check=True, capture_output=True, text=True)
        self.assertEqual(result.stdout.strip() == "True", CALLS_AUDITED)


if __name__ == "__main__":
    unittest.main()
