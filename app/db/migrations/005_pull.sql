-- Device frames are immutable bytes in output orientation. Only one preceding batch
-- per target can finish an in-flight transfer during the grace period.
CREATE TABLE pull_sets (
    batch TEXT PRIMARY KEY,
    target_id TEXT NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
    manifest TEXT NOT NULL CHECK(json_extract(manifest,'$.batch') IS batch),
    expires_at INTEGER
) STRICT;
CREATE UNIQUE INDEX pull_current ON pull_sets(target_id) WHERE expires_at IS NULL;
CREATE TABLE pull_frames (
    batch TEXT NOT NULL REFERENCES pull_sets(batch) ON DELETE CASCADE,
    page INTEGER NOT NULL CHECK(page>0),
    png BLOB NOT NULL CHECK(length(png)>0),
    PRIMARY KEY(batch,page)
) STRICT;
INSERT INTO schema_migrations(revision) VALUES(5);
PRAGMA user_version=5;
