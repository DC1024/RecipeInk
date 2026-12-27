"""In-container B3 probes. Loaded via stdin by tools.m13_verify, never on a live library."""
import base64
import hashlib
import http.client
import json
import os
import random
import sqlite3
import sys
import time
from contextlib import closing
from pathlib import Path

from m5_probe import API, CLOCK, DATA, Work, environment, log, usage

DB = DATA / "recipeink.db"
STATE = DATA / "fixture.json"
ARCHIVE = DATA / "test.zip"
MIB = 1024**2


def ready():
    start = CLOCK()
    for _ in range(300):
        try:
            if json.loads(API().fetch("/healthz"))["ready"]:
                return round(CLOCK() - start, 3)
        except OSError:
            pass
        time.sleep(.1)
    raise TimeoutError("startup")


def fingerprint():
    # Ignore credentials that must change on restore. Hash all durable content in stable order.
    from app.db.backup import NEW_TABLES, TABLES
    h = hashlib.sha256()
    with closing(sqlite3.connect(DB)) as db:
        assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        for table in TABLES + NEW_TABLES:
            h.update(table.encode())
            columns = [r[1] for r in db.execute(f"PRAGMA table_info({table})")
                       if r[1] not in {"screen_digest", "device_digest", "pair_digest", "pair_expires_at",
                                       "pair_attempts"}]
            for row in db.execute(f"SELECT {','.join(columns)} FROM {table} ORDER BY rowid"):
                h.update(repr(row).encode())
        counts = db.execute("""SELECT count(DISTINCT recipe_id), count(*),
              count(json_extract(doc,'$.illustration.gray4')), sum(length(cast(doc AS blob)))
              FROM recipe_versions""").fetchone()
        log("content", recipes=counts[0], versions=counts[1], photos=counts[2], json_bytes=counts[3],
            pages=db.execute("PRAGMA page_count").fetchone()[0],
            free=db.execute("PRAGMA freelist_count").fetchone()[0], sha256=h.hexdigest())
    return h.hexdigest()


def populate(target):
    """Append actual validated V1–V3 documents, leaving room below the pre-compaction limit."""
    from app.domain.recipe import Recipe
    rng = random.Random(1303)
    with closing(sqlite3.connect(DB)) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        page = db.execute("PRAGMA page_size").fetchone()[0]
        rid = db.execute("SELECT max(id) FROM recipes").fetchone()[0]
        while db.execute("PRAGMA page_count").fetchone()[0] * page < target:
            rid += 1
            name = f"合成冷萃 {rid}"
            db.execute("INSERT INTO recipes(id,name,category,current_version) VALUES(?,?,'coffee',3)",
                       (rid, name))
            for v in (1, 2, 3):
                photo = base64.b64encode(rng.randbytes(32768)).decode()
                item = Recipe.model_validate(dict(schema_version=1, name=name, category="coffee",
                    base_servings=1, notes=f"样本 {rid} V{v}", illustration=dict(gray4=photo),
                    ingredients=[dict(name="冷萃液", amount=str(100+v), unit="ml")],
                    steps=[dict(seq=1, text="倒入杯中")]))
                db.execute("INSERT INTO recipe_versions(recipe_id,version,doc) VALUES(?,?,?)",
                           (rid, v, item.model_dump_json(exclude_defaults=True)))
        db.commit()
        assert db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0


def transfer(c, upload=False, status=200):
    # Match browser endpoints. Stream both directions instead of buffering the archive in RAM.
    start = CLOCK()
    with closing(http.client.HTTPConnection("127.0.0.1", 8100, timeout=240)) as conn:
        if upload:
            headers = {**c.headers, "Content-Type": "application/zip", "Content-Length": str(ARCHIVE.stat().st_size)}
            with ARCHIVE.open("rb") as body:
                conn.request("POST", "/api/restore/preview", body, headers)
        else:
            conn.request("POST", "/api/backup", headers=c.headers)
        response = conn.getresponse()
        assert response.status == status, response.status
        if status != 200:
            return json.loads(response.read())["code"]
        if not upload:
            with ARCHIVE.open("xb") as file:
                while chunk := response.read(MIB):
                    file.write(chunk)
            with ARCHIVE.open("rb") as file:
                digest = hashlib.file_digest(file, "sha256").hexdigest()
            log("download", elapsed_s=round(CLOCK()-start, 3), size=ARCHIVE.stat().st_size, sha256=digest)
            return
        result = json.loads(response.read())
        log("preview", elapsed_s=round(CLOCK()-start, 3), versions=result["versions"], recipes=result["recipes"])
        return result


