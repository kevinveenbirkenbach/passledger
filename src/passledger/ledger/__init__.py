from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Iterable
from importlib.resources import files
from pathlib import Path

SQL = {
    file.name.removesuffix(".sql"): file.read_text(encoding="utf-8")
    for file in (files(__name__) / "sql").iterdir()
    if file.name.endswith(".sql")
}


class Ledger:
    """
    Args:
        path: the SQLite file; its directory is created on first use; a
            database that holds something but no table `passes`, or a view
            `failures`, is another program's, so it gets no table and raises
            sqlite3.DatabaseError.
    """

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=60)
        if self._foreign():
            self.close()
            raise sqlite3.DatabaseError(f"{path} is a database, but no ledger of passledger")
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute(SQL["passes_table"])
        self.db.execute(SQL["failures_table"])

    def _foreign(self) -> bool:
        kinds = {name.lower(): kind for kind, name in self.db.execute(SQL["contents"])}
        return bool(kinds) and (kinds.get("passes") != "table" or kinds.get("failures") == "view")

    def close(self) -> None:
        self.db.close()

    def _present(self, query: str, fingerprints: Iterable[str]) -> set[str]:
        rows = self.db.execute(query, (json.dumps(sorted(set(fingerprints))),))
        return {row[0] for row in rows}

    def passed(self, fingerprints: Iterable[str]) -> set[str]:
        return self._present(SQL["passed"], fingerprints)

    def failed(self, fingerprints: Iterable[str]) -> set[str]:
        """
        Args:
            fingerprints: fingerprints to look up.

        Returns:
            Those a run saw fail, which the base proof never skips.
        """
        return self._present(SQL["failed"], fingerprints)

    def record(self, rows: Iterable[tuple[str, str, str, float]], since: float) -> int:
        """
        Args:
            rows: (fingerprint, test path, suite, duration in seconds) per passed test file.
            since: a Unix time, such as when the plan of a run was written; a
                fingerprint marked failed after it, such as by a run that
                overlapped this one, gets no pass row.

        Returns:
            The number of rows written.
        """
        now = time.time()
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            cursor = self.db.executemany(
                SQL["record_pass"],
                [(fp, path, suite, now, duration, fp, since) for fp, path, suite, duration in rows],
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
            cursor = self.db.execute(SQL["revoke_passes"], (values,))
            self.db.execute(SQL["mark_failed"], (time.time(), values))
        return cursor.rowcount

    def durations(self, paths: Iterable[str]) -> dict[str, float]:
        result = {}
        for path in set(paths):
            row = self.db.execute(SQL["last_duration"], (path,)).fetchone()
            if row:
                result[path] = row[0]
        return result

    def prune(self, older_than_s: float) -> int:
        with self.db:
            cursor = self.db.execute(SQL["prune_passes"], (time.time() - older_than_s,))
        return cursor.rowcount
