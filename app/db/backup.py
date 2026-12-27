"""Versioned, private backups. Only known tables and columns enter the live database."""

import hashlib
import io
import json
import os
import sqlite3
import struct
import tempfile
import zipfile
from contextlib import closing
from pathlib import Path

from PIL import Image

from app import offline
from app.api import models as m
from app.db.library import Library
from app.db.schema import connect
from app.display.http import collection, supported
from app.display.service import target
from app.display.snapshot import Snapshot, SnapshotPlan
from app.domain.catalog import Slot, builtin_catalog
from app.domain.offline import Glossary
from app.domain.recipe import Recipe
from app.errors import Problem
from app.search.settings import endpoint, stored

REVISION = 6
NEW_TABLES = ("custom_dictionary", "offline_packs")
MAX_DB = 256 * 1024**2
MAX_UPLOAD = MAX_DB + 65536
DATABASE = "recipeink.db"
INDEX = "manifest.json"
EPHEMERAL = ("sessions", "capture_requests", "capture_receipts", "confirmations")
TABLES = (
    "slot_defs",
    "tags",
    "tag_slots",
    "ingredient_aliases",
    "recipes",
    "recipe_versions",
    "recipe_preferences",
    "collections",
    "collection_items",
    "devices",
    "display_batches",
    "display_items",
    "display_pages",
    "screen_mode",
    "display_state",
    "pull_sets",
    "pull_frames",
)
COUNTS = dict(
    recipes="recipes",
    collections="collections",
    targets="devices",
    versions="recipe_versions",
    displays="display_state",
)


def counts(db):
    result = {k: db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for k, table in COUNTS.items()}
    result.update(terms=0, packs=0)
    if db.execute("PRAGMA user_version").fetchone()[0] == REVISION:
        result.update(terms=len(offline.dictionary(db).glossary.terms),
                      packs=db.execute("SELECT count(*) FROM offline_packs").fetchone()[0])
    return result


def require(ok):
    if not ok:
        raise ValueError("inconsistent backup")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def size(db):
    return db.execute("PRAGMA page_count").fetchone()[0] * db.execute("PRAGMA page_size").fetchone()[0]


def make_archive(path: Path, output: Path):
    # Never copy a live WAL file. Redact on the snapshot, then compact it to remove stale pages.
    with tempfile.TemporaryDirectory(dir=path.parent, prefix=".snapshot-") as tmp:
        copy = Path(tmp) / DATABASE
        with closing(connect(path)) as source, closing(connect(copy)) as db:
            if size(source) > MAX_DB:
                raise Problem(422, "backup_size")
            source.backup(db)
            db.execute("PRAGMA journal_mode=DELETE")
            db.execute("PRAGMA secure_delete=ON")
            with db:
                db.execute("BEGIN")
                for table in EPHEMERAL:
                    db.execute(f"DELETE FROM {table}")
                db.execute("UPDATE settings SET credential_hash=NULL")
                db.execute("""UPDATE devices SET pair_digest=NULL,pair_expires_at=NULL,pair_attempts=0,
                           screen_digest=NULL,device_digest=NULL""")
                db.execute("DELETE FROM pull_sets WHERE expires_at IS NOT NULL")
            db.execute("VACUUM")
            require(db.execute("PRAGMA integrity_check(1)").fetchone()[0] == "ok")
            require(not db.execute("PRAGMA foreign_key_check").fetchone())
        length = copy.stat().st_size
        if length > MAX_DB:
            raise Problem(422, "backup_size")
        index = dict(
            format="RecipeInk",
            version=1,
            revision=REVISION,
            files=[dict(name=DATABASE, size=length, sha256=digest(copy))],
        )
        with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_STORED) as z:
            os.chmod(output, 0o600)
            z.writestr(INDEX, json.dumps(index))
            z.write(copy, DATABASE)


