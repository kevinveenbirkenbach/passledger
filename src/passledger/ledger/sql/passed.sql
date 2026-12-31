SELECT fingerprint FROM passes WHERE fingerprint IN (SELECT value FROM json_each(?))
