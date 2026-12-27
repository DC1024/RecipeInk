"""Simulated interruptions operate only on disposable directories and child processes."""
import errno
import hashlib
import time
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from app import auth, maintenance, restore_cleanup
from app.db import backup, schema
from tests import test_m8 as m8


def rows(path):
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        return list(db.iterdump())


def interrupt(script, *paths):
    run = subprocess.run([sys.executable, "-c", script, *paths], timeout=30)
    if run.returncode != 71:
        raise AssertionError(f"Did not reach the interruption point ({run.returncode})")


class Migration(unittest.TestCase):
    def test_old_ddl_copies_and_interrupted_commit(self):
        scripts = sorted(Path(schema.__file__).with_name("migrations").glob("*.sql"))
        for revision in range(1, 6):
            with self.subTest(revision=revision), tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / backup.DATABASE
                with closing(schema.connect(path)) as db:
                    schema.initialize_empty(db)
                    for file in scripts[1:revision]:
                        db.executescript(file.read_text())
                    db.execute("UPDATE settings SET history_limit=7")
                before = rows(path)
                if revision == 5:
                    interrupt("""
import os, sys
from pathlib import Path
from app.db import schema

connect = schema.connect
def traced(path):
    db = connect(path)
    def before_commit(statement):
        if statement.strip().upper().startswith('COMMIT'):
            os._exit(71)
    db.set_trace_callback(before_commit)
    return db

schema.connect = traced
schema.migrate(Path(sys.argv[1]))
""", path)
                    self.assertEqual(rows(path), before)
                schema.migrate(path)
                migrated = rows(path)
                schema.migrate(path)
                self.assertEqual(rows(path), migrated)
                copies = list(path.parent.glob(f"recipeink.v{revision}-*.db"))
                self.assertEqual(len(copies), 1 + (revision == 5))
                for file in copies:
                    self.assertEqual(rows(file), before)
                with closing(schema.connect(path)) as db:
                    self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 6)
                    self.assertEqual(db.execute("SELECT history_limit FROM settings").fetchone()[0], 7)


class Recovery(unittest.TestCase):
    setUp = m8.Workflow.setUp
    restart = m8.Workflow.restart
    client = m8.Workflow.client
    verify = m8.Workflow.verify
    archive = m8.Workflow.archive
    apply = m8.Workflow.apply
    install = m8.Workflow.install
    save = m8.Workflow.save

    def test_process_exit_after_replacement_before_commit(self):
        self.save()
        self.c.post("/api/recipes", json=m8.DOC).raise_for_status()
        incoming = self.data / "incoming.zip"
        incoming.write_bytes(self.archive())
        self.install()
        self.c.post("/api/recipes", json=dict(m8.DOC, name="later")).raise_for_status()
        before = rows(self.path)
        # Pass only synthetic, expiring session cookies to a process using this same fixture.
        cookie = self.data / "session"
        cookie.write_text(self.c.cookies[auth.COOKIE])
        interrupt("""
import os, sys
from pathlib import Path
from fastapi.testclient import TestClient
from app import auth
from app.main import create_app
from app.db import backup

data = Path(sys.argv[1])
with TestClient(create_app(data), headers={"X-RecipeInk": "1"}) as c:
    c.cookies.set(auth.COOKIE, (data / "session").read_text())
    preview = c.post("/api/restore/preview", content=(data / "incoming.zip").read_bytes(),
                     headers={"Content-Type": "application/zip"}).json()
    replace = backup.replace_rows
    def stop(db):
        replace(db)
        assert db.in_transaction and db.execute("SELECT count(*) FROM recipes").fetchone()[0] == 1
        os._exit(71)
    backup.replace_rows = stop
    c.post("/api/restore", json=dict(preview_id=preview["preview_id"], confirm_replace=True))
""", self.data)
        self.assertEqual(rows(self.path), before)
        self.restart()
        safety, = self.data.glob("before-restore-*.zip")
        if restore_cleanup.supported():
            archived = hashlib.sha256(safety.read_bytes()).hexdigest()
            self.assertEqual(self.c.post("/api/restore/cleanup/preview").json()["skipped"], 1)
            with patch.object(restore_cleanup, "time") as clock:
                clock.time.return_value = time.time() + 605
                clock.monotonic.side_effect = time.monotonic
                plan = self.c.post("/api/restore/cleanup/preview").json()
                self.assertEqual(plan["tasks"], 1)
                result = self.c.post("/api/restore/cleanup", json=dict(
                    preview_id=plan["preview_id"], confirm_delete=True)).json()
                self.assertEqual(result, dict(removed=1, bytes=plan["bytes"], errors=0, skipped=0))
            self.assertFalse(list(self.data.glob(".restore-*")))
            self.assertEqual(hashlib.sha256(safety.read_bytes()).hexdigest(), archived)
        check = self.verify(safety.read_bytes()).json()
        self.assertEqual((check["recipes"], check["terms"], check["packs"]), (2, 5, 1))
        plan = self.verify(incoming.read_bytes()).json()
        self.assertEqual(self.apply(plan).status_code, 204)
        self.restart()
        self.assertEqual(self.c.get("/api/recipes").json()["total"], 1)
        self.assertEqual(self.c.get(m8.P).json()["items"], [])
        rows(self.path)

    def test_expiry_disk_errors_and_upload_limit(self):
        archive = self.archive()
        self.install()
        self.save()
        before = rows(self.path)
        preview = self.verify(archive).json()
        with patch.object(maintenance, "datetime") as clock:
            clock.now.return_value = datetime.now(UTC) + timedelta(seconds=601)
            self.assertEqual(self.apply(preview).status_code, 410)
        for error in (errno.ENOSPC, errno.EROFS):
            plan = self.verify(archive).json()
            with patch.object(os, "replace", side_effect=OSError(error, os.strerror(error))):
                self.assertEqual(self.apply(plan).status_code, 503)
            self.assertEqual(rows(self.path), before)
        self.assertFalse(list(self.data.glob("before-restore-*.zip")))
        for extra, expected in ((0, "backup_invalid"), (1, "too_large")):
            res = self.c.post("/api/restore/preview", content=b"x",
                              headers={"content-type": "application/zip",
                                       "content-length": str(backup.MAX_UPLOAD + extra)})
            self.assertEqual(res.json()["code"], expected)
        self.assertEqual(rows(self.path), before)
