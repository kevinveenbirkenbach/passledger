INSERT OR REPLACE INTO passes SELECT ?, ?, ?, ?, ? WHERE NOT EXISTS (SELECT 1 FROM failures WHERE fingerprint = ? AND failed_at > ?)
