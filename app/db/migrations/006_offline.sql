CREATE TABLE custom_dictionary(
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    revision INTEGER NOT NULL CHECK(revision>=0),
    body TEXT NOT NULL CHECK(json_valid(body))
) STRICT;
INSERT INTO custom_dictionary VALUES(1,0,'{"schema_version":1,"terms":[]}');
CREATE TABLE offline_packs(
    pack_id TEXT PRIMARY KEY,
    revision TEXT NOT NULL,
    enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
    body TEXT NOT NULL CHECK(json_valid(body))
) STRICT;
INSERT INTO schema_migrations(revision) VALUES(6);
PRAGMA user_version=6;
