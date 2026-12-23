"""Display administration and scoped, read-only browser routes."""
import asyncio
import base64
import io
import json
import secrets
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated

import qrcode
from fastapi import Path as Param, Query, Request, Response
from fastapi.responses import FileResponse, StreamingResponse

from app import auth
from app.api import models as m
from app.db.library import Library
from app.domain.display import Confirm, DeviceProfile, PlanRequest, Selection
from app.errors import Problem
from app.render.cards import calibration
from . import service

ID = Annotated[int, Param(gt=0, le=9223372036854775807)]
Positive = Annotated[int, Query(gt=0, le=9223372036854775807)]
Offset = Annotated[int, Query(ge=0, le=9223372036854775807)]
Limit = Annotated[int, Query(gt=0, le=100)]


def collection(lib, cid):
    row = lib.db.execute("SELECT name,revision,options FROM collections WHERE id=?", (cid,)).fetchone()
    if not row:
        raise Problem(404, "not_found")
    items = lib.db.execute("""SELECT recipe_id,servings,seen_version FROM collection_items
        WHERE collection_id=? ORDER BY position""", (cid,))
    return m.SavedCollection(id=cid, name=row[0], revision=row[1], options=json.loads(row[2]),
                             items=[dict(i) for i in items])


def save_items(lib, cid, body):
    for i, item in enumerate(body.items, 1):
        if lib.current_version(item.recipe_id) != item.seen_version:
            raise Problem(409, "version_conflict")
        lib.db.execute("INSERT INTO collection_items VALUES(?,?,?,?,?)",
                       (cid, i, item.recipe_id, item.seen_version, item.servings))
    return collection(lib, cid)


def changed(cursor):
    if cursor.rowcount != 1:
        raise Problem(409, "version_conflict")


def supported(profile, old=None):
    if (profile.transport not in ("browser", "file", "pull") or not profile.next_action
            or (old and old.transport != profile.transport)):
        raise Problem(422, "unsupported_target")


