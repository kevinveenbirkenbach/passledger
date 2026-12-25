CONFIG = """
[tool.passledger]
ledger = ".ledger/ledger.sqlite3"
{extra}
[[tool.passledger.suite]]
name = "unit"
tests = ["tests/test_*.py"]
"""
BASE = CONFIG.format(extra='base = "main"\nbase-proof = "true"')
TEST = ["tests/test_a.py"]
