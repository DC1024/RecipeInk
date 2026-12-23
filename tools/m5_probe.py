"""Disposable container workload. Invoked only by tools.acceptance_m5 with fresh volumes."""

import hashlib
import http.client
import http.server
import io
import json
import os
import platform
import secrets
import sqlite3
import sys
import threading
import time
import zipfile
from contextlib import closing
from pathlib import Path
from urllib.parse import urlencode

DATA = Path("/data")
CLOCK = time.monotonic
SIZES = [(800, 480), (480, 800), (400, 300), (300, 400), (296, 128), (128, 296)]
TICKS = os.sysconf("SC_CLK_TCK")


def log(event, **fields):
    print(json.dumps(dict(event=event, t=round(CLOCK(), 4), **fields)), flush=True)


def usage():
    stat = Path("/proc/1/stat").read_text().split()
    status = dict(line.split(":", 1) for line in Path("/proc/1/status").read_text().splitlines())
    current = Path("/sys/fs/cgroup/memory.current")
    return dict(
        rss_kib=int(status["VmRSS"].split()[0]),
        hwm_kib=int(status["VmHWM"].split()[0]),
        cpu_ticks=int(stat[13]) + int(stat[14]),
        start=int(stat[21]),
        cgroup_bytes=int(current.read_text()) if current.exists() else None,
    )


def sample(stop):
    while not stop.wait(1):
        log("sample", **usage())


class API:
    def __init__(self):
        self.headers = {"X-RecipeInk": "1", "Content-Type": "application/json"}

    def fetch(self, path, body=None, method=None, *, expect=None, extra=None):
        headers = {**self.headers, **(extra or {})}
        if body is not None and not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        with closing(http.client.HTTPConnection("127.0.0.1", 8100, timeout=25)) as conn:
            conn.request(method or ("POST" if body is not None else "GET"), path, body, headers)
            r = conn.getresponse()
            first = CLOCK()
            content = r.read()
            self.read_ms = round(1000 * (CLOCK() - first), 4)
            if cookie := r.getheader("Set-Cookie"):
                self.headers["Cookie"] = cookie.split(";")[0]
            if r.status != expect if expect else not 200 <= r.status < 300:
                raise ValueError(f"unexpected HTTP {r.status}")
            return content

    def api(self, path, *args, **kw):
        raw = self.fetch("/api/" + path, *args, **kw)
        return json.loads(raw) if raw else None


class Reader:
    def __init__(self, token):
        self.client = API()
        self.path = "screen/" + token
        self.open()

    def open(self):
        self.conn = http.client.HTTPConnection("127.0.0.1", 8100, timeout=20)
        self.conn.request("GET", "/api/" + self.path + "/events")
        self.stream = self.conn.getresponse()
        assert self.stream.status == 200
        self.signal()

    def signal(self):
        assert self.stream.readline() == b"data: update\n"
        assert self.stream.readline() == b"\n"

    def check(self, batch, pos):
        screen = self.client.api(self.path)
        assert screen["batch"] == batch and len(screen["pages"]) == 5
        assert screen["pages"][pos % 5]["page"] == pos % 5 + 1

    def close(self):
        self.stream.close()
        self.conn.close()


def seed(base, count=1000):
    # Empty, synthetic database, no concurrent traffic. Load all three versions atomically.
    from app.domain.recipe import Recipe

    with closing(sqlite3.connect(DATA / "recipeink.db")) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        assert db.execute("SELECT count(*) FROM recipes").fetchone() == (0,)
        for i in range(1, count + 1):
            name = f"{base['name']} {i:04}"
            db.execute(
                "INSERT INTO recipes(id,name,category,current_version) VALUES(?,?,?,3)",
                (i, name, base["category"]),
            )
            for v in range(1, 4):
                item = Recipe.model_validate(dict(base, name=name, notes=f"V{v}"))
                db.execute(
                    "INSERT INTO recipe_versions(recipe_id,version,doc) VALUES(?,?,?)",
                    (i, v, item.model_dump_json(exclude_defaults=True)),
                )


