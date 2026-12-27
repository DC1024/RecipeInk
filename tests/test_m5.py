"""Release checks for query equivalence, bounded storage, and live API compatibility."""

import json
import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app.db.keywords import Keywords
from app.db.library import Library
from app.display.service import Previews
from app.errors import Problem
from tests import test_m1 as m1
from tools.benchmark import populate


class Queries(unittest.TestCase):
    client = m1.M1.client
    new = m1.M1.new
    update = m1.M1.update

    def setUp(self):
        m1.M1.setUp(self)
        self.c = m1.M1.setup_admin(self)

    def find(self, q, **params):
        r = self.c.get(m1.ROOT, params=dict(q=q, **params))
        self.assertEqual(r.status_code, 200)
        return r.json()

    def test_cached_and_sql_paths_match_including_escaped_text(self):
        doc = dict(
            schema_version=1,
            name="桂花",
            name_en="Osmanthus",
            category="tea",
            description='quoted "text"',
            steps=[dict(seq=1, title="冲泡", text="hot\nwater")],
            ingredients=[dict(name="牛奶", spec="whole", prep="预热", role="hidden-role")],
            components=[dict(name="糖浆", spec="vanilla")],
            notes="tip\\note",
            custom_slots=[dict(label="private-label", value="excluded-slot")],
        )
        self.assertTrue(self.c.post(m1.ROOT, json=doc).is_success)
        self.new("another")
        with closing(sqlite3.connect(self.dbfile)) as db:
            lib = Library(db, None)
            for q in [
                "桂花",
                "oSMANTHUS",
                '"text"',
                "hot\nwater",
                "冲泡",
                "WHOLE",
                "预热",
                "vanilla",
                "\\note",
                "牛奶",
                "糖浆",
                "missing",
                "excluded-slot",
                "hidden-role",
                "花Os",
                "花\x00Os",
                "茶",
                "%",
                "_",
            ]:
                with self.subTest(q=q):
                    expected = lib.find(0, 25, q, None, None, None, None, keywords=None)
                    seen = self.find(q)
                    self.assertEqual(seen["total"], expected["total"])
                    self.assertEqual(
                        [r["name"] for r in seen["items"]], [i.name for i in expected["items"]]
                    )
        self.assertEqual(self.find("花Os")["total"], 0)
        self.assertGreater(self.app.state.keywords.cached.cache_info().hits, 0)

    def test_newest_only_after_edits_and_pruning(self):
        path = self.new("before")
        for version, name in enumerate(["alpha", "beta", "gamma", "delta"], 1):
            self.assertEqual(self.find("before")["total"], int(version == 1))
            self.assertEqual(self.update(path, version, name).json()["version"], version + 1)
            self.assertEqual(self.find(name)["total"], 1)
        self.assertEqual(self.find("gamma")["total"], 0)
        self.assertEqual(self.c.get(path + "/versions").json()["total"], 3)
        self.assertEqual(self.find("delta", offset=1000), {"total": 1, "items": [], "offset": 1000})

    def test_cache_reset_and_reused_ids_on_restore(self):
        backup = self.c.post("/api/backup").content
        self.new("first")
        self.assertEqual(self.find("first")["total"], 1)
        self.assertEqual(self.app.state.keywords.cached.cache_info().currsize, 1)
        report = self.c.post(
            "/api/restore/preview", content=backup, headers={"Content-Type": "application/zip"}
        ).json()
        self.assertEqual(
            self.c.post(
                "/api/restore", json=dict(preview_id=report["preview_id"], confirm_replace=True)
            ).status_code,
            204,
        )
        self.assertEqual(self.app.state.keywords.cached.cache_info().currsize, 0)
        self.c.post("/api/login", json=m1.PASSWORD)
        self.assertEqual(self.new("second"), m1.ROOT + "/1")
        self.assertEqual(self.find("first")["total"], 0)
        self.assertEqual(self.find("second")["total"], 1)
        self.assertTrue(self.c.post("/api/cache/clear").is_success)
        self.assertEqual(self.app.state.keywords.cached.cache_info().currsize, 0)

    def test_limits_and_large_library_fallback(self):
        cache = self.app.state.keywords.cached
        self.assertTrue(
            self.c.post(
                m1.ROOT, json=dict(schema_version=1, name="large", notes="茶" * 1800)
            ).is_success
        )
        self.assertEqual(self.find("茶茶")["total"], 1)
        self.assertEqual(cache.cache_info().currsize, 0)
        with closing(sqlite3.connect(self.dbfile)) as db, db:
            db.execute("DELETE FROM recipes")
            db.execute("DELETE FROM recipe_versions")
            populate(db, Keywords.capacity + 1)
        hits = self.find("牛奶", tag="steep", category="tea", offset=Keywords.capacity, limit=10)
        self.assertEqual(hits["total"], Keywords.capacity + 1)
        self.assertEqual(len(hits["items"]), 1)
        self.assertEqual(cache.cache_info().currsize, 0)
        self.assertEqual(self.find("V1")["total"], 0)
        self.assertEqual(self.find("V3")["total"], Keywords.capacity + 1)

    def test_parallel_filters_are_request_local(self):
        for name in ["spring", "autumn", "spring tea", "spring water"]:
            self.new(name)
        jobs = [("spring", 3), ("autumn", 1), ("null", 0), ("tea", 1)] * 6
        with ThreadPoolExecutor(max_workers=4) as pool:
            hits = list(pool.map(lambda pair: self.find(pair[0], offset=1, limit=1), jobs))
        for (_, count), result in zip(jobs, hits):
            self.assertEqual(result["total"], count)
            self.assertEqual(len(result["items"]), int(count > 1))

    def test_only_current_rows_warm_cache(self):
        with closing(sqlite3.connect(self.dbfile)) as db:
            populate(db, 10)
        self.assertEqual(self.find("牛奶")["total"], 10)
        self.assertEqual(self.app.state.keywords.cached.cache_info().currsize, 10)
        self.assertEqual(self.find("V1")["total"], 0)

    def test_runtime_and_predecessor_api(self):
        live = self.c.get("/openapi.json").json()
        self.assertEqual(live, json.loads(Path("contracts/openapi.m13.json").read_text()))
        m11 = json.loads(Path("contracts/openapi.m11.json").read_text())
        self.assertEqual({path: live["paths"][path] for path in m11["paths"]}, m11["paths"])
        self.assertEqual(set(live["paths"]) - set(m11["paths"]),
                         {"/api/restore/cleanup", "/api/restore/cleanup/preview"})
        m7 = json.loads(Path("contracts/openapi.m7.json").read_text())
        self.assertEqual({k: live["paths"][k] for k in m7["paths"]}, m7["paths"])
        self.assertEqual(m7["paths"], json.loads(Path("contracts/openapi.m6.json").read_text())["paths"])
        self.assertEqual(live["info"]["version"], "2.1.1")
        self.assertEqual(m11["info"]["version"], "2.1.0")
        self.assertEqual(self.app.version, live["info"]["version"])
        current = json.loads(Path("contracts/openapi.m5.json").read_text())
        self.assertEqual(set(m7["paths"]) - set(current["paths"]), {"/api/localize"})
        previous = json.loads(Path("contracts/openapi.m4.json").read_text())
        self.assertEqual(current["info"]["version"], "2.0.0-m5")
        self.assertEqual(current["paths"], previous["paths"])
        self.assertEqual(current["components"], previous["components"])


