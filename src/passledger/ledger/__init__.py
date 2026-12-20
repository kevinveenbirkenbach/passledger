from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Iterable
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS passes (
    fingerprint TEXT PRIMARY KEY,
    test_path   TEXT NOT NULL,
    suite       TEXT NOT NULL,
    passed_at   REAL NOT NULL,
    duration_s  REAL NOT NULL
)
"""
FAILURES = """
CREATE TABLE IF NOT EXISTS failures (
    fingerprint TEXT PRIMARY KEY,
    failed_at   REAL NOT NULL
)
"""
PASSED = "SELECT fingerprint FROM passes WHERE fingerprint IN (SELECT value FROM json_each(?))"
FAILED = "SELECT fingerprint FROM failures WHERE fingerprint IN (SELECT value FROM json_each(?))"
FAILED_SINCE = FAILED + " AND failed_at > ?"


class Ledger:
    """
    Args:
        path: the SQLite file; its directory is created on first use.
    """

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=60)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute(SCHEMA)
        self.db.execute(FAILURES)

    def close(self) -> None:
        self.db.close()

    def _present(self, query: str, fingerprints: Iterable[str]) -> set[str]:
        rows = self.db.execute(query, (json.dumps(sorted(set(fingerprints))),))
        return {row[0] for row in rows}

    def passed(self, fingerprints: Iterable[str]) -> set[str]:
        return self._present(PASSED, fingerprints)

    def failed(self, fingerprints: Iterable[str]) -> set[str]:
        """
        Args:
            fingerprints: fingerprints to look up.

        Returns:
            Those a run saw fail, which the base proof never skips.
        """
        return self._present(FAILED, fingerprints)

    def failed_since(self, fingerprints: Iterable[str], since: float) -> set[str]:
        """
        Args:
            fingerprints: fingerprints to look up.
            since: a Unix time, such as when the plan of a run was written.

        Returns:
            Those a run marked failed after that time, such as a run that
            overlapped this one and failed under the same fingerprint.
        """
        rows = self.db.execute(FAILED_SINCE, (json.dumps(sorted(set(fingerprints))), since))
        return {row[0] for row in rows}

    def record(self, rows: Iterable[tuple[str, str, str, float]]) -> int:
        """
        Args:
            rows: (fingerprint, test path, suite, duration in seconds) per passed test file.

        Returns:
            The number of rows written.
        """
        now = time.time()
        with self.db:
            cursor = self.db.executemany(
                "INSERT OR REPLACE INTO passes VALUES (?, ?, ?, ?, ?)",
                [(fp, path, suite, now, duration) for fp, path, suite, duration in rows],
            )
        return cursor.rowcount

    def revoke(self, fingerprints: Iterable[str]) -> int:
        """
        Args:
            fingerprints: fingerprints a run has just seen fail.

        Returns:
            The number of pass rows deleted; each fingerprint is also marked
            failed.
        """
        values = json.dumps(sorted(set(fingerprints)))
        with self.db:
            cursor = self.db.execute(
                "DELETE FROM passes WHERE fingerprint IN (SELECT value FROM json_each(?))",
                (values,),
            )
            self.db.execute("INSERT OR REPLACE INTO failures SELECT value, ? FROM json_each(?)", (time.time(), values))
        return cursor.rowcount

    def durations(self, paths: Iterable[str]) -> dict[str, float]:
        result = {}
        for path in set(paths):
            row = self.db.execute(
                "SELECT duration_s FROM passes WHERE test_path = ? ORDER BY passed_at DESC LIMIT 1", (path,)
            ).fetchone()
            if row:
                result[path] = row[0]
        return result

    def prune(self, older_than_s: float) -> int:
        with self.db:
            cursor = self.db.execute("DELETE FROM passes WHERE passed_at < ?", (time.time() - older_than_s,))
        return cursor.rowcount
