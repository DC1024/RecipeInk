-- M0 schema for a new database. Caller enables foreign_keys and owns the transaction.
CREATE TABLE schema_migrations (
    revision INTEGER PRIMARY KEY CHECK(revision > 0),
    applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
) STRICT;

CREATE TABLE settings (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    history_limit INTEGER NOT NULL DEFAULT 3 CHECK(history_limit > 0),
    cache_limit_bytes INTEGER NOT NULL DEFAULT 20000000 CHECK(cache_limit_bytes >= 0),
    credential_hash TEXT,
    llm_config TEXT CHECK(llm_config IS NULL OR json_type(llm_config)='object'),
    llm_secret_ciphertext BLOB
) STRICT;
INSERT INTO settings(singleton) VALUES(1);
CREATE TABLE sessions (
    token_digest BLOB PRIMARY KEY,
    expires_at INTEGER NOT NULL
) STRICT;

-- The deferred cycle allows V1 and its owning recipe to be inserted together.
CREATE TABLE recipes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL CHECK(length(trim(name)) > 0),
    category TEXT,
    current_version INTEGER NOT NULL CHECK(current_version>0),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (id,current_version) REFERENCES recipe_versions(recipe_id,version)
        DEFERRABLE INITIALLY DEFERRED
) STRICT;
CREATE INDEX recipes_category ON recipes(category,updated_at DESC,id DESC);
CREATE INDEX recipes_updated ON recipes(updated_at DESC,id DESC);
CREATE INDEX recipes_name ON recipes(name COLLATE NOCASE);

CREATE TABLE recipe_versions (
    recipe_id INTEGER NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
    version INTEGER NOT NULL CHECK(version>0),
    doc TEXT NOT NULL CHECK(json_valid(doc) AND json_type(doc,'$.schema_version') IS 'integer'
                          AND json_extract(doc,'$.schema_version') IS 1
                          AND json_type(doc,'$.name') IS 'text'
                          AND length(trim(json_extract(doc,'$.name'))) > 0),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    restored_from INTEGER CHECK(restored_from>0 AND restored_from<version),
    PRIMARY KEY(recipe_id,version)
) STRICT;
CREATE TRIGGER immutable_version BEFORE UPDATE ON recipe_versions
BEGIN SELECT RAISE(ABORT,'immutable_version'); END;
CREATE TRIGGER forward_version BEFORE UPDATE OF current_version ON recipes
WHEN NEW.current_version <> OLD.current_version + 1
BEGIN SELECT RAISE(ABORT,'nonsequential_version'); END;
CREATE TABLE recipe_preferences (
    recipe_id INTEGER PRIMARY KEY REFERENCES recipes(id) ON DELETE CASCADE,
    favorite INTEGER NOT NULL DEFAULT 0 CHECK(favorite IN (0,1)),
    stars INTEGER CHECK(stars BETWEEN 1 AND 5),
    private_notes TEXT NOT NULL DEFAULT ''
) STRICT;
CREATE TABLE capture_requests (
    request_id TEXT PRIMARY KEY,
    payload_digest BLOB NOT NULL,
    recipe_id INTEGER REFERENCES recipes(id) ON DELETE SET NULL,
    expires_at INTEGER NOT NULL
) STRICT;

CREATE TABLE slot_defs (
    key TEXT PRIMARY KEY,
    definition TEXT NOT NULL CHECK(json_extract(definition,'$.key') IS key),
    builtin INTEGER NOT NULL CHECK(builtin IN (0,1))
) STRICT;
CREATE TABLE tags (
    key TEXT PRIMARY KEY,
    definition TEXT NOT NULL CHECK(json_extract(definition,'$.key') IS key),
    builtin INTEGER NOT NULL CHECK(builtin IN (0,1))
) STRICT;
-- One rule may require multiple tags simultaneously. Validate tag sets via Catalog.
CREATE TABLE tag_slots (
    required_tags TEXT NOT NULL CHECK(json_type(required_tags)='array' AND json_array_length(required_tags)>0),
    slot_key TEXT NOT NULL REFERENCES slot_defs(key),
    priority INTEGER NOT NULL UNIQUE,
    builtin INTEGER NOT NULL CHECK(builtin IN (0,1)),
    PRIMARY KEY(required_tags,slot_key)
) STRICT;
CREATE TABLE ingredient_aliases (
    alias TEXT NOT NULL,
    spec TEXT NOT NULL DEFAULT '',
    ingredient_key TEXT NOT NULL,
    default_unit TEXT,
    PRIMARY KEY(alias,spec)
) STRICT;

