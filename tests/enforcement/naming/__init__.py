CONFIG = """
[tool.passledger]
ledger = ".ledger/ledger.sqlite3"
python-roots = ["src"]

[[tool.passledger.suite]]
name = "unit"
tests = ["tests/**/test_*.py"]
"""