def download(body, images, profile):
    data, mime, filename = service.export(body, images, profile)
    return Response(data, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{filename}"'})


def active(lib, body):
    row = service.current(lib, body.target_id)
    if not row or row["batch"] != body.batch:
        raise Problem(409, "preview_stale")
    return row


def screen_target(lib, token):
    row = lib.db.execute("SELECT id FROM devices WHERE screen_digest=?", (auth.digest(token),)).fetchone()
    if not row:
        raise Problem(401, "screen_denied")
    return row[0]


class Events:
    """Bounded invalidation signals. The first read after (re)connection closes the subscribe race."""
    def __init__(self):
        self.lock = threading.Lock()
        self.listeners = set()

    def notify(self, tid):
        def wake(queue):
            if queue.empty():
                queue.put_nowait(None)

        with self.lock:
            for target, loop, queue in self.listeners:
                if (tid is None or tid == target) and not loop.is_closed():
                    loop.call_soon_threadsafe(wake, queue)

    async def stream(self, tid, authorized):
        queue = asyncio.Queue(1)
        entry = (tid, asyncio.get_running_loop(), queue)
        with self.lock:
            self.listeners.add(entry)
        try:
            while await asyncio.to_thread(authorized):
                yield "data: update\n\n"
                await queue.get()
            yield "event: revoked\ndata: revoked\n\n"
        finally:
            with self.lock:
                self.listeners.discard(entry)


def install(app, bind, DB, transaction):
    drafts = service.Previews()
    events = Events()
    app.state.previews = drafts
    app.state.screen_events = events

    @contextmanager
    def admin(request, write=False):
        with transaction(write) as db:
            actor = auth.session_actor(db, request)
            if not actor:
                raise Problem(401, "login_required")
            yield Library(db, actor)

    @bind("listCollections")
    def collections(lib: DB, offset: Offset = 0, limit: Limit = 25):
        rows = lib.db.execute("SELECT id FROM collections ORDER BY id DESC LIMIT ? OFFSET ?", (limit, offset))
        return m.Listing(items=[collection(lib, r[0]) for r in rows],
                         total=lib.scalar("SELECT count(*) FROM collections"), offset=offset)

    @bind("getCollection")
    def get_collection(lib: DB, id: ID):
        return collection(lib, id)

    @bind("createCollection")
    def create_collection(lib: DB, body: m.Collection):
        cid = lib.db.execute("INSERT INTO collections(name,options) VALUES(?,?)",
                             (body.name, body.options.model_dump_json())).lastrowid
        return save_items(lib, cid, body)

    @bind("editCollection")
    def edit_collection(lib: DB, id: ID, body: m.EditCollection):
        changed(lib.db.execute("""UPDATE collections SET name=?,options=?,revision=revision+1
            WHERE id=? AND revision=?""", (body.name, body.options.model_dump_json(), id, body.expected_revision)))
        lib.db.execute("DELETE FROM collection_items WHERE collection_id=?", (id,))
        return save_items(lib, id, body)

    @bind("deleteCollection")
    def delete_collection(lib: DB, id: ID, expected_revision: Positive):
        changed(lib.db.execute("DELETE FROM collections WHERE id=? AND revision=?", (id, expected_revision)))

    @bind("listTargets")
    def targets(lib: DB, offset: Offset = 0, limit: Limit = 25):
        rows = lib.db.execute("SELECT id FROM devices ORDER BY rowid DESC LIMIT ? OFFSET ?", (limit, offset))
        return m.Listing(items=[service.target(lib, r[0]) for r in rows],
                         total=lib.scalar("SELECT count(*) FROM devices"), offset=offset)

    @bind("createTarget")
    def create_target(lib: DB, body: m.Target):
        supported(body.profile)
        tid = secrets.token_urlsafe(12)
        lib.db.execute("INSERT INTO devices(id,name,profile) VALUES(?,?,?)",
                       (tid, body.name, body.profile.model_dump_json()))
        return service.target(lib, tid)

    @bind("editTarget")
    def edit_target(lib: DB, id: str, body: m.UpdateTarget):
        supported(body.profile, service.target(lib, id).profile)
        changed(lib.db.execute("""UPDATE devices SET name=?,profile=?,revision=revision+1
            WHERE id=? AND revision=?""", (body.name, body.profile.model_dump_json(), id, body.expected_revision)))
        return service.target(lib, id)

    @bind("deleteTarget")
    def delete_target(request: Request, id: str, expected_revision: Positive):
        with admin(request, True) as lib:
            lib.db.execute("DELETE FROM display_state WHERE target_id=?", (id,))
            lib.db.execute("DELETE FROM display_batches WHERE target_id=?", (id,))
            changed(lib.db.execute("DELETE FROM devices WHERE id=? AND revision=?", (id, expected_revision)))
        events.notify(id)

    @bind("preview")
    def preview(request: Request, body: PlanRequest):
        with admin(request) as lib:
            source = service.resolve(lib, body)
        return drafts.generate(source, lib.actor)

    @bind("randomPreview")
    def random_preview(request: Request, body: m.RandomRequest):
        with admin(request) as lib:
            rows = lib.db.execute("""SELECT id,current_version FROM recipes
                WHERE (? IS NULL OR category=?) ORDER BY random() LIMIT ?""", (body.category, body.category, body.count))
            items = [Selection(recipe_id=r[0], version=r[1], servings=1) for r in rows]
            if len(items) != body.count or body.options.primary_position > len(items):
                raise Problem(422, "not_enough_recipes")
            plan = PlanRequest(target_id=body.target_id, language=body.language, items=items,
                               **body.options.model_dump(exclude_unset=True))
            source = service.resolve(lib, plan)
        return m.RandomResult(plan=plan, preview=drafts.generate(source, lib.actor))

    @bind("previewFrame")
    def frame(lib: DB, preview_id: str, page: Positive):
        draft = drafts.get(preview_id, lib.actor)
        if page > len(draft.frames):
            raise Problem(422, "invalid_page")
        image = draft.frames[page-1]
        return Response(image.interactive_preview or image.png, media_type="image/png")

    @bind("publish")
    def publish(request: Request, body: Confirm):
        with admin(request, True) as lib:
            saved = service.publish(lib, body, drafts.get(body.preview_id, lib.actor))
        events.notify(body.target_id)
        return saved

    @bind("exportPages")
    def export_pages(request: Request, body: m.Export):
        with admin(request) as lib:
            draft = drafts.get(body.preview_id, lib.actor)
        return download(body, [f.png for f in draft.frames], draft.profile)

    @bind("savedDisplay")
    def saved_display(lib: DB, target_id: str):
        service.target(lib, target_id)
        row = service.current(lib, target_id)
        if not row:
            return Response(status_code=204)
        return m.SavedDisplay(batch=row["batch"], start_page=row["start_page"],
                              page_count=len(json.loads(row["plan"])["pages"]),
                              auto_advance_seconds=row["seconds"], created_at=row["created_at"])

    @bind("savedExport")
    def saved_export(request: Request, body: m.SavedExport):
        with admin(request) as lib:
            row = active(lib, body)
            profile = DeviceProfile.model_validate(json.loads(row["plan"])["profile"])
            images = [r[0] for r in lib.db.execute(
                "SELECT png FROM display_pages WHERE batch=? ORDER BY page", (body.batch,))]
        return download(body, images, profile)

    @bind("carousel")
    def carousel(request: Request, body: m.Mode):
        with admin(request, True) as lib:
            row = active(lib, body)
            plan = json.loads(row["plan"])
            if plan["profile"]["transport"] != "browser" or len(plan["pages"]) < 2:
                raise Problem(422, "unsupported_target")
            lib.db.execute("DELETE FROM screen_mode WHERE batch=?", (body.batch,))
            if body.auto_advance_seconds is not None:
                if not 2 <= body.auto_advance_seconds <= 86400:
                    raise Problem(422, "invalid_interval")
                lib.db.execute("INSERT INTO screen_mode VALUES(?,?)", (body.batch, body.auto_advance_seconds))
        events.notify(body.target_id)

    @bind("testCard")
    def test_card(request: Request, id: str):
        with admin(request) as lib:
            profile = service.target(lib, id).profile
        with drafts.render_lock:
            data = calibration(profile)
        return Response(data, media_type="image/png", headers={
            "Content-Disposition": 'attachment; filename="recipeink-test.png"'})

    @bind("screenGrant")
    def grant(request: Request, id: str):
        with admin(request, True) as lib:
            if service.target(lib, id).profile.transport != "browser":
                raise Problem(422, "unsupported_target")
            token = secrets.token_urlsafe(32)
            url = str(request.base_url) + "screen/" + token
            buffer = io.BytesIO()
            qrcode.make(url, box_size=6).save(buffer, format="PNG")
            lib.db.execute("UPDATE devices SET screen_digest=? WHERE id=?", (auth.digest(token), id))
        events.notify(id)
        return m.ScreenGrant(target_id=id, token=token, url=url, qr_png=base64.b64encode(buffer.getvalue()).decode())

    @bind("revoke")
    def revoke(request: Request, id: str, body: m.Revoke):
        with admin(request, True) as lib:
            service.target(lib, id)
            if body.scope in ("screen", "all"):
                lib.db.execute("UPDATE devices SET screen_digest=NULL WHERE id=?", (id,))
            if body.scope in ("device", "all"):
                lib.db.execute("UPDATE devices SET device_digest=NULL,pair_digest=NULL,pair_expires_at=NULL WHERE id=?", (id,))
        events.notify(id)

    @bind("reader")
    def reader(lib: DB, token: str):
        screen_target(lib, token)
        return FileResponse(Path(__file__).resolve().parents[1] / "web/screen.html")

    @bind("readScreen")
    def screen(lib: DB, token: str):
        row = service.current(lib, screen_target(lib, token))
        if not row:
            return Response(status_code=204)
        plan = json.loads(row["plan"])
        pages = lib.db.execute("SELECT content FROM display_pages WHERE batch=? ORDER BY page", (row["batch"],))
        return m.Screen(batch=row["batch"], start_page=row["start_page"], language=plan["language"],
                        interactive=plan["profile"]["input"] != "none", auto_advance_seconds=row["seconds"],
                        pages=[m.BrowserPage.model_validate_json(r[0]) for r in pages])

    @bind("screenEvents")
    def screen_events(lib: DB, token: str):
        tid = screen_target(lib, token)

        def authorized():
            with transaction(False) as db:
                return db.execute("SELECT 1 FROM devices WHERE id=? AND screen_digest=?",
                                  (tid, auth.digest(token))).fetchone() is not None

        return StreamingResponse(events.stream(tid, authorized), media_type="text/event-stream",
                                 headers={"X-Accel-Buffering": "no"})