def unpack(archive, dest, *, task=None):
    # Exactly two regular entries. Bound the central directory before ZipFile parses it.
    length = archive.stat().st_size
    require(22 <= length <= MAX_UPLOAD)
    with archive.open("rb") as raw:
        raw.seek(-22, 2)
        signature, disk, start, here, total, size_cd, offset, comment = struct.unpack(
            "<4s4H2IH", raw.read(22)
        )
        require(
            signature == b"PK\x05\x06"
            and disk == start == comment == 0
            and here == total == 2
            and size_cd <= 4096
            and offset + size_cd == length - 22
        )
    with zipfile.ZipFile(archive) as z:
        require(sorted(z.namelist()) == [INDEX, DATABASE])
        for entry in z.infolist():
            require(
                entry.filename == entry.orig_filename
                and entry.flag_bits == 0
                and entry.compress_type in (zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED)
                and (entry.external_attr >> 16) & 0o170000 in (0, 0o100000)
            )
        require(z.getinfo(INDEX).file_size <= 4096)
        index = json.loads(z.read(INDEX))
        dbsize = z.getinfo(DATABASE).file_size
        require(
            0 < dbsize <= MAX_DB
            and index["format"] == "RecipeInk"
            and type(index["version"]) is int
            and index["version"] == 1
            and type(index["revision"]) is int and index["revision"] in (5, REVISION)
            and len(index["files"]) == 1
        )
        record = index["files"][0]
        require(record["name"] == DATABASE and record["size"] == dbsize)
        with z.open(DATABASE) as src, (task.new(DATABASE) if task else dest.open("xb")) as out:
            while buf := src.read(128 * 1024):
                require(out.tell() + len(buf) <= dbsize)
                out.write(buf)
        with dest.open("rb") as file:
            file.seek(60)
            require(int.from_bytes(file.read(4), "big") == index["revision"])
        checksum = digest(dest)
        require(dest.stat().st_size == dbsize and record["sha256"] == checksum)
        return checksum


def check_png(data, dimensions):
    require(len(data) <= 2_000_000 and dimensions[0] * dimensions[1] <= 8_000_000)
    with Image.open(io.BytesIO(data), formats=["PNG"]) as img:
        require(img.size == dimensions and img.mode == "1" and img.n_frames == 1)
        img.verify()
    with Image.open(io.BytesIO(data), formats=["PNG"]) as img:
        img.load()


def check_displays(db, lib):
    expected = 0
    require(counts(db)["displays"] == db.execute("SELECT count(*) FROM display_batches").fetchone()[0])
    for row in db.execute("SELECT * FROM display_batches"):
        batch, tid = row["batch"], row["target_id"]
        profile = target(lib, tid)
        plan = SnapshotPlan.model_validate_json(row["plan"])
        require(
            row["start_page"] == plan.options.start_page
            and row["target_revision"] <= profile.revision
            and plan.profile.transport == profile.profile.transport
            and len(plan.pages) <= 100
        )
        items = []
        for item in db.execute("SELECT * FROM display_items WHERE batch=? ORDER BY position", (batch,)):
            require(item["position"] == len(items) + 1 and len(items) < 100)
            require(db.execute("SELECT 1 FROM recipes WHERE id=?", (item["recipe_id"],)).fetchone())
            items.append(
                dict(
                    recipe_id=item["recipe_id"],
                    version=item["version"],
                    servings=item["servings"],
                    doc=json.loads(item["doc"]),
                    resolved_components=json.loads(item["resolved_components"]),
                )
            )
        require(len(items) == row["item_count"])
        Snapshot(batch=batch, target_id=tid, target_revision=row["target_revision"], plan=plan, items=items)
        n = 0
        for n, page in enumerate(
            db.execute("SELECT * FROM display_pages WHERE batch=? ORDER BY page", (batch,)), 1
        ):
            meta = m.BrowserPage.model_validate_json(page["content"])
            require(n == page["page"] == meta.page and meta.kind == plan.pages[n - 1].kind)
            check_png(page["png"], plan.profile.reading_size)
        require(n == len(plan.pages))
        if plan.profile.transport != "pull":
            require(plan.manifest is None)
            continue
        expected += 1
        stored_set = db.execute(
            "SELECT * FROM pull_sets WHERE batch=? AND target_id=?", (batch, tid)
        ).fetchone()
        require(
            stored_set
            and stored_set["expires_at"] is None
            and json.loads(stored_set["manifest"]) == plan.manifest.model_dump(mode="json")
        )
        n = 0
        for n, (page, data) in enumerate(
            db.execute("SELECT page,png FROM pull_frames WHERE batch=? ORDER BY page", (batch,)), 1
        ):
            frame = plan.manifest.frames[n - 1]
            require(
                page == n
                and len(data) == frame.size_bytes
                and hashlib.sha256(data).hexdigest() == frame.sha256
            )
            check_png(data, (frame.width, frame.height))
        require(n == len(plan.pages))
    require(db.execute("SELECT count(*) FROM pull_sets").fetchone()[0] == expected)


def schema(db):
    return tuple(
        map(tuple, db.execute("SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY name,type"))
    )


