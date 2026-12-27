"""Exercise the M1 application through its HTTP boundary using temporary databases."""
import json
import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator

from app.api.routes import M13_OPERATIONS
from app.db.schema import initialize_empty
from app.main import create_app
from tests.test_examples import fixture

HEADERS = {"X-RecipeInk": "1"}
PASSWORD = {"password": "test-only-812"}
ROOT = "/api/recipes"


class M1(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.dbfile = self.folder / "recipeink.db"
        env = patch.dict(os.environ, {"RECIPEINK_SETUP_TOKEN": ""})
        env.start()
        self.addCleanup(env.stop)
        self.app = create_app(self.folder)
        self.guest = self.client()
        self.admin = self.client()

    def client(self, app=None):
        c = TestClient(app or self.app, headers=HEADERS)
        self.addCleanup(c.close)
        return c

    def setup_admin(self):
        token = self.folder.joinpath("setup-token")
        result = self.admin.post("/api/setup", headers={"X-Setup-Token": token.read_text().strip()},
                                 json=PASSWORD)
        self.assertEqual(result.status_code, 201, result.text)
        self.assertFalse(token.exists())
        self.assertIn("HttpOnly", result.headers["set-cookie"])
        self.assertIn("samesite=strict", result.headers["set-cookie"].lower())
        return self.admin

    def new(self, name="ice"):
        result = self.admin.post(ROOT, json=dict(schema_version=1, name=name))
        self.assertEqual(result.status_code, 201, result.text)
        return ROOT + "/" + str(result.json()["recipe_id"])

    def update(self, url, version, name):
        return self.admin.put(url, json=dict(expected_version=version, doc=dict(schema_version=1, name=name)))

    def test_first_use_and_runtime_contract(self):
        self.assertEqual(self.guest.get("/healthz").json(), {"ready": True})
        self.assertEqual(self.guest.get("/api/me").json(), {"role": "guest", "initialized": False})
        self.assertEqual(self.guest.get(ROOT).json(), {"items": [], "total": 0, "offset": 0})
        self.assertEqual(self.guest.get("/api/slots").json()["total"], 51)
        self.assertEqual(self.guest.get("/api/setup-token").status_code, 404)
        self.assertEqual(self.guest.post("/api/setup", json=PASSWORD).status_code, 403)
        client = self.setup_admin()
        self.assertEqual(client.post("/api/setup", json=PASSWORD).status_code, 409)
        spec = self.guest.get("/openapi.json").json()
        real = {(r.operation_id, r.path, list(r.methods)[0].lower()) for r in self.app.routes
                if getattr(r, "operation_id", None)}
        documented = {(op["operationId"], path, method) for path, methods in spec["paths"].items()
                      for method, op in methods.items()}
        self.assertEqual(real, documented)
        self.assertIn("/api/search", spec["paths"])
        self.assertIn("/api/backup", spec["paths"])
        self.assertEqual({op[0] for op in real}, M13_OPERATIONS)
        for path, response in [(ROOT, client.get(ROOT)), ("/api/slots", client.get("/api/slots")),
                               ("/api/tags", client.get("/api/tags"))]:
            schema = spec["paths"][path]["get"]["responses"]["200"]["content"]["application/json"]["schema"]
            Draft202012Validator({**schema, "components": spec["components"]}).validate(response.json())

    def test_admin_boundaries(self):
        self.setup_admin()
        u = self.new()
        g = self.guest
        for method, url, data in [
            ("POST", ROOT, dict(name="abc", schema_version=1)), ("PUT", u, {}),
            ("GET", u + "/preferences", None), ("GET", u + "/versions", None),
            ("GET", u + "/versions/1/export", None), ("GET", u + "/delete-impact", None),
            ("GET", "/api/settings/history", None), ("GET", "/api/usage", None),
            ("POST", "/api/history/preview", dict(scope="all", keep=1)),
            ("POST", ROOT + "/import", g.get(u + "/export").json()),
        ]:
            with self.subTest(url=url):
                self.assertEqual(g.request(method, url, json=data).status_code, 401)
        self.assertEqual(g.get(ROOT + "?favorite=true").status_code, 403)
        self.assertEqual(g.get(u).status_code, 200)
        self.assertEqual(g.get(u + "/export").status_code, 200)
        self.assertEqual(self.admin.post(ROOT, json=dict(name="xx", schema_version=1),
                                        headers={"Origin": "http://other.local"}).status_code, 403)
        self.assertEqual(g.get(ROOT).json()["total"], 1)

    def test_password_rotation_and_logout(self):
        c = self.setup_admin()
        self.assertEqual(self.guest.post("/api/login", json=PASSWORD).status_code, 200)
        self.assertEqual(c.put("/api/settings/password", json={
            "current": PASSWORD["password"], "new": "another pass"}).status_code, 204)
        for x in (self.guest, c):
            self.assertEqual(x.get("/api/me").json()["role"], "guest")
        self.assertEqual(c.post("/api/login", json=PASSWORD).status_code, 401)
        self.assertEqual(c.post("/api/login", json={"password": "another pass"}).status_code, 200)
        original = c.cookies["ri_session"]
        self.assertEqual(c.post("/api/logout").status_code, 204)
        c.cookies.set("ri_session", original)
        self.assertEqual(c.get("/api/me").json()["role"], "guest")

    def test_limited_attempts_and_sanitized_validation(self):
        for _ in range(6):
            self.assertEqual(self.guest.post("/api/login", json=PASSWORD).status_code, 401)
        self.assertEqual(self.guest.post("/api/login", json=PASSWORD).status_code, 429)
        resp = self.guest.post("/api/login", json={"password": "SECRET" * 60})
        self.assertEqual(resp.status_code, 422)
        self.assertNotIn("SECRET", resp.text)

    def test_samples_search_and_private_fields(self):
        c = self.setup_admin()
        for key in ("godfather", "iced_pour", "complex_tea", "missing"):
            resp = c.post(ROOT, json=fixture(key)["doc"])
            self.assertEqual(resp.status_code, 201, resp.text)
        u = ROOT + "/1"
        pref = {"favorite": True, "stars": 5, "private_notes": "private-string"}
        self.assertEqual(c.put(u + "/preferences", json=pref).status_code, 204)
        self.assertEqual(c.get(u + "/preferences").json(), pref)
        for query, count in [("tag=stir", 1), ("category=coffee", 1), ("q=威士忌", 1),
                             ("q=godfather", 1), ("origin=manual", 4), ("favorite=true", 1),
                             ("q=private-string", 0), ("q=%25", 0), ("favorite=false", 3)]:
            with self.subTest(query=query):
                self.assertEqual(c.get(ROOT + "?" + query).json()["total"], count)
        self.assertEqual(len(c.get(ROOT + "?offset=1&limit=2").json()["items"]), 2)
        self.assertEqual(c.get(u).json()["version"], 1)
        for url in (ROOT, u, u + "/export"):
            response = self.guest.get(url)
            for forbidden in ["private-string", "stars", "private_notes", "favorite", "credential_hash"]:
                self.assertNotIn(forbidden, response.text)
        self.assertIs(self.guest.get(ROOT + "/4").json()["doc"]["params"][1]["value"], False)

    def test_updates_concurrency_restore_and_copy(self):
        c = self.setup_admin()
        u = self.new()
        self.assertEqual(self.update(u, 1, "ice").json()["version"], 1)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda name: self.update(u, 1, name), ("two", "another")))
        self.assertEqual(sorted(r.status_code for r in results), [200, 409])
        self.assertEqual(self.update(u, 2, "three").json()["version"], 3)
        restored = c.post(u + "/versions/1/restore", json={"expected_version": 3})
        self.assertEqual(restored.json()["version"], 4)
        self.assertEqual(c.get(u).json()["doc"]["name"], "ice")
        history = c.get(u + "/versions").json()
        self.assertEqual([r["version"] for r in history["items"]], [4, 3, 2])
        self.assertEqual(history["items"][0]["restored_from"], 1)
        self.assertEqual(self.update(u, 1, "stale").status_code, 409)
        self.assertEqual(c.post(u + "/copy", json={"version": 3, "name": "copy"}).json(),
                         {"recipe_id": 2, "version": 1})
        self.assertEqual(c.get(u + "/versions/1").status_code, 404)

    def test_impact_bound_to_actor_and_versions(self):
        c = self.setup_admin()
        u = self.new()
        self.update(u, 1, "two")
        plan = {"scope": "one", "keep": 1, "recipe_id": 1}
        preview = "/api/history/preview"
        cleanup = "/api/history/cleanup"
        impact = c.post(preview, json=plan).json()
        self.assertEqual(impact["versions_removed"], 1)
        confirm = {**plan, "preview_id": impact["preview_id"]}
        self.guest.post("/api/login", json=PASSWORD)
        self.assertEqual(self.guest.post(cleanup, json=confirm).status_code, 409)
        self.update(u, 2, "three")
        self.assertEqual(c.post(cleanup, json=confirm).status_code, 409)
        confirm["preview_id"] = c.post(preview, json=plan).json()["preview_id"]
        self.assertEqual(c.post(cleanup, json=confirm).status_code, 204)
        self.assertEqual(c.post(cleanup, json=confirm).status_code, 409)
        self.assertEqual(c.get("/api/settings/history").json()["keep"], 3)
        self.assertEqual(c.get(u + "/versions").json()["total"], 1)
        self.assertEqual(self.update(u, 3, "four").json()["version"], 4)

    def test_lower_limit_and_reopen(self):
        c = self.setup_admin()
        for i in range(2):
            self.update(self.new(), 1, "changed")
        url = "/api/settings/history"
        self.assertEqual(c.put(url, json={"keep": 1}).status_code, 409)
        scope = {"scope": "all", "keep": 1, "purpose": "change_limit"}
        impact = c.post("/api/history/preview", json=scope).json()
        self.assertEqual(impact["recipes_affected"], 2)
        self.assertEqual(c.put(url, json=dict(keep=1, preview_id=impact["preview_id"])).status_code, 204)
        reopened = self.client(create_app(self.folder))
        self.assertEqual(reopened.post("/api/login", json=PASSWORD).status_code, 200)
        self.assertEqual(reopened.get(url).json(), {"keep": 1})
        self.assertEqual(reopened.get("/api/usage").json()["old_versions"], 0)
        self.assertEqual(reopened.get(ROOT + "/1").json()["doc"]["name"], "changed")

    def test_custom_dictionary_share_and_atomic_invalid_import(self):
        c = self.setup_admin()
        slot = dict(key="leaf_grade", group="custom", zh="等级", en="Grade", priority=2,
                    kind="text", render_style="line", scale_mode="manual")
        pkg = dict(schema_version=1, definitions=[slot],
                   doc=dict(schema_version=1, name="茶", params=[dict(key="leaf_grade", value="A")]))
        bad = json.loads(json.dumps(pkg))
        bad["doc"]["params"].append({"key": "undefined_key", "value": "x"})
        self.assertEqual(c.post(ROOT + "/import", json=bad).status_code, 422)
        self.assertEqual(c.get("/api/slots").json()["total"], 51)
        self.assertEqual(c.post(ROOT + "/import", json=pkg).status_code, 201)
        data = self.guest.get(ROOT + "/1/export").json()
        self.assertEqual(data["definitions"][0]["key"], "leaf_grade")
        self.assertEqual(data["doc"]["source"]["origin"], "import")
        self.assertEqual(c.post(ROOT + "/import", json=data).json()["recipe_id"], 2)
        data["definitions"][0]["zh"] = "改过的等级"
        self.assertEqual(c.post(ROOT + "/import", json=data).status_code, 409)
        self.assertEqual(c.get(ROOT).json()["total"], 2)

    def test_confirmed_deletion_and_restart(self):
        c = self.setup_admin()
        u = self.new()
        ticket = c.get(u + "/delete-impact").json()["preview_id"]
        self.update(u, 1, "edited")
        self.assertEqual(c.delete(u, params=dict(expected_version=2, preview_id=ticket)).status_code, 409)
        ticket = c.get(u + "/delete-impact").json()["preview_id"]
        self.assertEqual(c.delete(u, params=dict(expected_version=2, preview_id=ticket)).status_code, 204)
        self.assertEqual(c.get(u).status_code, 404)
        self.assertEqual(self.client(create_app(self.folder)).get(ROOT).json()["total"], 0)


class Upgrade(unittest.TestCase):
    def test_v1_migration_preserves_data_and_is_repeatable(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "recipeink.db"
            with closing(sqlite3.connect(path)) as db:
                initialize_empty(db)
                with db:
                    db.execute("INSERT INTO recipes(id,name,current_version) VALUES(1,'original',1)")
                    db.execute("""INSERT INTO recipe_versions(recipe_id,version,doc)
                        VALUES(1,1,'{"name":"original","schema_version":1}')""")
            create_app(Path(d))
            create_app(Path(d))
            backups = list(path.parent.glob("recipeink.v1-*.db"))
            self.assertEqual(len(backups), 1)
            for filename, rev in [(path, 6), (backups[0], 1)]:
                with closing(sqlite3.connect(filename)) as db:
                    self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], rev)
                    self.assertEqual(db.execute("SELECT name FROM recipes").fetchone()[0], "original")

    def test_unknown_revision_refused(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "recipeink.db"
            with closing(sqlite3.connect(path)) as db:
                db.execute("PRAGMA user_version=99")
            with self.assertRaises(RuntimeError):
                create_app(d)
