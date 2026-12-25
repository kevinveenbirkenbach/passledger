import os
import unittest
from pathlib import Path
from unittest import mock

from tests.observe.fixtures import CONFIG, HEADER, observed, search_path
from tests.repo import Repo

CERTIFICATES = {
    "authority": 'import pytest\nimport ssl\n\n\ndef test_authority():\n    with pytest.raises(ssl.SSLError):\n        ssl.create_default_context(cafile=str(ROOT / "certs" / "ca.pem"))\n',
    "authorities": 'import ssl\n\n\ndef test_authorities():\n    assert ssl.create_default_context(capath=ROOT / "certs")\n',
    "environment": (
        'import ssl\n\n\ndef test_environment(monkeypatch):\n    monkeypatch.setenv("SSL_CERT_FILE", str(ROOT / "certs" / "ca.pem"))\n'
        "    assert ssl.create_default_context()\n"
    ),
    "directory": (
        "import os\nimport ssl\n\n\ndef test_directory(monkeypatch):\n"
        '    monkeypatch.setenv("SSL_CERT_DIR", os.pathsep.join(["/nowhere", str(ROOT / "certs")]))\n    assert ssl.create_default_context()\n'
    ),
    "server": (
        "import pytest\nimport ssl\n\n\ndef test_server():\n    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)\n"
        '    with pytest.raises(ssl.SSLError):\n        context.load_cert_chain(ROOT / "certs" / "ca.pem", keyfile=ROOT / "certs" / "ca.key")\n'
    ),
}
EXPECTED = {
    "authority": ("certs/ca.pem",),
    "authorities": ("certs/**",),
    "environment": ("certs/ca.pem",),
    "directory": ("certs/**",),
    "server": ("certs/ca.key", "certs/ca.pem"),
}


class ObservedCertificatesTest(unittest.TestCase):
    def test_a_file_openssl_opens_itself_is_proposed(self):
        files = {f"tests/test_{name}.py": HEADER + body for name, body in CERTIFICATES.items()}
        repo = Repo({"certs/ca.pem": "no certificate\n", "certs/ca.key": "no key\n"} | files, CONFIG)
        self.addCleanup(repo.close)
        with mock.patch.dict(os.environ, {"PYTHONPATH": search_path()}):
            results = {Path(result.test).stem.removeprefix("test_"): result for result in observed(repo, False).results}
        for name, values in EXPECTED.items():
            with self.subTest(name):
                self.assertEqual((results[name].reasons, results[name].values), ({}, values))