class Work:
    def __init__(self, fixtures):
        self.fixtures = fixtures
        self.c = API()
        self.pwd = dict(password=secrets.token_urlsafe(16))
        assert not self.c.api("me")["initialized"]
        self.c.api(
            "setup", self.pwd, extra={"X-Setup-Token": (DATA / "setup-token").read_text().strip()}
        )
        seed(fixtures["complex_tea"]["doc"])
        self.items = [
            dict(self.c.api("recipes", doc), servings=2 if i == 0 else 1)
            for i, doc in enumerate(fixtures["party"]["docs"])
        ]
        self.targets = {}
        for w, h in SIZES:
            profile = dict(
                native_width=w, native_height=h, transport="browser", formats=["html"], input="touch"
            )
            self.targets[w, h] = self.c.api("devices", dict(name=f"{w}x{h}", profile=profile))["id"]
        self.tid = self.targets[SIZES[0]]
        self.party = dict(target_id=self.tid, items=self.items, pages=["overview", "prep", "details"])
        self.screen = self.c.api(f"devices/{self.tid}/screen-token", {})["token"]
        assert self.c.api("recipes")["total"] == 1003
        start = CLOCK()
        png = self.single(SIZES[0], 0)
        log("first", ms=round((CLOCK() - start) * 1000, 3), png_bytes=len(png), **usage())
        self.batch = self.publish(self.preview())

    def single(self, size, n):
        plan = dict(
            target_id=self.targets[size],
            items=[dict(self.items[0], servings=n % 9 + 1)],
            selected_page=1,
        )
        p = self.c.api("display/preview", plan)
        assert p["can_save"] and len(p["pages"]) == 1
        self.frame = f"/api/display/preview/{p['preview_id']}/frame?page=1"
        png = self.c.fetch(self.frame)
        assert (
            png[:4] == b"\x89PNG"
            and tuple(int.from_bytes(png[i : i + 4], "big") for i in (16, 20)) == size
        )
        return png

    def preview(self):
        p = self.c.api("display/preview", self.party)
        assert p["can_save"] and len(p["pages"]) == 5
        return p["preview_id"]

    def publish(self, preview):
        return self.c.api("display/current", dict(self.party, preview_id=preview))["batch"]

    def export(self, preview):
        data = self.c.fetch("/api/display/export", dict(preview_id=preview, output="zip"))
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            assert len(z.namelist()) == 5 and z.testzip() is None
        return data


class Provider(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        assert self.path == "/v1/chat/completions"
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert body["model"] == "local-fixture"
        answer = json.dumps(
            [
                dict(
                    variant_label="fixture",
                    doc=dict(name="本地咖啡", ingredients=[dict(name="咖啡粉")]),
                )
            ]
        )
        reply = json.dumps(dict(choices=[dict(message=dict(content=answer))])).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(reply)))
        self.end_headers()
        self.wfile.write(reply)


def soak(w, duration):
    c = w.c
    reader = Reader(w.screen)
    reader.check(w.batch, 0)
    doc = c.api("recipes/1")["doc"]
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Provider) as local:
        threading.Thread(target=local.serve_forever, daemon=True).start()
        port = local.server_port
        c.api(
            "settings/llm",
            dict(
                base_url=f"http://127.0.0.1:{port}/v1",
                model="local-fixture",
                api_key=secrets.token_hex(16),
            ),
            "PUT",
        )
        begin = CLOCK()
        log("soak_start", seconds=duration, **usage())
        n = retries = connections = 0
        while CLOCK() - begin < duration:
            tick = CLOCK()
            # One write every 15 seconds, within the configured search rate.
            doc["notes"] = f"Edit {n + 1}"
            c.api("recipes/1", dict(expected_version=3 + n, doc=doc), "PUT")
            assert c.api("recipes/1")["version"] == 4 + n
            assert c.api("recipes?" + urlencode({"q": "牛奶"}))["total"] >= 1000
            candidate = c.api("search", dict(query="coffee", allow_web=False))["candidates"][0]
            assert candidate["doc"]["name"] == "本地咖啡"
            w.party["start_page"] = 1 + n % 5
            ref = w.preview()
            if n % 5 == 0:
                c.api("cache/clear", {})
                c.api("display/current", dict(w.party, preview_id=ref), expect=409)
                reader.check(w.batch, n)
                ref = w.preview()
                retries += 1
            w.export(ref)
            disconnect = n % 4 == 0
            if disconnect:
                reader.close()
            w.batch = w.publish(ref)
            if disconnect:
                reader.open()
                connections += 1
            else:
                reader.signal()
            reader.check(w.batch, n)
            assert c.api("cache/clear", {})["cache_bytes"] == 0
            n += 1
            log(
                "cycle",
                n=n,
                elapsed=round(CLOCK() - begin, 3),
                work_ms=round((CLOCK() - tick) * 1000, 2),
                reconnects=connections,
                retries=retries,
                **usage(),
            )
            time.sleep(max(0, min(tick + 15, begin + duration) - CLOCK()))
        reader.check(w.batch, n)
        reader.close()
        assert c.api("recipes/1")["doc"]["notes"] == f"Edit {n}"
        assert c.api("recipes/1/versions")["total"] == 3
        assert c.api("recipes")["total"] == 1003
        with closing(sqlite3.connect(DATA / "recipeink.db")) as db:
            assert db.execute("pragma integrity_check").fetchone() == ("ok",)
            assert not db.execute("pragma foreign_key_check").fetchall()
        local.shutdown()
        log(
            "soak_end",
            n=n,
            elapsed=round(CLOCK() - begin, 3),
            reconnects=connections,
            retries=retries,
            **usage(),
        )


