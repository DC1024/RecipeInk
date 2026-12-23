"""Offline M0 microbenchmark. Temporary SQLite and a fixed 1-bit CJK test card."""
import argparse
import io
import json
import math
import platform
import resource
import sqlite3
import statistics
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, __version__ as pillow

from app.db.schema import initialize_empty
from app.domain.recipe import Recipe

SIZES = [(800, 480), (480, 800), (400, 300), (300, 400), (296, 128), (128, 296)]
FONT = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
FIXTURE = Path(__file__).resolve().parents[1] / "tests/fixtures/complex_tea.json"


def populate(db, count):
    data = json.loads(FIXTURE.read_text())["doc"]
    assert len(data["ingredients"]) == 7 and len(data["steps"]) == 5
    with db:
        for i in range(1, count + 1):
            name = f"{data['name']} {i:04}"
            db.execute("INSERT INTO recipes(id,name,category,current_version) VALUES(?,?,?,3)",
                       (i, name, data["category"]))
            for version in (1, 2, 3):
                doc = Recipe.model_validate({**data, "name": name, "notes": f"V{version}"})
                db.execute("INSERT INTO recipe_versions(recipe_id,version,doc) VALUES(?,?,?)",
                           (i, version, doc.model_dump_json(exclude_defaults=True)))


def listing(db, q=None):
    sql = "SELECT id,name,category,current_version,updated_at FROM recipes "
    if q is not None:
        sql += "WHERE name LIKE ? "
    rows = db.execute(sql + "ORDER BY updated_at DESC,id DESC LIMIT 25",
                      () if q is None else (f"%{q}%",))
    return json.dumps([dict(row) for row in rows], ensure_ascii=False).encode()


def current(db, recipe_id):
    doc, = db.execute("""SELECT doc FROM recipes r JOIN recipe_versions v
                         ON r.id=v.recipe_id AND r.current_version=v.version
                         WHERE r.id=?""", (recipe_id,)).fetchone()
    return Recipe.model_validate_json(doc)


def card(doc, size, font):
    image = Image.new("L", size, 255)
    draw = ImageDraw.Draw(image)
    x, y = 6, 4
    # Fixed specimen only. Limit text explicitly, this does not test M2 pagination.
    lines = ["绘图样张", doc.name, *(f"{i.name} {i.amount}{i.unit or ''}" for i in doc.ingredients),
             *(step.text for step in doc.steps)]
    for line in lines:
        if y + font.size + 5 >= size[1]:
            break
        while line and draw.textlength(line, font=font) > size[0] - 2 * x:
            line = line[:-1]
        draw.text((x, y), line, fill=0, font=font, anchor="lt")
        y += font.size + 5
    stream = io.BytesIO()
    image.point([0] * 128 + [255] * 128, "1").save(stream, format="PNG")
    return stream.getvalue()


def measure(fn, repeats):
    durations, sizes = [], []
    for n in range(repeats):
        start = time.perf_counter_ns()
        payload = fn(n)
        durations.append((time.perf_counter_ns() - start) / 1e6)
        sizes.append(len(payload))
    return dict(n=repeats, p50_ms=round(statistics.median(durations), 3),
                p95_ms=round(sorted(durations)[math.ceil(.95 * repeats) - 1], 3),
                mean_bytes=round(statistics.mean(sizes)))


def run(font_path, index, quick):
    count, queries, frames = (30, 10, 3) if quick else (1000, 200, 100)
    result = dict(stage="M0", scope="offline_sqlite_and_fixed_card_only",
                  production_acceptance=False, quick=quick, python=platform.python_version(),
                  system=platform.system(), machine=platform.machine(), sqlite=sqlite3.sqlite_version,
                  pillow=pillow, font=Path(font_path).name, font_index=index,
                  recipes=count, versions_per_recipe=3, render={})
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "benchmark.db"
        with closing(sqlite3.connect(path)) as db:
            initialize_empty(db)
            db.row_factory = sqlite3.Row
            populate(db, count)
            result["sqlite_bytes"] = path.stat().st_size
            result["list"] = measure(lambda i: listing(db), queries)
            result["keyword"] = measure(lambda i: listing(db, f"{i % 10}"), queries)
            result["detail"] = measure(lambda i: current(db, 1 + i % count).model_dump_json().encode(), queries)
            for size in SIZES:
                start = time.perf_counter_ns()
                font = ImageFont.truetype(font_path, min(24, min(size) // 9), index=index)
                first = card(current(db, 1), size, font)
                cold = (time.perf_counter_ns() - start) / 1e6
                with Image.open(io.BytesIO(first)) as image:
                    image.load()
                    if image.size != size or image.mode != "1":
                        raise RuntimeError("expected a 1-bit PNG of the requested size")
                stats = measure(lambda i: card(current(db, 1 + i % count), size, font), frames)
                result["render"]["%dx%d" % size] = dict(first_with_font_ms=round(cold, 3), **stats)
    if sys.platform == "linux":
        result["process_peak_mib"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 2)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick", action="store_true")
    parser.add_argument("--font", default=FONT)
    parser.add_argument("--font-index", type=int, default=2)
    args = parser.parse_args()
    print(json.dumps(run(args.font, args.font_index, args.quick), indent=2))