CREATE TABLE collections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    options TEXT NOT NULL CHECK(json_type(options)='object'),
    revision INTEGER NOT NULL DEFAULT 1 CHECK(revision>0)
) STRICT;
CREATE TABLE collection_items (
    collection_id INTEGER NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
    position INTEGER NOT NULL CHECK(position>0),
    recipe_id INTEGER NOT NULL REFERENCES recipes(id) ON DELETE RESTRICT,
    seen_version INTEGER NOT NULL CHECK(seen_version>0),
    servings INTEGER NOT NULL CHECK(servings>0),
    PRIMARY KEY(collection_id,position)
) STRICT;
CREATE INDEX collection_refs ON collection_items(recipe_id);

CREATE TABLE devices (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1 CHECK(revision>0),
    profile TEXT NOT NULL CHECK(json_type(profile)='object'),
    device_digest BLOB UNIQUE,
    screen_digest BLOB UNIQUE,
    pair_digest BLOB UNIQUE,
    pair_expires_at INTEGER,
    pair_attempts INTEGER NOT NULL DEFAULT 0 CHECK(pair_attempts>=0)
) STRICT;

-- The plan contains ordered pages, resolved labels, units and rendering revision.
-- Snapshots intentionally do not reference prunable versions.
CREATE TABLE display_batches (
    batch TEXT PRIMARY KEY,
    target_id TEXT NOT NULL REFERENCES devices(id) ON DELETE RESTRICT,
    target_revision INTEGER NOT NULL CHECK(target_revision>0),
    item_count INTEGER NOT NULL CHECK(item_count>0),
    start_page INTEGER NOT NULL CHECK(start_page>0),
    plan TEXT NOT NULL CHECK(json_type(plan,'$.pages') IS 'array'
                              AND json_array_length(plan,'$.pages')>=start_page),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(target_id,batch)
) STRICT;
CREATE TABLE display_items (
    batch TEXT NOT NULL REFERENCES display_batches(batch) ON DELETE CASCADE,
    position INTEGER NOT NULL CHECK(position>0),
    recipe_id INTEGER NOT NULL CHECK(recipe_id>0),
    version INTEGER NOT NULL CHECK(version>0),
    servings INTEGER NOT NULL CHECK(servings>0),
    resolved_components TEXT NOT NULL DEFAULT '[]' CHECK(json_type(resolved_components)='array'),
    doc TEXT NOT NULL CHECK(json_extract(doc,'$.schema_version') IS 1),
    PRIMARY KEY(batch,position)
) STRICT;
CREATE INDEX display_refs ON display_items(recipe_id,batch);
CREATE TRIGGER freeze_batch BEFORE UPDATE ON display_batches
BEGIN SELECT RAISE(ABORT,'immutable_batch'); END;
CREATE TRIGGER freeze_item BEFORE UPDATE ON display_items
BEGIN SELECT RAISE(ABORT,'immutable_item'); END;
CREATE TRIGGER remove_whole_batch BEFORE DELETE ON display_items
WHEN EXISTS(SELECT 1 FROM display_batches WHERE batch=OLD.batch)
BEGIN SELECT RAISE(ABORT,'remove_whole_batch'); END;
CREATE TRIGGER verify_item BEFORE INSERT ON display_items
WHEN NEW.position > (SELECT item_count FROM display_batches WHERE batch=NEW.batch)
  OR NOT EXISTS(SELECT 1 FROM recipe_versions WHERE recipe_id=NEW.recipe_id
                AND version=NEW.version AND doc=NEW.doc)
BEGIN SELECT RAISE(ABORT,'invalid_snapshot'); END;

CREATE TABLE display_state (
    target_id TEXT PRIMARY KEY,
    batch TEXT NOT NULL,
    FOREIGN KEY(target_id,batch) REFERENCES display_batches(target_id,batch) ON DELETE RESTRICT
) STRICT;
CREATE VIEW publishable AS
SELECT b.target_id,b.batch FROM display_batches b
JOIN devices d ON b.target_id=d.id AND b.target_revision=d.revision
WHERE b.item_count=(SELECT count(*) FROM display_items i
                    JOIN recipe_versions v USING(recipe_id,version)
                    WHERE i.batch=b.batch AND i.doc=v.doc);
CREATE TRIGGER validate_new_state BEFORE INSERT ON display_state
WHEN NOT EXISTS(SELECT 1 FROM publishable WHERE target_id=NEW.target_id AND batch=NEW.batch)
BEGIN SELECT RAISE(ABORT,'stale_or_incomplete_batch'); END;
CREATE TRIGGER validate_changed_state BEFORE UPDATE ON display_state
WHEN NOT EXISTS(SELECT 1 FROM publishable WHERE target_id=NEW.target_id AND batch=NEW.batch)
BEGIN SELECT RAISE(ABORT,'stale_or_incomplete_batch'); END;
CREATE TRIGGER guard_displayed_recipe BEFORE DELETE ON recipes
WHEN EXISTS(SELECT 1 FROM display_items JOIN display_state USING(batch) WHERE recipe_id=OLD.id)
BEGIN SELECT RAISE(ABORT,'currently_displayed'); END;

INSERT INTO schema_migrations(revision) VALUES(1);
PRAGMA user_version=1;