def initialize(fixtures):
    work = Work(fixtures)
    c = work.c
    c.api("recipes/1/preferences", dict(favorite=True, private_notes="synthetic"), "PUT")
    c.api("collections", dict(name="试验", items=[dict(recipe_id=1, servings=1, seen_version=3)],
                              options=dict(pages=["overview"])))
    populate(253 * MIB)
    assert 253 * MIB <= DB.stat().st_size < 256 * MIB
    log("seeded", db_bytes=DB.stat().st_size)
    expected = fingerprint()
    transfer(c)
    c.api("recipes", dict(schema_version=1, name="after-backup"))
    before = fingerprint()
    assert before != expected
    STATE.write_text(json.dumps(dict(password=work.pwd, token=work.screen, target=work.tid,
                                     batch=work.batch, expected=expected, before=before)))


def restore(interrupt):
    state = json.loads(STATE.read_text())
    c = API()
    c.api("login", state["password"])
    assert fingerprint() == state["before"]
    assert c.api("screen/" + state["token"])["batch"] == state["batch"]
    # Checkpoint before preview so no maintenance can invalidate its data_version.
    with closing(sqlite3.connect(DB)) as db:
        assert db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0
    start = CLOCK()
    plan = transfer(c, upload=True)
    assert plan["recipes"] + 1 == plan["current_recipes"]
    confirm = dict(preview_id=plan["preview_id"], confirm_replace=True)
    t = CLOCK()
    if interrupt:
        # A separate process outside the container will stop only this labelled test container.
        try:
            c.api("restore", confirm)
        except http.client.RemoteDisconnected:
            sys.exit(1)
        raise AssertionError("Missed the interruption point")
    # The short M5 API helper times out at 25 seconds. The UI waits for fetch completion.
    # Match the upload timeout for this near-limit commit and record the full measured delay.
    with closing(http.client.HTTPConnection("127.0.0.1", 8100, timeout=240)) as conn:
        conn.request("POST", "/api/restore", json.dumps(confirm), c.headers)
        response = conn.getresponse()
        assert response.status == 204 and not response.read(), response.status
    applied = CLOCK()
    c.fetch("/api/usage", expect=401)
    c.fetch("/api/screen/" + state["token"], expect=401)
    c.api("login", state["password"])
    tid = state["target"]
    fresh = c.api(f"devices/{tid}/screen-token", {})["token"]
    assert c.api("screen/" + fresh)["batch"] == state["batch"]
    assert c.api("recipes")["total"] == plan["recipes"]
    log("readable", apply_s=round(applied-t, 3), exceeded_25s=applied-t > 25,
        preview_to_read_s=round(CLOCK()-start, 3), **usage())
    assert fingerprint() == state["expected"]
    safety = sorted(DATA.glob("before-restore-*.zip"))
    assert len(safety) == 4
    import zipfile
    with zipfile.ZipFile(safety[-1]) as z:
        assert z.testzip() is None
    log("safety", count=len(safety), orphan_bytes=sum(p.stat().st_size for p in DATA.glob(".restore-*/*")))


def space(fixtures):
    w = Work(fixtures)
    c = w.c
    size = os.statvfs(DATA)
    assert size.f_blocks * size.f_frsize <= 64 * MIB
    populate(10 * MIB)
    initial = fingerprint()
    # Constrain a disposable 64 MiB tmpfs only. Never fill the host filesystem.
    pad = DATA / "reserved"
    with pad.open("xb") as f:
        while os.statvfs(DATA).f_bavail * size.f_frsize > 3 * MIB:
            f.write(bytes(MIB))
    for n in range(3):
        assert transfer(c, status=503) == "backup_failed"
        assert fingerprint() == initial
        assert c.api("screen/" + w.screen)["batch"] == w.batch
        log("space_refusal", trial=n+1, free_bytes=os.statvfs(DATA).f_bavail * size.f_frsize)
    pad.unlink()
    transfer(c)


