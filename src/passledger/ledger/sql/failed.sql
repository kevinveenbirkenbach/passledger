SELECT fingerprint FROM failures WHERE fingerprint IN (SELECT value FROM json_each(?))
