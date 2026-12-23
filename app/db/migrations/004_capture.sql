-- A receipt is committed with the V1. Never persist a candidate or a search query.
CREATE TABLE capture_receipts (
    actor BLOB NOT NULL REFERENCES sessions(token_digest) ON DELETE CASCADE,
    request_id TEXT NOT NULL,
    candidate_id TEXT NOT NULL,
    fingerprint BLOB NOT NULL,
    recipe_id INTEGER NOT NULL,
    PRIMARY KEY(actor, request_id),
    UNIQUE(actor, candidate_id)
) STRICT;
INSERT INTO schema_migrations(revision) VALUES(4);
PRAGMA user_version=4;