def mixed(fixtures, seconds):
    from capacity_probe import offline
    from m5_probe import Reader
    from concurrent.futures import ThreadPoolExecutor

    w = Work(fixtures)
    c = w.c
    offline(w)
    other = API()
    other.api("login", w.pwd)
    device = API()

    def target(pull=False):
        profile = dict(transport="browser", native_width=800, native_height=480, input="touch", formats=["html"])
        if pull:
            profile.update(transport="pull", formats=["png_bw"], interactive_controls=True,
                           atomic_batch=True, local_pages=10, wake="manual")
        return c.api("devices", dict(name="M13", profile=profile))["id"]

    def publish(tid, first):
        plan = dict(w.party, target_id=tid, start_page=first)
        p = c.api("display/preview", plan)
        assert p["can_save"] and len(p["pages"]) == 5
        return c.api("display/current", dict(plan, preview_id=p["preview_id"]))["batch"]

    targets = [w.tid, target(), target()]
    screen = [Reader(c.api(f"devices/{tid}/screen-token", {})["token"]) for tid in targets]
    panel = target(True)
    code = c.api(f"devices/{panel}/pair-code", {})["code"]
    device.headers["X-Device-Token"] = device.api("device/pair", dict(code=code))["token"]
    previous = publish(panel, 1)
    doc = c.api("recipes/1")["doc"]
    first_draft = w.preview()
    n = 0
    begin = CLOCK()
    log("mixed_start", duration=seconds)
    with ThreadPoolExecutor(3) as pool:
        while CLOCK()-begin < seconds:
            tick = CLOCK()
            updated = dict(expected_version=n+3, doc=dict(doc, notes=f"trial {n}"))
            c.api("recipes/1", updated, "PUT")
            other.api("recipes/1", updated, "PUT", expect=409)
            assert other.api("recipes/1")["version"] == n+4
            term = (n * 17) % 500
            item = c.api("search", dict(query=f"原料{term}", provider="pack",
                                       allow_web=False, localization={}))["candidates"][0]
            if n < 3:
                capture = dict(request_id=f"trial{n}", candidate_id=item["candidate_id"], doc=item["doc"])
                assert c.api("recipes/capture", capture) == c.api("recipes/capture", capture)
                assert c.api("recipes")["total"] == 1004+n

            # Read an old frame in chunks across a switch, then compare against its original manifest.
            head = device.api("device/next")
            assert head["batch"] == previous
            manifest = json.loads(device.fetch(head["manifest_url"]))
            frame = manifest["frames"][head["start_page"]-1]
            with closing(http.client.HTTPConnection("127.0.0.1", 8100, timeout=20)) as conn:
                conn.request("GET", frame["url"], headers=device.headers)
                reply = conn.getresponse()
                assert reply.status == 200
                chunk = reply.read(64)
                previous = publish(panel, 1+(n+1) % 5)
                time.sleep(.15)
                data = chunk + reply.read()
                assert hashlib.sha256(data).hexdigest() == frame["sha256"]
                assert device.api("device/next")["batch"] == previous

            drop = n % 3
            screen[drop].close()
            batches = [publish(tid, 1+(i+n) % 5) for i, tid in enumerate(targets)]
            assert len(set(batches)) == 3
            def check(i):
                reader = screen[i]
                if drop == i:
                    reader.open()
                else:
                    reader.signal()
                reader.check(batches[i], i+n)
                reader.check(batches[i], i+n+1)
                assert reader.client.api(reader.path)["start_page"] == (i+n) % 5 + 1

            list(pool.map(check, range(3)))
            cache = c.api("usage")["cache_bytes"]
            assert 0 < cache <= 20_000_000
            n += 1
            log("mixed_cycle", n=n, elapsed_s=round(CLOCK()-begin, 3), work_ms=round((CLOCK()-tick)*1000, 2),
                cache=cache, reconnect=drop, **usage())
            time.sleep(max(0, min(tick+15, begin+seconds)-CLOCK()))

    assert n >= seconds/15 * .99 and CLOCK() - begin >= seconds
    log("load_complete", elapsed_s=round(CLOCK()-begin, 3), n=n)
    c.fetch("/api/display/preview/" + first_draft + "/frame?page=1", expect=409)
    assert c.api("cache/clear", {})["cache_bytes"] == 0
    for i, reader in enumerate(screen):
        reader.check(batches[i], i)
        c.api(f"devices/{targets[i]}/revoke", dict(scope="screen"))
        assert reader.stream.readline() == b"event: revoked\n"
        reader.close()
        reader.client.fetch("/api/" + reader.path, expect=401)
    c.api(f"devices/{panel}/revoke", dict(scope="device"))
    device.fetch("/api/device/next", expect=401)
    assert c.api("recipes/1/versions")["total"] == 3
    assert c.api("recipes")["total"] == 1006
    fingerprint()
    log("mixed_end", n=n, elapsed_s=round(CLOCK()-begin, 3), **usage())


def main():
    assert __debug__ and os.environ.get("RI_TEST_CONTAINER") == "isolated" and DATA == Path("/data")
    mode = sys.argv[1]
    log("ready", seconds=ready())
    environment()
    if mode in ("seed", "space"):
        assert not STATE.exists() and not API().api("me")["initialized"]
        (initialize if mode == "seed" else space)(json.load(sys.stdin))
    elif mode in ("mixed", "mixed2h", "natural24"):
        assert not STATE.exists() and not API().api("me")["initialized"]
        mixed(json.load(sys.stdin), {"mixed": 60, "mixed2h": 7200, "natural24": 86400}[mode])
    elif mode in ("interrupt", "restore"):
        restore(mode == "interrupt")
    else:
        raise ValueError(mode)


if __name__ == "__main__":
    main()