class CacheLimits(unittest.TestCase):
    def test_exact_boundary_and_oversized_entry(self):
        cache = Previews()

        def make(size, actor):
            key = str(size)
            view = SimpleNamespace(preview_id=key, expires_at=datetime.now(UTC) + timedelta(minutes=1))
            return SimpleNamespace(actor=actor, size=size, preview=view)

        with patch.object(cache, "_render", side_effect=make):
            cache.generate(9000000, "user")
            cache.generate(11000000, "user")
            self.assertEqual(cache.usage(), 20000000)
            with self.assertRaises(Problem) as rejected:
                cache.generate(20000001, "user")
            self.assertEqual(rejected.exception.code, "plan_too_large")
            self.assertEqual(cache.usage(), 20000000)
            cache.get("9000000", "user")
            cache.generate(1000, "user")
            self.assertEqual(cache.usage(), 9001000)
            self.assertNotIn("11000000", cache.drafts)
            for size in range(1, 25):
                cache.generate(size, "user")
            self.assertEqual(len(cache.drafts), 16)
            self.assertEqual(cache.usage(), sum(range(9, 25)))


class ReleaseEvidence(unittest.TestCase):
    def test_budget_rejects_shared_or_unlimited_cgroup(self):
        from tools.report_m5 import quota

        env = dict(
            cpu_max="100000 100000", memory_max=str(256 * 1024**2), cgroup_processes=2, cgroup_bytes=10
        )
        meta = dict(driver="systemd")
        self.assertTrue(quota(meta, env))
        self.assertFalse(quota(dict(driver="none"), env))
        for change in (
            dict(cpu_max="400000 100000"),
            dict(memory_max="max"),
            dict(cpu_max="max 100000"),
            dict(cgroup_processes=18),
            dict(cgroup_bytes=None),
            dict(memory_max=None),
        ):
            self.assertFalse(quota(meta, dict(env, **change)))

    def test_nearest_rank_and_reject_short_windows(self):
        from tools.report_m5 import stats, window

        self.assertEqual(stats(list(range(1, 201)))["p95_ms"], 190)
        self.assertEqual(stats([3, 2, 8, 1])["p50_ms"], 2.5)
        data = [
            dict(event="settle", phase="idle", t=0),
            dict(event="idle_begin", phase="idle", t=60),
            dict(event="idle_end", phase="idle", t=359),
        ]
        with self.assertRaises(ValueError):
            window(data, "idle")
        data[-1]["t"] = 360
        with self.assertRaises(ValueError):
            window(data, "idle")

    def test_examples_are_opt_in_and_import_as_new_public_versions(self):
        client = m1.M1()
        client.setUp()
        self.addCleanup(client.doCleanups)
        c = client.setup_admin()
        self.assertEqual(c.get(m1.ROOT).json()["total"], 0)
        files = sorted(Path("examples").glob("*.json"))
        self.assertEqual(len(files), 4)
        for index, file in enumerate(files, 1):
            package = json.loads(file.read_text())
            result = c.post(m1.ROOT + "/import", json=package)
            self.assertEqual(result.json(), dict(recipe_id=index, version=1))
            public = client.guest.get(m1.ROOT + f"/{index}/export").json()
            self.assertEqual(public["doc"]["name"], package["doc"]["name"])
            self.assertEqual(public["doc"]["base_servings"], 1)
        self.assertEqual(c.get(m1.ROOT).json()["total"], 4)
