"""M10 test inside a disposable container. Uses the unchanged, checksummed M5 fixtures."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
import sqlite3
import sys
import time
from urllib.parse import urlencode

from m5_probe import API, CLOCK, DATA, Reader, SIZES, Work, environment, log, measure, soak, usage


def expand():
    # 1,003 recipes already exist. Keep the three live display inputs unchanged.
    with closing(sqlite3.connect(DATA / "recipeink.db")) as db, db:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE")
        db.execute("""WITH RECURSIVE extra(id) AS (SELECT 1004 UNION ALL SELECT id+1 FROM extra WHERE id<10000)
                   INSERT INTO recipes(id,name,category,current_version)
                   SELECT extra.id, '茶饮 '||extra.id,r.category,3 FROM extra,recipes r WHERE r.id=1""")
        db.execute("""INSERT INTO recipe_versions(recipe_id,version,doc)
                   SELECT r.id,v.version,json_set(v.doc,'$.name',r.name)
                   FROM recipes r JOIN recipe_versions v ON v.recipe_id=1 WHERE r.id>=1004
                   ORDER BY r.id,v.version""")
        assert db.execute("PRAGMA quick_check").fetchone()[0] == "ok"


def offline(w):
    terms = [dict(scope="ingredient", source=f"tea {i}", target=f"原料{i}") for i in range(500)]
    w.c.api("settings/dictionary", dict(revision=0, glossary=dict(schema_version=1, terms=terms)), "PUT")
    for i in range(20):
        rows = [dict(doc=dict(schema_version=1, name=f"果茶 {j+25*i}", category="tea", base_servings=1,
                              ingredients=[dict(name=f"tea {j+25*i}", amount=100, unit="ml")],
                              steps=[dict(seq=1, text="搅匀")])) for j in range(25)]
        pack = dict(pack_id=f"pack{i}", format="RecipeInk.pack", schema_version=1, name=f"包{i}",
                    version=1, recipes=rows)
        w.c.api("packs", dict(pack=pack))
    query = dict(query="原料499", provider="pack", allow_web=False, localization={})
    assert w.c.api("search", query)["candidates"][0]["doc"]["name"] == "果茶 499"
    measure("offline_500", 20, lambda n: w.c.fetch("/api/search", query))
    assert len(w.c.api("packs")["items"]) == 20
    log("loaded", terms=500, packs=20, offline=500, **usage())


def capacity(w):
    keyword = "/api/recipes?" + urlencode({"q": "牛奶"})
    assert json.loads(w.c.fetch(keyword))["total"] >= 1000
    for size in SIZES:
        w.single(size, 0)
    # This is a short CI sample. The longer M5 measurement windows remain available.
    time.sleep(2)
    log("idle_begin", **usage())
    for _ in range(20):
        time.sleep(1)
        log("idle_sample", **usage())
    log("idle_end", **usage())
    for n in range(3):
        measure("library", 25, lambda i: w.c.fetch(keyword))
        measure("list", 25, lambda i: w.c.fetch("/api/recipes?limit=25"))
        measure("detail", 25, lambda i: w.c.fetch(f"/api/recipes/{i+1}"))
        for size in SIZES:
            measure("png_%dx%d" % size, 6, lambda i: w.single(size, i))
    # Check three simultaneous readers, including three different orientations/sizes.
    readers = []
    try:
        for size in SIZES[:3]:
            tid = w.targets[size]
            plan = dict(w.party, target_id=tid, items=w.items[:1], selected_page=1)
            draft = w.c.api("display/preview", plan)
            assert draft["can_save"]
            batch = w.c.api("display/current", dict(plan, preview_id=draft["preview_id"]))["batch"]
            token = w.c.api(f"devices/{tid}/screen-token", {})["token"]
            readers.append((Reader(token), batch))
        def check(pair):
            reader, batch = pair
            for _ in range(8):
                assert reader.client.api(reader.path)["batch"] == batch
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(check, readers))
    finally:
        for reader, _ in readers:
            reader.close()
    log("readers", count=len(readers), **usage())
    offline(w)
    w.export(w.preview())
    expand()
    assert w.c.api("recipes")["total"] == 10000
    assert json.loads(w.c.fetch(keyword))["total"] >= 9997
    measure("keyword_10k", 5, lambda i: w.c.fetch(keyword))
    measure("list_10k", 20, lambda i: w.c.fetch("/api/recipes?limit=25"))
    assert w.c.api("cache/clear", {})["cache_bytes"] == 0
    log("complete", **usage())


def measured_soak(work, duration):
    # Preserve the M5 fixture and workload byte-for-byte. Add disk counters only to long cycles.
    import m5_probe
    original = m5_probe.log

    def record(event, **fields):
        if event in ("soak_start", "cycle", "soak_end"):
            fields["db_bytes"] = (DATA / "recipeink.db").stat().st_size
            try:
                fields["wal_bytes"] = (DATA / "recipeink.db-wal").stat().st_size
            except FileNotFoundError:
                fields["wal_bytes"] = 0
            disk = os.statvfs(DATA)
            fields["free_bytes"] = disk.f_frsize * disk.f_bavail
        original(event, **fields)

    m5_probe.log = record
    try:
        soak(work, duration)
    except Exception as error:
        original("interrupted", error_type=type(error).__name__)
        raise
    finally:
        m5_probe.log = original


def main():
    assert os.environ.get("RI_TEST_CONTAINER") == "isolated" and not sys.flags.optimize
    mode, start = sys.argv[1], float(sys.argv[2])
    fixtures = json.load(sys.stdin)
    while CLOCK()-start < 60:
        try:
            if json.loads(API().fetch("/healthz"))["ready"]:
                break
        except OSError:
            pass
        time.sleep(.025)
    else:
        raise TimeoutError()
    log("ready", from_start_ms=round(1000*(CLOCK()-start), 2))
    environment()
    work = Work(fixtures)
    if mode == "capacity":
        capacity(work)
    elif mode in ("soak24", "soak72"):
        measured_soak(work, int(mode[4:]) * 3600)
        log("complete", **usage())


if __name__ == "__main__":
    main()
