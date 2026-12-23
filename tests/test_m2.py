"""M2 integration tests use real fonts, transactions and HTTP responses."""
import base64
import io
import sqlite3
import unittest
import zipfile
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor

import zxingcpp
from PIL import Image
from app.main import create_app
from tests import test_m1 as m1
from tests.test_examples import fixture

D = "/api/display/"
T = "/api/devices"
C = "/api/collections"
R = "/api/recipes"
PAGES = ["overview", "prep", "details"]


class Display(unittest.TestCase):
    client = m1.M1.client

    def setUp(self):
        m1.M1.setUp(self)
        self.c = m1.M1.setup_admin(self)
        self.docs = fixture("party")["docs"]
        self.items = [self.add(doc, 2 if i == 0 else 1) for i, doc in enumerate(self.docs)]
        self.tid = self.device()["id"]

    def post(self, url, body=None):
        res = self.c.post(url, json=body)
        self.assertTrue(res.is_success, (url, res.text[:300]))
        return res.json() if res.content else None

    def add(self, doc, servings=1):
        return dict(self.post(R, doc), servings=servings)

    def device(self, w=800, h=480, file=False, **kw):
        profile = dict(native_width=w, native_height=h, transport="file" if file else "browser",
                       formats=["png_bw"] if file else ["html"], input="none" if file else "touch")
        return self.post(T, dict(name="Kitchen", profile={**profile, **kw}))

    def plan(self, **kw):
        return dict(dict(items=self.items, target_id=self.tid, pages=PAGES), **kw)

    def preview(self, **kw):
        return self.post(D+"preview", self.plan(**kw))

    def publish(self, preview, **kw):
        return self.post(D+"current", self.plan(preview_id=preview["preview_id"], **kw))

    def screen(self):
        token = self.post(T+"/"+self.tid+"/screen-token")["token"]
        return self.guest.get("/api/screen/"+token).json()

    def test_party_sizes_and_exports(self):
        for w, h in ((800, 480), (480, 800), (400, 300), (300, 400), (296, 128), (128, 296)):
            tid = self.device(w, h)["id"]
            preview = self.preview(target_id=tid)
            self.assertTrue(preview["can_save"], (w, preview["notices"]))
            self.assertIn("苏格兰威士忌  70 ml", preview["prep"])
            self.assertIn("冰块  80 g", preview["prep"])
            self.assertIn("另有 2 种饮品冰量未填", preview["prep"])
            if w == 800:
                self.assertEqual(len(preview["pages"]), 5)
                self.assertEqual(preview["pages"][0]["item_positions"], [1, 2, 3])
            ref = preview["preview_id"]
            res = self.c.post(D+"export", json=dict(preview_id=ref, output="zip"))
            with zipfile.ZipFile(io.BytesIO(res.content)) as bundle:
                self.assertEqual(len(bundle.namelist()), len(preview["pages"]))
                for i, name in enumerate(bundle.namelist(), 1):
                    self.assertEqual(name, f"recipeink-{i:03}.png")
                    data = bundle.read(name)
                    self.assertEqual(data, self.c.get(D+f"preview/{ref}/frame?page={i}").content)
                    with Image.open(io.BytesIO(data)) as image:
                        self.assertEqual((image.mode, image.size), ("1", (w, h)))
                        image.verify()
            self.assertEqual(self.c.get(D+"saved/"+tid).status_code, 204)

    def test_native_rotation_and_single_reachable_page(self):
        for angle, by in [(0, "server"), (90, "server"), (180, "server"), (270, "server"), (90, "device")]:
            tid = self.device(file=True, mount_clockwise=angle, rotation_by=by)["id"]
            preview = self.preview(target_id=tid)
            self.assertFalse(preview["can_save"])
            self.assertEqual(preview["issues"][0]["code"], "choose_page")
            r = self.c.post(D+"current", json=self.plan(target_id=tid, preview_id=preview["preview_id"]))
            self.assertEqual(r.status_code, 409)
            single = self.preview(target_id=tid, selected_page=2)
            self.assertEqual((len(single["pages"]), single["pages"][0]["kind"]), (1, "prep"))
            self.assertEqual(single["original_page_count"], len(preview["pages"]))
            batch = self.publish(single, target_id=tid, selected_page=2)
            self.assertEqual(batch["next_action"], "download")
            payload = dict(target_id=tid, batch=batch["batch"], output="png", page=1)
            def picture(orientation):
                result = self.c.post(D+"saved/export", json=dict(payload, orientation=orientation))
                return Image.open(io.BytesIO(result.content))
            reading, output = picture("reading"), picture("device")
            self.assertEqual(reading.size, (480, 800) if angle % 180 else (800, 480))
            expected = reading.rotate(angle, expand=True) if by == "server" else reading
            self.assertEqual((output.size, output.tobytes()), (expected.size, expected.tobytes()))

    def test_token_scope_mode_and_qr(self):
        route = T+"/"+self.tid
        grant = self.post(route+"/screen-token")
        image = Image.open(io.BytesIO(base64.b64decode(grant["qr_png"])))
        self.assertEqual(zxingcpp.read_barcode(image.convert("L")).text, grant["url"])
        url = "/api/screen/"+grant["token"]
        self.assertEqual(self.guest.get(url).status_code, 204)
        self.assertEqual(self.guest.get(grant["url"]).status_code, 200)
        self.assertEqual(self.guest.get(url+"/events-bad").status_code, 404)
        self.assertEqual(self.guest.get("/api/screen/wrong/events").status_code, 401)
        self.assertEqual(self.guest.post(D+"preview", json=self.plan()).status_code, 401)
        self.assertEqual(self.guest.get(T).status_code, 401)
        self.c.put(R+"/1/preferences", json=dict(private_notes="SECRET"))
        preview = self.preview(start_page=2)
        batch = self.publish(preview, start_page=2)["batch"]
        self.post(D+"mode", dict(batch=batch, target_id=self.tid, auto_advance_seconds=10))
        data = self.guest.get(url)
        self.assertNotIn("SECRET", data.text)
        self.assertNotIn("source", data.text)
        page = data.json()
        self.assertEqual((page["batch"], page["start_page"], page["auto_advance_seconds"]), (batch, 2, 10))
        self.assertEqual(len(page["pages"]), 5)
        with closing(sqlite3.connect(self.dbfile)) as db:
            self.assertNotIn(grant["token"], repr(db.execute("SELECT * FROM devices").fetchone()))
        second = self.post(route+"/screen-token")
        self.assertEqual(self.guest.get(url).status_code, 401)
        self.post(route+"/revoke", dict(scope="screen"))
        self.assertEqual(self.guest.get(second["url"]).status_code, 401)

    def test_preview_confirm_race_and_rollback(self):
        preview = self.preview()
        body = self.plan(preview_id=preview["preview_id"])
        other = self.client()
        other.post("/api/login", json=m1.PASSWORD)
        self.assertEqual(other.post(D+"current", json=body).status_code, 409)
        self.assertEqual(self.c.post(D+"current", json=dict(body, start_page=2)).status_code, 409)
        with ThreadPoolExecutor(2) as pool:
            codes = list(pool.map(lambda _: self.c.post(D+"current", json=body).status_code, range(2)))
        self.assertEqual(sorted(codes), [201, 409])
        saved = self.c.get(D+"saved/"+self.tid).json()
        old = self.preview()
        target = self.c.get(T).json()["items"][0]
        self.assertEqual(self.c.put(T+"/"+self.tid, json=dict(name="revised", expected_revision=1,
                         profile=dict(target["profile"], mount_clockwise=90))).status_code, 200)
        self.assertEqual(self.c.post(D+"current", json=self.plan(preview_id=old["preview_id"])).status_code, 409)
        self.assertEqual(self.c.get(D+"saved/"+self.tid).json(), saved)
        self.assertEqual(self.c.delete(T+"/"+self.tid+"?expected_revision=1").status_code, 409)
        self.assertEqual(self.c.get(D+"saved/"+self.tid).json(), saved)
        self.assertEqual(self.c.delete(T+"/"+self.tid+"?expected_revision=2").status_code, 204)

    def test_pruned_version_restart_and_old_draft(self):
        for i in range(1, 3):
            res = self.c.put(R+"/1", json=dict(doc=dict(self.docs[0], name=f"V{i+1}"), expected_version=i))
            self.assertTrue(res.is_success)
        self.items[0]["version"] = 2
        batch = self.publish(self.preview())["batch"]
        old = self.preview()
        payload = dict(target_id=self.tid, batch=batch, output="zip")
        original = self.c.post(D+"saved/export", json=payload).content
        with zipfile.ZipFile(io.BytesIO(original)) as z:
            original_pages = [z.read(n) for n in z.namelist()]
        scope = dict(scope="one", recipe_id=1, keep=1)
        ticket = self.post("/api/history/preview", scope)
        self.post("/api/history/cleanup", dict(scope, preview_id=ticket["preview_id"]))
        self.assertEqual(self.c.get(R+"/1/versions/2").status_code, 404)
        self.assertEqual(self.c.post(D+"current", json=self.plan(preview_id=old["preview_id"])).status_code, 409)
        self.c = self.client(create_app(self.folder))
        self.c.post("/api/login", json=m1.PASSWORD)
        self.assertIn("V2  ×2", self.screen()["pages"][0]["lines"])
        with zipfile.ZipFile(io.BytesIO(self.c.post(D+"saved/export", json=payload).content)) as z:
            self.assertEqual(original_pages, [z.read(n) for n in z.namelist()])

    def test_collection_revisions_and_random_without_publish(self):
        body = dict(name="周末", items=[dict(recipe_id=i, servings=i, seen_version=1) for i in (2, 1)],
                    options=dict(pages=["prep", "overview"], layout="primary", primary_position=2))
        group = self.post(C, body)
        self.assertEqual(self.c.get(C).json()["items"][0], group)
        self.assertEqual(self.c.get(C+"/1").json(), group)
        change = dict(body, name="Friday", expected_revision=1)
        self.assertEqual(self.c.put(C+"/1", json=change).json()["revision"], 2)
        self.assertEqual(self.c.put(C+"/1", json=change).status_code, 409)
        self.assertEqual(self.c.delete(C+"/1?expected_revision=2").status_code, 204)
        result = self.post(D+"random", dict(target_id=self.tid, count=2, category="cocktail", options={}))
        self.assertEqual({i["recipe_id"] for i in result["plan"]["items"]}, {1, 2})
        self.assertEqual(self.c.get(D+"saved/"+self.tid).status_code, 204)

    def test_pours_and_limits(self):
        self.items = [self.add(fixture("iced_pour")["doc"], 2)]
        preview = self.preview()
        self.assertEqual(preview["pages"][0]["layout"], "timeline")
        self.assertEqual(preview["prep"], ["咖啡粉  30 g", "热水  300 g", "冰块  150 g"])
        self.publish(preview)
        text = " ".join(self.screen()["pages"][0]["lines"])
        for value in ("累计 30 g", "累计 90 g", "累计 150 g", "分次制作"):
            self.assertIn(value, text)
        self.items = [self.add(fixture("complex_tea")["doc"])]
        tid = self.device(296, 128)["id"]
        full = self.preview(target_id=tid)
        self.assertGreater(len(full["pages"]), 1)
        brief = self.preview(target_id=tid, acknowledge_summary=True)
        self.assertTrue(brief["pages"][0]["omitted"])
        self.publish(brief, target_id=tid, acknowledge_summary=True)
        self.tid = tid
        self.assertIn("摘要", str(self.screen()["pages"][0]["lines"]))
        self.assertFalse(self.preview(target_id=self.device(60, 70)["id"])["can_save"])

    def test_component_graph_alias_units_and_unknown(self):
        ingredient = dict(name="牛奶", ingredient_key="milk", amount="0.05", unit="L")
        child = dict(schema_version=1, name="基底", base_servings=2, ingredients=[
            ingredient, dict(name="鲜奶", amount=20), dict(ingredient, amount=10, unit="g"),
            dict(ingredient, spec="A"), dict(ingredient, prep="热"), dict(name="糖", amount="适量")])
        cid = self.add(child)["recipe_id"]
        comp = dict(recipe_id=cid, name="基底", amount=1, unit="份")
        drink = dict(schema_version=1, name="饮品", base_servings=1, components=[comp])
        self.items = [self.add(drink, 2)]
        self.assertTrue(self.c.put("/api/ingredient-aliases", json=dict(
            alias="鲜奶", ingredient_key="milk", default_unit="ml")).is_success)
        lines = self.preview(expand_components=True)["prep"]
        self.assertEqual(lines[:4], ["牛奶  70 ml", "牛奶  10 g", "牛奶 · A  50 ml", "牛奶 · 热  50 ml"])
        self.assertIn("适量", lines[-1])
        self.assertIn("基底", self.preview()["prep"][0])
        child["components"] = [dict(comp, recipe_id=self.items[0]["recipe_id"])]
        self.assertTrue(self.c.put(R+f"/{cid}", json=dict(expected_version=1, doc=child)).is_success)
        r = self.c.post(D+"preview", json=self.plan(expand_components=True))
        self.assertEqual(r.json()["code"], "component_cycle")
        self.items = [self.add(dict(schema_version=1, name="配方", ingredients=[ingredient]), 3)]
        self.assertIn("原方份数未填", str(self.preview()["notices"]))


    def test_revision_two_backup_preserves_data(self):
        from app.db.schema import initialize_empty
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "recipeink.db"
            with closing(sqlite3.connect(path)) as db:
                initialize_empty(db)
                ddl = Path(__file__).parents[1] / "app/db/migrations/002_confirmations.sql"
                db.executescript(ddl.read_text())
                with db:
                    db.execute("INSERT INTO recipes(id,name,current_version) VALUES(1,'M1',1)")
                    db.execute("""INSERT INTO recipe_versions(recipe_id,version,doc)
                               VALUES(1,1,'{"schema_version":1,"name":"M1"}')""")
            for _ in range(2):
                client = self.client(create_app(Path(tmp)))
                self.assertEqual(client.get(R+"/1").json()["doc"]["name"], "M1")
            backups = list(path.parent.glob("recipeink.v2-*.db"))
            self.assertEqual(len(backups), 1)
            for p, rev in ((backups[0], 2), (path, 5)):
                with closing(sqlite3.connect(p)) as db:
                    self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], rev)
                    self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_calibration_margins_no_input_and_isolated_readers(self):
        tid = self.device(296, 128, mount_clockwise=90, input="none", safe_margin_px=[4, 5, 6, 7])["id"]
        path = T+"/"+tid+"/test-card"
        self.assertEqual(self.guest.get(path).status_code, 401)
        with Image.open(io.BytesIO(self.c.get(path).content)) as card:
            self.assertEqual(card.size, (296, 128))
            self.assertEqual(card.mode, "1")
            self.assertEqual(card.rotate(-90, expand=True).crop((0, 0, 7, 296)).getextrema(), (255, 255))
        all_pages = self.preview(target_id=tid)
        self.assertFalse(all_pages["can_save"])
        first_prep = next(p["page"] for p in all_pages["pages"] if p["kind"] == "prep")
        plan = dict(target_id=tid, selected_page=first_prep)
        self.publish(self.preview(**plan), **plan)
        token = self.post(T+"/"+tid+"/screen-token")["token"]
        first = self.guest.get("/api/screen/"+token).json()
        self.assertFalse(first["interactive"])
        self.assertEqual(len(first["pages"]), 1)
        self.assertEqual(first["pages"][0]["kind"], "prep")
        self.publish(self.preview())
        second = self.screen()
        self.assertNotEqual(second["batch"], first["batch"])
        self.assertEqual(first, self.guest.get("/api/screen/"+token+"?target_id="+self.tid).json())

    def test_long_title_decimal_zero_and_grid(self):
        def doc(name):
            return dict(schema_version=1, name=name, base_servings=2, ingredients=[
                dict(name="柠檬", amount="10.25", unit="ml")],
                params=[dict(key="stir_count", value=0), dict(key="ice_count", value="")])

        self.items = [self.add(doc(f"Citrus {i}"), 2) for i in range(4)]
        full = self.preview(quantity_view="total", pages=["overview"])
        self.assertEqual(full["pages"][0]["layout"], "grid")
        self.publish(full, quantity_view="total", pages=["overview"])
        text = str(self.screen()["pages"][0]["lines"])
        self.assertIn("10.25 ml", text)
        self.assertIn("0 次", text)
        self.assertNotIn("冰块数量", text)
        self.assertIn("合计", self.screen()["pages"][0]["title"])
        self.items = [self.add(doc("柠檬水" * 56))]
        small = self.preview(target_id=self.device(296, 128)["id"])
        self.assertFalse(small["can_save"])
        self.assertEqual(small["issues"][0]["code"], "cannot_fit")
        self.assertIn("柠檬水", str(small["notices"]))

    def test_alias_change_and_render_failure_preserve_previous(self):
        original = self.publish(self.preview())["batch"]
        old = self.preview()
        self.c.put("/api/ingredient-aliases", json=dict(alias="鲜奶", ingredient_key="milk"))
        self.assertEqual(self.c.post(D+"current", json=self.plan(preview_id=old["preview_id"])).status_code, 409)
        self.assertEqual(self.c.get(D+"saved/"+self.tid).json()["batch"], original)
        self.assertEqual(self.c.post(D+"preview", json=self.plan(selected_page=99)).status_code, 422)
        self.assertEqual(self.c.get(D+"saved/"+self.tid).json()["batch"], original)
        self.assertEqual(self.c.post(D+"current", json=self.plan(preview_id="missing")).status_code, 409)

