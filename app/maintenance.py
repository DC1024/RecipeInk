"""Admin-only backup, bounded staging and atomic recovery for a single worker."""

import asyncio
import os
import secrets
import sqlite3
import tempfile
import threading
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi import Request, Response
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from app import auth, restore_cleanup
from app.api import models as m
from app.db import backup
from app.db.backup import MAX_UPLOAD
from app.db.schema import connect
from app.domain.recipe import Issue
from app.errors import Problem
from app.search.settings import ModelSettings

TTL = 600


def administrator(db, request):
    actor = auth.session_actor(db, request)
    if not actor:
        raise Problem(401, "login_required")
    return actor


class Staging:
    """One time-limited preview per installation. A stable connection tracks external commits."""

    def __init__(self, directory):
        self.directory = directory
        self.path = directory / backup.DATABASE
        self.keys = ModelSettings(directory)
        self.lock = threading.Lock()
        self.pending = None

    def discard(self, preview_id):
        with self.lock:
            if self.pending and self.pending[0].preview_id == preview_id:
                self.close()

    def close(self):
        if self.pending:
            _, _, tmp, db, _, _, timer = self.pending
            self.pending = None
            timer.cancel()
            db.close()
            tmp.cleanup()

    def validate(self, tmp, request, actor):
        with self.lock:
            db = connect(self.path)
            staged = Path(tmp.name) / backup.DATABASE
            try:
                checksum = backup.unpack(Path(tmp.name) / "input.zip", staged, task=tmp)
                tmp.remove("input.zip")
                incoming, missing = backup.inspect_copy(staged, db, self.keys)
                db.execute("BEGIN")
                if administrator(db, request) != actor:
                    raise Problem(401, "login_required")
                version = db.execute("PRAGMA data_version").fetchone()[0]
                current = backup.counts(db)
                db.commit()
                preview = m.RestorePlan(
                    preview_id=secrets.token_urlsafe(24),
                    **incoming,
                    **{"current_" + k: v for k, v in current.items()},
                    expires_at=datetime.now(UTC) + timedelta(seconds=TTL),
                    warnings=[Issue(code="key_unavailable", message_key="errors.key_unavailable")]
                    if missing
                    else [],
                )
            except Exception as exc:
                db.close()
                if isinstance(exc, Problem) and exc.status == 401:
                    raise
                raise Problem(422, "backup_invalid") from None
            tmp.seal(checksum, preview.expires_at)
            self.close()
            timer = threading.Timer(TTL, self.discard, (preview.preview_id,))
            timer.daemon = True
            self.pending = preview, actor, tmp, db, checksum, version, timer
            timer.start()
            return preview

    def apply(self, request, preview_id, actor):
        with self.lock:
            if not self.pending:
                raise Problem(410, "restore_expired")
            preview, owner, tmp, db, checksum, version, _ = self.pending
            if preview.preview_id != preview_id or owner != actor:
                raise Problem(410, "restore_expired")
            try:
                staged = Path(tmp.name) / backup.DATABASE
                if preview.expires_at <= datetime.now(UTC) or backup.digest(staged) != checksum:
                    raise Problem(410, "restore_expired")
                db.execute("PRAGMA trusted_schema=OFF")
                db.execute("ATTACH DATABASE ? AS incoming", (str(staged),))
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    if administrator(db, request) != actor:
                        raise Problem(401, "login_required")
                    if db.execute("PRAGMA main.data_version").fetchone()[0] != version:
                        raise Problem(409, "restore_changed")
                    # The reserved writer lock prevents changes between the safety copy and commit.
                    name = (
                        "before-restore-"
                        + datetime.now(UTC).strftime("%Y%m%d-%H%M%S-")
                        + secrets.token_hex(4)
                    )
                    temporary = Path(tmp.name) / "rollback.zip"
                    backup.make_archive(self.path, temporary)
                    os.replace(temporary, self.directory / (name + ".zip"))
                    backup.replace_rows(db)
            except Problem:
                raise
            except (sqlite3.Error, OSError, ValueError, zipfile.BadZipFile):
                raise Problem(503, "restore_failed") from None
            finally:
                self.close()


def install(app, bind, DB, transaction, directory, usage):
    stage = Staging(directory)
    app.state.restores = stage
    maintenance = threading.Lock()
    reviews = restore_cleanup.Reviews(directory)

    def actor(request):
        with transaction(False) as db:
            return administrator(db, request)

    @bind("backup")
    def export(request: Request):
        owner = actor(request)
        tmp = tempfile.TemporaryDirectory(dir=directory, prefix=".export-")
        file = Path(tmp.name) / "recipeink.zip"
        try:
            backup.make_archive(stage.path, file)
            if actor(request) != owner:
                raise Problem(401, "login_required")
            return FileResponse(
                file,
                filename="RecipeInk-" + datetime.now(UTC).strftime("%Y%m%d-%H%M%S.zip"),
                media_type="application/zip",
                background=BackgroundTask(tmp.cleanup),
            )
        except Exception as exc:
            tmp.cleanup()
            if isinstance(exc, Problem):
                raise
            raise Problem(503, "backup_failed") from None

    @bind("verifyBackup")
    async def preview(request: Request):
        owner = await asyncio.to_thread(actor, request)
        if not maintenance.acquire(blocking=False):
            raise Problem(409, "restore_busy")
        tmp = None
        handed_off = False
        try:
            tmp = restore_cleanup.Task(directory)
            with tmp.new("input.zip") as out:
                async for chunk in request.stream():
                    if out.tell() + len(chunk) > MAX_UPLOAD:
                        raise Problem(422, "backup_size")
                    out.write(chunk)
            # A disconnect must not drop the lease while validation is still running.
            def finish():
                try:
                    return stage.validate(tmp, request, owner)
                except BaseException:
                    tmp.cleanup()
                    raise
                finally:
                    maintenance.release()

            future = asyncio.get_running_loop().run_in_executor(None, finish)
            handed_off = True
            return await asyncio.shield(future)
        except OSError:
            raise Problem(503, "restore_failed") from None
        finally:
            if not handed_off:
                if tmp:
                    tmp.cleanup()
                maintenance.release()

    def review(request, token=None):
        owner = actor(request)
        if not restore_cleanup.supported():
            raise Problem(503, "cleanup_unavailable")
        if not maintenance.acquire(blocking=False):
            raise Problem(409, "restore_busy")
        try:
            return reviews.preview(owner) if token is None else reviews.apply(owner, token)
        except (ValueError, OSError):
            raise Problem(503, "cleanup_unavailable") from None
        finally:
            maintenance.release()

    @bind("previewCleanup")
    def preview_cleanup(request: Request):
        return review(request)

    @bind("applyCleanup")
    def cleanup(request: Request, body: m.ConfirmCleanup):
        return review(request, body.preview_id)

    @bind("restore")
    def restore(request: Request, response: Response, body: m.Restore):
        owner = actor(request)
        if not maintenance.acquire(blocking=False):
            raise Problem(409, "restore_busy")
        try:
            stage.apply(request, body.preview_id, owner)
            reviews.pending = None
        finally:
            maintenance.release()
        app.state.previews.clear()
        app.state.keywords.clear()
        app.state.search.local.clear()
        with app.state.search.lock:
            app.state.search.pending.clear()
        app.state.screen_events.notify(None)
        response.delete_cookie(auth.COOKIE)

    @bind("clearCache")
    def clear(lib: DB):
        lib.db.execute("DELETE FROM pull_sets WHERE expires_at<=unixepoch()")
        app.state.previews.clear()
        app.state.keywords.clear()
        app.state.search.local.clear()
        return usage(lib)
