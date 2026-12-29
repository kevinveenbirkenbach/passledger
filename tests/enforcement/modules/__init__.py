CONFIG = """
[tool.passledger]
ledger = ".ledger/ledger.sqlite3"
{extra}
[[tool.passledger.suite]]
name = "unit"
tests = ["tests/test_*.py"]
"""
BASE = CONFIG.format(extra='base = "main"\nbase-proof = "true"')
ANYWHERE = CONFIG.format(extra="").replace("tests/test_*.py", "**/test_*.py")
TEST = ["tests/test_a.py"]