def inspect_copy(path, current, keys):
    uri = path.resolve().as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 16 * 1024**2)
        rev = db.execute("PRAGMA user_version").fetchone()[0]
        require(rev in (5, REVISION))
        expected = tuple(row for row in schema(current) if rev == REVISION or row[2] not in NEW_TABLES)
        require(schema(db) == expected and size(db) == path.stat().st_size)
        require(db.execute("PRAGMA integrity_check(1)").fetchone()[0] == "ok")
        require(not db.execute("PRAGMA foreign_key_check").fetchone())
        require(
            [r[0] for r in db.execute("SELECT revision FROM schema_migrations ORDER BY revision")]
            == list(range(1, rev + 1))
        )
        for table in EPHEMERAL:
            require(not db.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone())
        require(
            not db.execute("""SELECT 1 FROM devices WHERE device_digest IS NOT NULL OR
                screen_digest IS NOT NULL OR pair_digest IS NOT NULL OR pair_expires_at IS NOT NULL""").fetchone()
        )
        require(db.execute("SELECT credential_hash FROM settings").fetchone()[0] is None)
        config, encrypted = stored(db)
        require(config or not encrypted)
        if config:
            require(endpoint(config.base_url) == config.base_url)
        slots = {s.key: s for s in builtin_catalog().slots}
        for key, raw, builtin in db.execute("SELECT * FROM slot_defs"):
            definition = Slot.model_validate_json(raw)
            require(definition.key == key)
            if builtin:
                require(slots.pop(key) == definition)
        require(not slots)
        for table in ("tags", "tag_slots"):
            query = f"SELECT * FROM {table} ORDER BY 1,2"
            require(list(map(tuple, db.execute(query))) == list(map(tuple, current.execute(query))))
        if rev == REVISION:
            offline.check_backup(db)
        for row in db.execute("SELECT * FROM ingredient_aliases"):
            m.Alias(**dict(row))
        lib = Library(db, None)
        for (raw,) in db.execute("SELECT doc FROM recipe_versions"):
            lib.validate_doc(Recipe.model_validate_json(raw))
        require(
            not db.execute("""SELECT 1 FROM recipes r JOIN recipe_versions v
             ON r.id=v.recipe_id AND r.current_version=v.version
             WHERE r.name<>json_extract(v.doc,'$.name') OR r.category IS NOT json_extract(v.doc,'$.category')
             OR EXISTS(SELECT 1 FROM recipe_versions newer
                       WHERE newer.recipe_id=r.id AND newer.version>r.current_version)""").fetchone()
        )
        for (rid,) in db.execute("SELECT recipe_id FROM recipe_preferences"):
            lib.preferences(rid)
        for (cid,) in db.execute("SELECT id FROM collections"):
            group = collection(lib, cid)
            require(
                db.execute(
                    "SELECT max(position) FROM collection_items WHERE collection_id=?", (cid,)
                ).fetchone()[0]
                == len(group.items)
            )
        for (tid,) in db.execute("SELECT id FROM devices"):
            supported(target(lib, tid).profile)
        check_displays(db, lib)
        return counts(db), keys.public(db).key_unavailable


def replace_rows(db):
    """One main-db transaction. Import data only, never schema, credentials or sessions."""
    # Old published versions and target revisions may legitimately have been pruned.
    # Preserve these snapshots after validating them independently of current heads.
    triggers = ("verify_item", "validate_new_state")
    definitions = [
        db.execute("SELECT sql FROM main.sqlite_schema WHERE type='trigger' AND name=?", (name,)).fetchone()[
            0
        ]
        for name in triggers
    ]
    for name in triggers:
        db.execute(f"DROP TRIGGER main.{name}")
    for name in (
        "sessions",
        "capture_requests",
        "display_state",
        "display_batches",
        "devices",
        "collections",
        "recipes",
        "tag_slots",
        "slot_defs",
        "tags",
        "ingredient_aliases",
    ):
        db.execute(f"DELETE FROM main.{name}")
    db.execute("""UPDATE main.settings SET (history_limit,cache_limit_bytes,llm_config,llm_secret_ciphertext)=
               (SELECT history_limit,cache_limit_bytes,llm_config,llm_secret_ciphertext FROM incoming.settings)""")
    db.execute("DELETE FROM main.offline_packs")
    db.execute("DELETE FROM main.custom_dictionary")
    if db.execute("PRAGMA incoming.user_version").fetchone()[0] == REVISION:
        for name in NEW_TABLES:
            db.execute(f"INSERT INTO main.{name} SELECT * FROM incoming.{name} ORDER BY rowid")
    else:
        db.execute("INSERT INTO main.custom_dictionary VALUES(1,0,?)",
                   (Glossary(schema_version=1, terms=()).model_dump_json(),))
    for name in TABLES:
        db.execute(f"INSERT INTO main.{name} SELECT * FROM incoming.{name} ORDER BY rowid")
    for name in ("recipes", "collections"):
        db.execute("DELETE FROM main.sqlite_sequence WHERE name=?", (name,))
        db.execute(
            "INSERT INTO main.sqlite_sequence SELECT * FROM incoming.sqlite_sequence WHERE name=?", (name,)
        )
    for sql in definitions:
        db.execute(sql)
    require(not db.execute("PRAGMA main.foreign_key_check").fetchone())
    require(db.execute("PRAGMA main.integrity_check(1)").fetchone()[0] == "ok")
