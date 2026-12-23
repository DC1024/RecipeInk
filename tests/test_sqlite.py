"""Exercise the DDL with real commits, transaction failures and reopen."""
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app.db.schema import initialize_empty
from app.domain.catalog import builtin_catalog
from app.domain.recipe import Recipe
from tests.test_examples import fixture


class DataModel(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "test.db"
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        initialize_empty(self.db)

    def scalar(self, command, *args):
        return self.db.execute(command, args).fetchone()[0]

    def test_fresh_database_and_reinitialization(self):
        self.assertEqual(self.scalar("PRAGMA user_version"), 1)
        self.assertEqual(self.scalar("PRAGMA foreign_keys"), 1)
        self.assertEqual(self.scalar("PRAGMA integrity_check"), "ok")
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual(self.scalar("SELECT history_limit FROM settings"), 3)
        self.assertEqual(self.scalar("SELECT cache_limit_bytes FROM settings"), 20_000_000)
        for table in ["recipes", "recipe_versions", "collections", "devices", "display_state",
                      "recipe_preferences", "sessions"]:
            self.assertEqual(self.scalar(f"SELECT count(*) FROM {table}"), 0)
        self.assertEqual(self.scalar("SELECT count(*) FROM slot_defs"), len(builtin_catalog().slots))
        with self.assertRaises(ValueError):
            initialize_empty(self.db)

    def test_deferred_current_version(self):
        with self.assertRaises(sqlite3.IntegrityError), self.db:
            self.db.execute("INSERT INTO recipes(name,current_version) VALUES('x',1)")
        self.assertEqual(self.scalar("SELECT count(*) FROM recipes"), 0)

    def create(self):
        doc = Recipe.model_validate(fixture("godfather")["doc"])
        with self.db:
            self.db.execute("INSERT INTO recipes(id,name,category,current_version) VALUES(1,?,?,1)",
                            (doc.name, doc.category))
            self.db.execute("INSERT INTO recipe_versions(recipe_id,version,doc) VALUES(1,1,?)",
                            (doc.model_dump_json(),))

    def append(self, expected, restore=None):
        with self.db:
            changed = self.db.execute("""UPDATE recipes SET current_version=current_version+1
                                         WHERE id=1 AND current_version=?""", (expected,))
            if changed.rowcount != 1:
                raise ValueError("conflict")
            doc = self.scalar("SELECT doc FROM recipe_versions WHERE recipe_id=1 AND version=?",
                              restore or expected)
            if not restore:
                doc = Recipe.model_validate({**json.loads(doc), "description": str(expected + 1)}).model_dump_json()
            self.db.execute("""INSERT INTO recipe_versions(recipe_id,version,doc,restored_from)
                               VALUES(1,?,?,?)""", (expected + 1, doc, restore))
            self.db.execute("""DELETE FROM recipe_versions WHERE recipe_id=1
                                AND version<=?-(SELECT history_limit FROM settings)""", (expected + 1,))

    def test_version_and_restore(self):
        self.create()
        self.append(1)
        self.append(2)
        self.append(3, restore=1)
        self.assertEqual(self.db.execute("SELECT version FROM recipe_versions ORDER BY version").fetchall(),
                         [(2,), (3,), (4,)])
        self.assertEqual(self.scalar("SELECT restored_from FROM recipe_versions WHERE version=4"), 1)
        with self.db:
            self.db.execute("DELETE FROM recipe_versions WHERE version<4")
            self.db.execute("INSERT INTO recipe_preferences(recipe_id,stars) VALUES(1,5)")
        self.assertEqual(self.scalar("SELECT current_version FROM recipes"), 4)
        self.assertEqual(self.scalar("SELECT history_limit FROM settings"), 3)
        with self.assertRaisesRegex(ValueError, "conflict"):
            self.append(3)
        self.append(4)
        self.assertEqual(self.scalar("SELECT current_version FROM recipes"), 5)

    def test_invalid_history_changes(self):
        self.create()
        for sql in ["DELETE FROM recipe_versions", "UPDATE recipe_versions SET doc='{}'",
                    "INSERT INTO recipe_preferences(recipe_id,stars) VALUES(1,0)",
                    "UPDATE recipes SET current_version=7"]:
            with self.assertRaises(sqlite3.IntegrityError), self.db:
                self.db.execute(sql)
        self.assertEqual(self.scalar("SELECT count(*) FROM recipe_versions"), 1)

    def test_ordered_collection_protects_reference(self):
        self.create()
        with self.db:
            self.db.execute("INSERT INTO collections(id,name,options) VALUES(1,'x','{}')")
            self.db.execute("INSERT INTO collection_items VALUES(1,1,1,1,2)")
        with self.assertRaises(sqlite3.IntegrityError), self.db:
            self.db.execute("DELETE FROM recipes")
        with self.db:
            self.db.execute("DELETE FROM collections")
            self.db.execute("DELETE FROM recipes")
        self.assertEqual(self.scalar("SELECT count(*) FROM recipe_versions"), 0)

    def stage_target(self):
        self.create()
        profile = json.dumps(fixture("device")["profile"])
        with self.db:
            self.db.executemany("INSERT INTO devices(id,name,profile) VALUES(?,?,?)",
                                [(t, t, profile) for t in ("counter", "second")])
        self.doc = self.scalar("SELECT doc FROM recipe_versions")
        self.publish("a")

    def publish(self, batch, count=1, doc=None, revision=1):
        # Only the DDL subset of plan is required in this test. Full plan tested separately.
        with self.db:
            self.db.execute("""INSERT INTO display_batches(batch,target_id,target_revision,item_count,
                            start_page,plan) VALUES(?,'counter',?,?,1,'{"pages":[{}]}')""",
                            (batch, revision, count))
            self.db.execute("""INSERT INTO display_items(batch,position,recipe_id,version,servings,doc)
                               VALUES(?,1,1,1,2,?)""", (batch, doc or self.doc))
            self.db.execute("""INSERT INTO display_state VALUES('counter',?)
                               ON CONFLICT(target_id) DO UPDATE SET batch=excluded.batch""", (batch,))

    def test_immutable_display_and_reopen(self):
        self.stage_target()
        self.append(1)
        with self.db:
            self.db.execute("DELETE FROM recipe_versions WHERE version=1")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "invalid_snapshot"):
            self.publish("b")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "currently_displayed"), self.db:
            self.db.execute("DELETE FROM recipes")
        self.db.close()
        other = sqlite3.connect(self.path)
        self.addCleanup(other.close)
        self.assertEqual(other.execute("""SELECT batch,doc FROM display_state
                                          JOIN display_items USING(batch)""").fetchone(), ("a", self.doc))
        self.assertEqual(other.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_failed_switch_does_not_change_target(self):
        self.stage_target()
        for changes in (dict(count=2), dict(revision=99), dict(doc='{"schema_version":1}')):
            with self.assertRaises(sqlite3.IntegrityError):
                self.publish("b", **changes)
        for cmd in ["UPDATE display_items SET servings=3", "DELETE FROM display_items",
                    "UPDATE display_batches SET start_page=1", "DELETE FROM display_batches",
                    "INSERT INTO display_state VALUES('second','a')"]:
            with self.assertRaises(sqlite3.IntegrityError), self.db:
                self.db.execute(cmd)
        self.assertEqual(self.scalar("SELECT batch FROM display_state"), "a")
        self.assertEqual(self.scalar("SELECT count(*) FROM display_batches"), 1)
        self.publish("b")
        self.assertEqual(self.scalar("SELECT batch FROM display_state"), "b")
        with self.db:
            self.db.execute("DELETE FROM display_batches WHERE batch='a'")
        self.assertEqual(self.scalar("SELECT count(*) FROM display_items"), 1)
