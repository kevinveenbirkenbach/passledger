CREATE TABLE IF NOT EXISTS passes (
    fingerprint TEXT PRIMARY KEY,
    test_path   TEXT NOT NULL,
    suite       TEXT NOT NULL,
    passed_at   REAL NOT NULL,
    duration_s  REAL NOT NULL
)
