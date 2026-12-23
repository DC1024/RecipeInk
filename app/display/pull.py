"""Read-only device protocol. The token, never a caller-supplied ID, selects a target."""

import hashlib
import hmac
import secrets
import time
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Query, Request, Response

from app import auth
from app.api import models as m
from app.auth import Limit
from app.domain.display import Frame, Manifest, NextFrame
from app.errors import Problem

Batch = Annotated[str, Query(pattern=r"^[A-Za-z0-9_-]{1,128}$")]
PageNumber = Annotated[int, Query(ge=1, le=100)]
PAIR_TTL = 300
GRACE = 60


def next_fields(batch, start, count):
    return dict(
        batch=batch,
        start_page=start,
        page_count=count,
        image_url=f"/api/device/frame?batch={batch}&page={start}",
        manifest_url=f"/api/device/manifest?batch={batch}",
    )


def make_manifest(batch, start, profile, rendered):
    if profile.transport != "pull":
        return None
    w, h = (
        (profile.native_width, profile.native_height)
        if profile.rotation_by == "server"
        else profile.reading_size
    )
    count = len(rendered)
    mode = (
        "touch"
        if profile.next_action == "touch_refresh"
        else (profile.input if profile.input in ("short", "short_long") else "none")
    )
    frames = []
    for r in rendered:
        frames.append(
            Frame(
                **r.page.model_dump(exclude={"width", "height"}),
                width=w,
                height=h,
                sha256=hashlib.sha256(r.device_png).hexdigest(),
                size_bytes=len(r.device_png),
                format="png_bw",
                controls=r.controls,
                url=f"/api/device/frame?batch={batch}&page={r.page.page}",
            )
        )
    return Manifest(
        **next_fields(batch, start, count),
        frames=frames,
        interaction=mode,
        offline_pages=profile.can_flip_offline(count),
        reading_rotation=profile.mount_clockwise if profile.rotation_by == "server" else 0,
    )


def store(db, tid, manifest, rendered):
    if not manifest:
        return
    now = int(time.time())
    db.execute(
        "DELETE FROM pull_sets WHERE expires_at<=? OR (target_id=? AND expires_at IS NOT NULL)", (now, tid)
    )
    db.execute("UPDATE pull_sets SET expires_at=? WHERE target_id=?", (now + GRACE, tid))
    db.execute("INSERT INTO pull_sets VALUES(?,?,?,NULL)", (manifest.batch, tid, manifest.model_dump_json()))
    db.executemany(
        "INSERT INTO pull_frames VALUES(?,?,?)",
        ((manifest.batch, r.page.page, r.device_png) for r in rendered),
    )


def authorized(db, request):
    token = request.headers.get("x-device-token", "")
    if len(token) == 43:
        row = db.execute("SELECT id FROM devices WHERE device_digest=?", (auth.digest(token),)).fetchone()
        if row:
            return row[0]
    raise Problem(401, "device_denied")


def package(db, request, batch):
    tid = authorized(db, request)
    row = db.execute(
        """SELECT manifest FROM pull_sets WHERE target_id=? AND batch=?
                        AND (expires_at IS NULL OR expires_at>?)""",
        (tid, batch, int(time.time())),
    ).fetchone()
    if not row:
        raise Problem(410, "batch_expired")
    return row[0]


def install(app, bind, DB):
    pepper = secrets.token_bytes(32)
    attempts = auth.Attempts()
    global_limit = Limit(30, "rate_limit")

    def digest(code):
        return hmac.digest(pepper, code.encode("ascii"), "sha256")

    @bind("pairCode")
    def issue(lib: DB, id: str):
        from .service import target

        if target(lib, id).profile.transport != "pull":
            raise Problem(422, "unsupported_target")
        expires = int(time.time()) + PAIR_TTL
        while True:
            code = f"{secrets.randbelow(1_000_000):06d}"
            if not lib.db.execute("SELECT 1 FROM devices WHERE pair_digest=?", (digest(code),)).fetchone():
                break
        lib.db.execute(
            "UPDATE devices SET pair_digest=?,pair_expires_at=?,pair_attempts=0 WHERE id=?",
            (digest(code), expires, id),
        )
        return m.PairCode(code=code, expires_at=datetime.fromtimestamp(expires, UTC))

    @bind("pair")
    def redeem(lib: DB, request: Request, body: m.Pair):
        host = request.client.host
        attempts.check(host)
        global_limit.check("all")
        row = lib.db.execute(
            "SELECT id FROM devices WHERE pair_digest=? AND pair_expires_at>?",
            (digest(body.code), int(time.time())),
        ).fetchone()
        if not row:
            raise Problem(401, "pair_denied")
        token = secrets.token_urlsafe(32)
        lib.db.execute(
            """UPDATE devices SET device_digest=?,pair_digest=NULL,
                          pair_expires_at=NULL,pair_attempts=0 WHERE id=?""",
            (auth.digest(token), row[0]),
        )
        attempts.reset(host)
        return m.Grant(token=token, target_id=row[0])

    @bind("nextFrame")
    def latest(lib: DB, request: Request, response: Response):
        tid = authorized(lib.db, request)
        row = lib.db.execute(
            """SELECT b.batch,b.start_page,json_array_length(b.plan,'$.pages')
            FROM display_state s JOIN display_batches b USING(batch) WHERE s.target_id=?""",
            (tid,),
        ).fetchone()
        if not row:
            return Response(status_code=204)
        tag = f'"{row[0]}-{row[1]}"'
        validators = request.headers.get("if-none-match", "").split(",")
        if any(v.strip().removeprefix("W/") in (tag, "*") for v in validators):
            return Response(status_code=304, headers={"ETag": tag})
        response.headers["ETag"] = tag
        return NextFrame(**next_fields(*row))

    @bind("manifest")
    def metadata(lib: DB, request: Request, batch: Batch):
        return Manifest.model_validate_json(package(lib.db, request, batch))

    @bind("frame")
    def image(lib: DB, request: Request, batch: Batch, page: PageNumber):
        package(lib.db, request, batch)
        row = lib.db.execute("SELECT png FROM pull_frames WHERE batch=? AND page=?", (batch, page)).fetchone()
        if not row:
            raise Problem(422, "invalid_page")
        return Response(row[0], media_type="image/png")
