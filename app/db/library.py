"""Operations on one request's SQLite transaction."""
import hashlib
import json
import secrets
import sqlite3
import time
from datetime import UTC, datetime

from app.api import models as m
from app.domain.catalog import Slot
from app.domain.recipe import Recipe, RecipeRef, RecipeVersion, Source
from app.errors import Problem


def timestamp():
    return datetime.now(UTC).isoformat(timespec="microseconds")


def aware(value):
    dt = datetime.fromisoformat(value)
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def encode(doc):
    return doc.model_dump_json(exclude_defaults=True)


class Library:
    def __init__(self, db: sqlite3.Connection, actor: bytes | None):
        self.db = db
        self.actor = actor

    def scalar(self, sql, *args):
        row = self.db.execute(sql, args).fetchone()
        if row is None:
            raise Problem(404, "not_found")
        return row[0]

    def retention(self):
        return self.scalar("SELECT history_limit FROM settings")

    def current_version(self, rid):
        return self.scalar("SELECT current_version FROM recipes WHERE id=?", rid)

    def current(self, rid):
        return self.version(RecipeRef(recipe_id=rid, version=self.current_version(rid)))

    def version(self, ref):
        data = self.scalar("SELECT doc FROM recipe_versions WHERE recipe_id=? AND version=?",
                           ref.recipe_id, ref.version)
        return RecipeVersion(**ref.model_dump(), doc=Recipe.model_validate_json(data))

    def find(self, offset, limit, q, category, tag, origin, favorite, *, keywords=None):
        # Keep current heads on the outer side so old versions never enter the search cache.
        base = """FROM recipes r CROSS JOIN recipe_versions v
                  ON r.id=v.recipe_id AND v.version=r.current_version"""
        conditions, args = [], []
        if q.strip():
            # Above 10,000 rows avoid thrashing either bounded in-memory cache.
            count = self.scalar("SELECT count(*) FROM recipes") if keywords else None
            if keywords and count <= 10000:
                keywords.register(self.db, q, large=count > keywords.capacity)
                conditions.append("keyword_match(CAST(v.doc AS BLOB))")
            else:
                conditions.append("""(instr(lower(r.name),lower(?))>0 OR EXISTS
                    (SELECT 1 FROM json_tree(v.doc) j WHERE j.type='text'
                     AND j.key IN ('name','name_en','description','notes','text','title','spec','prep')
                     AND instr(lower(j.value),lower(?))>0))""")
                args.extend([q.strip()] * 2)
        if category:
            conditions.append("r.category=?")
            args.append(category)
        if tag:
            conditions.append("EXISTS(SELECT 1 FROM json_each(v.doc,'$.tags') WHERE value=?)")
            args.append(tag)
        if origin:
            conditions.append("coalesce(json_extract(v.doc,'$.source.origin'),'manual')=?")
            args.append(origin)
        if favorite is not None:
            if not self.actor:
                raise Problem(403, "private")
            conditions.append("EXISTS(SELECT 1 FROM recipe_preferences p WHERE p.recipe_id=r.id AND p.favorite=1)=?")
            args.append(favorite)
        if conditions:
            base += " WHERE " + " AND ".join(conditions)
        columns = """r.id,r.name,r.category,r.updated_at,r.current_version,
            json_extract(v.doc,'$.name_en'),json_extract(v.doc,'$.tags'),
            json_array_length(v.doc,'$.ingredients'),json_array_length(v.doc,'$.steps')"""
        if conditions:
            # Filter once for both the hit count and the requested page. Materialize only
            # ids and timestamps. The left join keeps the count even beyond the last page.
            rows = self.db.execute(
                "WITH hits AS MATERIALIZED (SELECT r.id,r.updated_at " + base + """),
                 page AS (SELECT id FROM hits ORDER BY updated_at DESC,id DESC LIMIT ? OFFSET ?)
                 SELECT """ + columns + """, totals.n
                 FROM (SELECT count(*) AS n FROM hits) AS totals
                 LEFT JOIN page ON 1 LEFT JOIN recipes r ON r.id=page.id
                 LEFT JOIN recipe_versions v ON v.recipe_id=r.id AND v.version=r.current_version
                 ORDER BY r.updated_at DESC,r.id DESC""", (*args, limit, offset)).fetchall()
            total = rows[0][-1]
            if rows[0][0] is None:
                rows = []
        else:
            total = self.scalar("SELECT count(*) FROM recipes")
            rows = self.db.execute("SELECT " + columns + " " + base +
                                   " ORDER BY r.updated_at DESC,r.id DESC LIMIT ? OFFSET ?", (limit, offset))
        items = [m.RecipeSummary(recipe_id=r[0], name=r[1], category=r[2], updated_at=aware(r[3]),
                                 version=r[4], name_en=r[5], tags=json.loads(r[6] or "[]"),
                                 ingredient_count=r[7] or 0, step_count=r[8] or 0) for r in rows]
        return dict(items=items, total=total, offset=offset)

    def history(self, rid, offset, limit):
        self.current_version(rid)
        total = self.scalar("SELECT count(*) FROM recipe_versions WHERE recipe_id=?", rid)
        rows = self.db.execute("""SELECT version,created_at,restored_from FROM recipe_versions
            WHERE recipe_id=? ORDER BY version DESC LIMIT ? OFFSET ?""", (rid, limit, offset))
        return dict(items=[m.HistoryEntry(recipe_id=rid, version=r[0], created_at=aware(r[1]),
                                          restored_from=r[2]) for r in rows], total=total, offset=offset)

    def validate_doc(self, doc):
        if len(encode(doc).encode()) > 512_000:
            raise Problem(422, "too_large")
        keys = {p.key for group in (doc.params, *(s.params for s in doc.steps)) for p in group}
        if keys:
            known = {row[0] for row in self.db.execute("SELECT key FROM slot_defs")}
            missing = keys - known
            if missing:
                raise Problem(422, "unknown_slot", sorted(missing)[0])

    def create(self, doc: Recipe):
        self.validate_doc(doc)
        now = timestamp()
        rid = self.db.execute("""INSERT INTO recipes(name,category,current_version,created_at,updated_at)
            VALUES(?,?,1,?,?)""", (doc.name, doc.category, now, now)).lastrowid
        self.db.execute("INSERT INTO recipe_versions(recipe_id,version,doc,created_at) VALUES(?,1,?,?)",
                        (rid, encode(doc), now))
        return RecipeRef(recipe_id=rid, version=1)

    def append(self, rid, expected, doc=None, restore=None):
        current = self.current(rid)
        if current.version != expected:
            raise Problem(409, "version_conflict")
        if restore is not None:
            doc = self.version(RecipeRef(recipe_id=rid, version=restore)).doc
        else:
            doc = doc.model_copy(update={"source": current.doc.source})
        self.validate_doc(doc)
        if encode(doc) == encode(current.doc):
            return RecipeRef(recipe_id=rid, version=current.version)
        now = timestamp()
        changed = self.db.execute("""UPDATE recipes SET current_version=current_version+1,
            name=?,category=?,updated_at=? WHERE id=? AND current_version=?""",
            (doc.name, doc.category, now, rid, expected))
        if changed.rowcount != 1:
            raise Problem(409, "version_conflict")
        version = expected + 1
        self.db.execute("""INSERT INTO recipe_versions(recipe_id,version,doc,created_at,restored_from)
            VALUES(?,?,?,?,?)""", (rid, version, encode(doc), now, restore))
        self.db.execute("DELETE FROM recipe_versions WHERE recipe_id=? AND version<=?",
                        (rid, version - self.retention()))
        return RecipeRef(recipe_id=rid, version=version)

    def preferences(self, rid):
        self.current_version(rid)
        row = self.db.execute("SELECT favorite,stars,private_notes FROM recipe_preferences WHERE recipe_id=?",
                              (rid,)).fetchone()
        return m.Preferences(favorite=bool(row[0]), stars=row[1], private_notes=row[2]) if row else m.Preferences()

    def put_preferences(self, rid, body):
        self.current_version(rid)
        self.db.execute("""INSERT INTO recipe_preferences(recipe_id,favorite,stars,private_notes)
            VALUES(?,?,?,?) ON CONFLICT(recipe_id) DO UPDATE SET favorite=excluded.favorite,
            stars=excluded.stars,private_notes=excluded.private_notes""",
            (rid, body.favorite, body.stars, body.private_notes))

    def _ticket(self, fingerprint, preview_id=None):
        now = int(time.time())
        if preview_id is None:
            ticket = secrets.token_urlsafe(24)
            expires = now + 300
            self.db.execute("DELETE FROM confirmations WHERE expires_at<=?", (now,))
            self.db.execute("INSERT INTO confirmations VALUES(?,?,?,?)",
                            (ticket, self.actor, fingerprint, expires))
            return ticket, datetime.fromtimestamp(expires, UTC)
        valid = self.db.execute("""DELETE FROM confirmations
            WHERE preview_id=? AND actor=? AND fingerprint=? AND expires_at>?""",
            (preview_id, self.actor, fingerprint, now))
        if valid.rowcount != 1:
            raise Problem(409, "stale_preview")

    def cleanup(self, scope: m.Cleanup, preview_id=None):
        where, args = "", ()
        if scope.recipe_id:
            self.current_version(scope.recipe_id)
            where, args = " WHERE recipe_id=?", (scope.recipe_id,)
        fingerprint = hashlib.sha256(json.dumps(
            ["cleanup", scope.scope, scope.recipe_id, scope.keep, scope.purpose, self.retention()]
        ).encode())
        affected, removed, index, last = 0, 0, 0, None
        sql = "SELECT recipe_id,version FROM recipe_versions" + where
        rows = self.db.execute(sql + " ORDER BY recipe_id,version DESC", args)
        for rid, version in rows:
            fingerprint.update(f"{rid}/{version},".encode())
            index = index + 1 if rid == last else 1
            last = rid
            if index > scope.keep:
                removed += 1
                affected += int(index == scope.keep + 1)
        ticket = self._ticket(fingerprint.digest(), preview_id)
        if ticket:
            return m.CleanupImpact(preview_id=ticket[0], expires_at=ticket[1],
                                   recipes_affected=affected, versions_removed=removed)
        self.db.execute("""DELETE FROM recipe_versions WHERE (recipe_id,version) IN (
            SELECT recipe_id,version FROM (SELECT recipe_id,version,
            row_number() OVER (PARTITION BY recipe_id ORDER BY version DESC) AS pos
            FROM recipe_versions""" + where + ") WHERE pos>?)", (*args, scope.keep))

    def change_limit(self, body):
        if body.keep < self.retention() or body.preview_id:
            if not body.preview_id:
                raise Problem(409, "preview_required")
            self.cleanup(m.Cleanup(scope="all", purpose="change_limit", keep=body.keep), body.preview_id)
        self.db.execute("UPDATE settings SET history_limit=?", (body.keep,))

    def deletion(self, rid, expected=None, preview_id=None):
        current = self.current_version(rid)
        if expected is not None and expected != current:
            raise Problem(409, "version_conflict")
        versions = [r[0] for r in self.db.execute(
            "SELECT version FROM recipe_versions WHERE recipe_id=? ORDER BY version", (rid,))]
        collections = [r[0] for r in self.db.execute(
            "SELECT DISTINCT collection_id FROM collection_items WHERE recipe_id=? ORDER BY 1", (rid,))]
        active = [r[0] for r in self.db.execute("""SELECT DISTINCT target_id FROM display_items
            JOIN display_state USING(batch) WHERE recipe_id=? ORDER BY 1""", (rid,))]
        data = ["delete", rid, versions, collections, active, self.preferences(rid).model_dump()]
        ticket = self._ticket(hashlib.sha256(json.dumps(data).encode()).digest(), preview_id)
        if ticket:
            return m.DeleteImpact(preview_id=ticket[0], version_count=len(versions),
                                  collection_ids=collections, active_targets=active)
        if collections or active:
            raise Problem(409, "referenced")
        self.db.execute("DELETE FROM recipes WHERE id=?", (rid,))

    def add_slot(self, slot: Slot, importing=False):
        row = self.db.execute("SELECT definition FROM slot_defs WHERE key=?", (slot.key,)).fetchone()
        if row:
            if importing and Slot.model_validate_json(row[0]) == slot:
                return
            raise Problem(409, "slot_conflict", slot.key)
        self.db.execute("INSERT INTO slot_defs VALUES(?,?,0)", (slot.key, slot.model_dump_json()))

    def export(self, recipe: RecipeVersion):
        doc = recipe.doc
        keys = {p.key for group in (doc.params, *(s.params for s in doc.steps)) for p in group}
        definitions = [Slot.model_validate_json(row[1]) for row in
                       self.db.execute("SELECT key,definition FROM slot_defs WHERE builtin=0 ORDER BY key")
                       if row[0] in keys]
        return m.Share(schema_version=1, doc=doc, definitions=definitions)

    def import_share(self, package: m.Share):
        keys = {p.key for group in (package.doc.params, *(s.params for s in package.doc.steps)) for p in group}
        for slot in package.definitions:
            if slot.key not in keys:
                raise Problem(422, "unused_slot", slot.key)
            self.add_slot(slot, importing=True)
        return self.create(package.doc.model_copy(update={"source": Source(origin="import")}))