def monitor_idle(label, seconds, settle):
    log("settle", phase=label, seconds=settle)
    time.sleep(settle)
    log("idle_begin", phase=label, **usage())
    time.sleep(seconds)
    log("idle_end", phase=label, **usage())


def measure(label, count, request):
    times = []
    sizes = []
    for n in range(count):
        before = CLOCK()
        data = request(n)
        times.append(round((CLOCK() - before) * 1000, 4))
        sizes.append(len(data))
    log("series", name=label, ms=times, sizes=sizes, **usage())


def examples(w):
    c = w.c
    extras = [
        dict(w.fixtures["iced_pour"]["doc"]),
        dict(w.fixtures["missing"]["doc"], base_servings=1),
        dict(w.fixtures["complex_tea"]["doc"], name="长标题乌龙鲜奶茶 · Osmanthus Oolong " * 5),
    ]
    for label, doc in zip(("iced", "missing", "long"), extras):
        item = dict(c.api("recipes", doc), servings=1)
        result = c.api(
            "display/preview", dict(target_id=w.tid, items=[item], pages=["overview", "details"])
        )
        assert result["can_save"] or result["issues"]
        log("extra", kind=label, ok=result["can_save"], pages=len(result["pages"]))
    oversized = dict(
        w.fixtures["complex_tea"]["doc"],
        steps=[dict(seq=i + 1, text="核对步骤" * 250) for i in range(40)],
    )
    item = dict(c.api("recipes", oversized), servings=1)
    p = c.api(
        "display/preview",
        dict(target_id=w.targets[296, 128], items=[item], pages=["details"]),
        expect=422,
    )
    assert p["code"] == "plan_too_large"
    log("extra", kind="overflow", blocked=True, issue=p["code"])


def performance(w, mode):
    if mode == "stress":
        stress(w)
        return
    quick = mode == "quick"
    c = w.c
    # Cold query retained separately. Time subsequent API calls with no JSON parsing on the client.
    keyword = "/api/recipes?" + urlencode(dict(q="牛奶", limit=25))
    before = CLOCK()
    assert json.loads(c.fetch(keyword))["total"] >= 1000
    log("cold_keyword", ms=round((CLOCK() - before) * 1000, 3))
    assert c.api("recipes/1")["version"] == 3
    for size in SIZES:
        w.single(size, 0)
    idle = 1 if quick else 300
    settle = 1 if quick else 60
    monitor_idle("idle", idle, settle)
    reader = Reader(w.screen)
    reader.check(w.batch, 0)
    monitor_idle("sse", idle, settle)
    # Confirm the stream actually survived the window.
    w.batch = w.publish(w.preview())
    reader.signal()
    reader.check(w.batch, 1)
    reader.close()
    runs = 3 if quick else 200
    measure("list", runs, lambda i: c.fetch("/api/recipes?limit=25"))
    measure("keyword", runs, lambda i: c.fetch(keyword))
    measure("detail", runs, lambda i: c.fetch(f"/api/recipes/{i + 1}"))
    for size in SIZES:
        # Every POST constructs a new layout and encodes a new PNG. Capture the cost of both
        # requests so this is an upper bound including the frame read and HTTP overhead.
        measure("render_%dx%d" % size, 2 if quick else 100, lambda i: w.single(size, i))
    measure("cached", runs, lambda i: c.fetch(w.frame))
    gen, pack, body, lengths = [], [], [], []
    for n in range(2 if quick else 20):
        before = CLOCK()
        ref = w.preview()
        rendered = CLOCK()
        data = c.fetch("/api/display/export", dict(preview_id=ref, output="zip"))
        elapsed = (CLOCK() - rendered) * 1000
        gen.append(round((rendered - before) * 1000, 4))
        pack.append(round(elapsed - c.read_ms, 4))
        body.append(c.read_ms)
        lengths.append(len(data))
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            assert len(z.namelist()) == 5 and z.testzip() is None
    for label, times in [("five_pages", gen), ("zip_headers", pack), ("zip_body", body)]:
        log("series", name=label, ms=times, sizes=lengths, **usage())
    examples(w)
    size = c.api("usage")["cache_bytes"]
    assert 0 < size <= 20_000_000 and c.api("cache/clear", {})["cache_bytes"] == 0
    assert c.api("display/saved/" + w.tid)["batch"] == w.batch
    log("cleared", before_bytes=size, after_bytes=0, **usage())


