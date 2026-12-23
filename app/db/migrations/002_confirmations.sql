CREATE TABLE confirmations (
    preview_id TEXT PRIMARY KEY,
    actor BLOB NOT NULL REFERENCES sessions(token_digest) ON DELETE CASCADE,
    fingerprint BLOB NOT NULL,
    expires_at INTEGER NOT NULL
) STRICT;
CREATE INDEX confirmation_expiry ON confirmations(expires_at);
CREATE INDEX session_expiry ON sessions(expires_at);
INSERT INTO schema_migrations(revision) VALUES(2);
PRAGMA user_version=2;
