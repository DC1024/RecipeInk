-- M2 pages are irreplaceable published data, not part of the disposable cache.
CREATE TABLE display_pages (
    batch TEXT NOT NULL REFERENCES display_batches(batch) ON DELETE CASCADE,
    page INTEGER NOT NULL CHECK(page>0),
    content TEXT NOT NULL CHECK(json_type(content)='object'),
    png BLOB NOT NULL CHECK(length(png)>0),
    PRIMARY KEY(batch,page)
) STRICT;
CREATE TRIGGER frozen_page BEFORE UPDATE ON display_pages
BEGIN SELECT RAISE(ABORT,'immutable_page'); END;
CREATE TABLE screen_mode (
    batch TEXT PRIMARY KEY REFERENCES display_batches(batch) ON DELETE CASCADE,
    seconds INTEGER NOT NULL CHECK(seconds BETWEEN 2 AND 86400)
) STRICT;
INSERT INTO schema_migrations(revision) VALUES(3);
PRAGMA user_version=3;