def stress(w):
    c = w.c
    # Use a few long but valid recipes to put pressure on ZIP export and validation.
    doc = dict(
        schema_version=1, name="Large", steps=[dict(seq=i + 1, text="茶" * 3000) for i in range(40)]
    )
    for n in range(32):
        c.api("recipes", dict(doc, name=f"Large {n}"))
    total = c.api("recipes")["total"]
    assert total == 1035
    bad = c.fetch("/api/recipes", b"x" * 1048577, expect=422)
    assert json.loads(bad)["code"] == "too_large"
    ceiling = 256 * 1024**2 + 65536
    response = c.fetch(
        "/api/restore/preview",
        b"",
        expect=422,
        extra={"Content-Type": "application/zip", "Content-Length": str(ceiling + 1)},
    )
    assert json.loads(response)["code"] == "too_large"
    c.api("recipes", dict(doc, steps=doc["steps"] * 2), expect=422)
    log("oversize", json_bytes=1048577, declared_zip_bytes=ceiling + 1, rejected=3)
    headers = {"Content-Type": "application/zip"}
    for i in range(3):
        before = CLOCK()
        archive = c.fetch("/api/backup", {})
        exported = CLOCK()
        c.fetch("/api/restore/preview", archive[:-22], expect=422, extra=headers)
        assert c.api("recipes")["total"] == total
        checked = CLOCK()
        plan = c.api("restore/preview", archive, extra=headers)
        assert plan["recipes"] == total and plan["displays"] == 1
        approved = CLOCK()
        c.api("restore", dict(preview_id=plan["preview_id"], confirm_replace=True))
        replaced = CLOCK()
        c.api("login", w.pwd)
        assert c.api("recipes")["total"] == total
        assert c.api("recipes/1035")["doc"]["steps"][-1]["text"] == "茶" * 3000
        assert c.api("display/saved/" + w.tid)["batch"] == w.batch
        assert len(list(DATA.glob("before-restore-*.zip"))) == i + 1
        log(
            "restore",
            index=i + 1,
            archive_bytes=len(archive),
            checksum=hashlib.sha256(archive).hexdigest(),
            export_ms=round(1000 * (exported - before), 3),
            verify_ms=round(1000 * (approved - checked), 3),
            replace_ms=round(1000 * (replaced - approved), 3),
            **usage(),
        )


def environment():
    def value(name):
        p = Path("/sys/fs/cgroup", name)
        return p.read_text().strip() if p.exists() else None

    cpu = value("cpu.max")
    memory = value("memory.max")
    cpu_model = next(
        (
            v.split(":")[1].strip()
            for v in Path("/proc/cpuinfo").read_text().splitlines()
            if v.startswith("model name")
        ),
        "unknown",
    )
    log(
        "environment",
        cpu_max=cpu,
        memory_max=memory,
        cgroup_processes=len((value("cgroup.procs") or "").splitlines()),
        clock_ticks=TICKS,
        cpu=cpu_model,
        kernel=platform.release(),
        arch=platform.machine(),
        python=platform.python_version(),
        sqlite=sqlite3.sqlite_version,
        **usage(),
    )


def main():
    assert os.environ.get("RI_TEST_CONTAINER") == "isolated" and not sys.flags.optimize
    mode = sys.argv[1]
    before = float(sys.argv[2])
    fixtures = json.load(sys.stdin)
    while True:
        try:
            if json.loads(API().fetch("/healthz"))["ready"]:
                break
        except OSError:
            pass
        if CLOCK() - before > 60:
            raise TimeoutError()
        time.sleep(0.025)
    stats = usage()
    log(
        "ready",
        from_start_ms=round(1000 * (CLOCK() - before), 3),
        from_pid_ms=round(1000 * (CLOCK() - stats["start"] / TICKS), 3),
    )
    environment()
    w = Work(fixtures)
    stop = threading.Event()
    sampler = threading.Thread(target=sample, args=(stop,), daemon=True)
    sampler.start()
    try:
        if mode == "soak":
            soak(w, 1800)
        elif mode == "smoke":
            soak(w, 1)
        else:
            performance(w, mode)
    finally:
        stop.set()
        sampler.join()
    log("complete", **usage())


if __name__ == "__main__":
    main()
