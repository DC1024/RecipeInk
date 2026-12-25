"""Portable resources, offline lookup, administrative boundaries and archive continuity."""
import hashlib
import io
import json
import sqlite3
import unittest
import zipfile
from contextlib import closing
from pathlib import Path

from tests import test_m3 as m3, test_m4 as m4

D = "/api/settings/dictionary"
P = "/api/packs"
T = dict(scope="ingredient", source="Soda Base", target="气泡原液", measure="liquid")
DOC = dict(schema_version=1, name="Blue Tea", category="tea",
           ingredients=[dict(name="Soda Base", amount="1 1/2", unit="oz", prep="Chilled"),
                        dict(name="Gin", amount=1, unit="oz"), dict(name="Unknown")],
           steps=[dict(seq=1, text="Mix well."), dict(seq=2, text="Mix well and serve.")])
PACK = dict(schema_version=1, format="RecipeInk.pack", pack_id="blue", version=1, name="蓝色茶饮",
            recipes=[dict(doc=DOC, aliases=["蓝茶"])])
TERMS = [T, dict(scope="drink", source="blue tea", target="蝶豆茶"),
         dict(scope="ingredient", source="gin", target="琴酒", measure="keep"),
         dict(scope="phrase", source="mix well", target="搅匀"),
         dict(scope="term", source="chilled", target="冰镇")]


class Workflow(unittest.TestCase):
    setUp = m3.M3.setUp
    restart = m3.M3.restart
    client = m3.M3.client
    search = m3.M3.search
    configure = m3.M3.configure
    archive = m4.Workflows.archive
    verify = m4.Workflows.verify
    apply = m4.Workflows.apply

    def save(self, terms=TERMS, revision=0):
        result = self.c.put(D, json=dict(revision=revision, glossary=dict(schema_version=1, terms=terms)))
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()

    def install(self, pack=PACK, revision=None):
        resp = self.c.post(P, json=dict(pack=pack, expected_revision=revision))
        self.assertEqual(resp.status_code, 204, resp.text)

    def test_dictionary_exact_overrides_merge_concurrency_and_disable(self):
        state = self.save()
        data = self.c.post("/api/localize", json={"doc": DOC}).json()
        doc = data["doc"]
        self.assertEqual(doc["name"], "蝶豆茶")
        first, gin, unknown = doc["ingredients"]
        self.assertEqual((first["amount"], first["unit"], first["prep"]), ("45", "ml", "冰镇"))
        self.assertEqual((gin["name"], gin["unit"]), ("琴酒", "oz"))
        self.assertIsNone(unknown["amount"])
        self.assertEqual([s["text"] for s in doc["steps"]], ["搅匀", "Mix well and serve."])
        self.assertTrue(doc["original_lines"])
        options = dict(translate=False, metric=True)
        row = self.c.post("/api/localize", json=dict(doc=DOC, options=options)).json()["doc"]["ingredients"][0]
        self.assertEqual((row["name"], row["unit"]), ("Soda Base", "ml"))
        alt = dict(T, source="ＳＯＤＡ   base.", enabled=False)
        preview = self.c.post(D + "/preview", json=dict(schema_version=1, terms=[alt])).json()
        self.assertEqual(preview.pop("replaced"), [state["glossary"]["terms"][0]])
        self.assertEqual(self.c.get(D).json(), state)
        self.assertEqual(self.c.put(D, json=preview).status_code, 200)
        self.assertEqual(self.c.put(D, json=state).status_code, 409)
        for terms in [[T, alt], [dict(T, scope="drink")], [dict(T, enabled="false")], [dict(T, target=" ")]]:
            self.assertEqual(self.c.post(D + "/preview", json=dict(schema_version=1, terms=terms)).status_code, 422)
        row = self.c.post("/api/localize", json=dict(doc=DOC)).json()["doc"]["ingredients"][0]
        self.assertEqual((row["name"], row["unit"]), ("Soda Base", "oz"))
        self.assertFalse(self.mock.requests)

    def test_offline_aliases_restart_enable_upgrade_and_detached_capture(self):
        self.configure()
        self.save()
        self.install()
        self.restart()
        self.assertEqual(self.c.get(m3.LIB).json()["total"], 0)
        for keyword in ("蝶豆茶", "蓝茶", "Blue Tea", "气泡原液"):
            item, = self.search(keyword, provider="pack", pack_id="blue", localization={})["candidates"]
            self.assertEqual(item["doc"]["name"], "蝶豆茶")
            self.assertEqual(item["original_doc"]["name"], DOC["name"])
        self.assertTrue(self.search("蓝茶", provider="auto", allow_web=False)["candidates"])
        self.assertFalse(self.search("蓝茶", provider="house")["candidates"])
        self.assertFalse(self.search("蓝茶", provider="pack", pack_id="missing")["candidates"])
        self.assertEqual(self.c.post(m3.LOOKUP, json=dict(query="蓝茶", provider="auto", pack_id="blue")).status_code, 422)
        item["doc"]["source"] = dict(origin="llm")
        body = dict(request_id="one", candidate_id=item["candidate_id"], doc=item["doc"])
        self.assertEqual(self.c.post(m3.CAPTURE, json=body).status_code, 201)
        self.assertEqual(self.c.get(P + "/blue").json(), PACK)
        self.assertEqual(self.c.post(P, json=dict(pack=PACK)).status_code, 409)
        v2 = dict(PACK, version=2)
        prev = self.c.post(P + "/preview", json=v2).json()
        self.assertEqual(prev["previous_version"], 1)
        toggle = dict(expected_revision=prev["expected_revision"], enabled=False)
        self.assertEqual(self.c.put(P + "/blue", json=toggle).status_code, 204)
        self.assertFalse(self.search("蓝茶", provider="pack")["candidates"])
        self.assertEqual(self.c.post(P, json=dict(pack=v2, expected_revision=toggle["expected_revision"])).status_code, 409)
        self.install(v2, self.c.get(P).json()["items"][0]["revision"])
        current = self.c.get(P).json()["items"][0]
        self.assertFalse(current["enabled"])
        self.assertEqual(current["version"], 2)
        self.assertEqual(self.c.request("DELETE", P + "/blue", json=dict(expected_revision=current["revision"])).status_code, 204)
        self.assertFalse(self.c.get(P).json()["items"])
        self.assertEqual(self.c.get(m3.LIB + "?origin=pack").json()["total"], 1)
        saved = self.c.get(m3.LIB + "/1").json()["doc"]
        self.assertEqual(saved["source"]["pack_version"], 1)
        self.assertEqual(saved["name"], "蝶豆茶")
        self.assertFalse(self.mock.requests)

    def test_permissions_build_redaction_validation_and_limits(self):
        for method, path, value in [("GET", D, None), ("GET", P, None), ("GET", P + "/blue", None),
                                    ("POST", P + "/preview", PACK), ("POST", P, dict(pack=PACK)),
                                    ("POST", D + "/preview", dict(schema_version=1, terms=[]))]:
            self.assertEqual(self.guest.request(method, path, json=value).status_code, 401)
        invalid = [dict(category="bad"), dict(params=[dict(key="local_custom")]),
                   dict(components=[dict(name="tea", recipe_id=42)]), dict(source=dict(origin="manual")),
                   dict(ingredients=[], steps=[]), dict(instructions=["unknown"])]
        for changes in invalid:
            pack = dict(PACK, recipes=[*PACK["recipes"], dict(doc={**DOC, **changes})])
            self.assertEqual(self.c.post(P, json=dict(pack=pack)).status_code, 422)
        self.assertFalse(self.c.get(P).json()["items"])
        doc = dict(DOC, notes="public", original_lines=[dict(path="name", before="previous", after="now")])
        ref = self.c.post(m3.LIB, json=doc).json()
        request = dict(items=[ref], pack_id="mine", name="Mine", version=1)
        built = self.c.post(P + "/build", json=request).json()
        self.assertEqual(built["recipes"], [dict(doc=dict(DOC, notes="public"))])
        self.install(built)
        self.assertEqual(self.c.post(P + "/build", json=dict(request, items=[dict(ref, version=2)])).status_code, 409)
        self.assertEqual(self.c.post(P + "/preview", json=dict(PACK, recipes=PACK["recipes"] * 101)).status_code, 422)
        large = [dict(doc=dict(DOC, name=str(i), notes="茶" * 4000)) for i in range(50)]
        self.assertEqual(self.c.post(P + "/preview", json=dict(PACK, recipes=large)).status_code, 422)
        for i in range(19):
            self.install(dict(PACK, pack_id=f"pack_{i}"))
        self.assertEqual(self.c.post(P + "/preview", json=PACK).json()["code"], "pack_capacity")

    def test_samples_and_full_restore(self):
        self.save()
        for kind in ("coffee", "tea", "cocktail"):
            pack = json.loads(Path("app/web/packs", kind + ".json").read_text())
            self.install(pack)
            for item in pack["recipes"]:
                hit, = self.search(item["doc"]["name"], provider="pack", category=kind)["candidates"]
                self.assertEqual(hit["doc"]["name"], item["doc"]["name"])
        self.assertFalse(self.mock.requests)
        archive = self.archive()
        self.save([], 1)
        self.install()
        plan = self.verify(archive).json()
        self.assertEqual((plan["terms"], plan["current_terms"], plan["packs"], plan["current_packs"]), (5, 0, 3, 4))
        self.assertEqual(self.apply(plan).status_code, 204)
        self.restart()
        self.assertEqual(len(self.c.get(D).json()["glossary"]["terms"]), 5)
        self.assertEqual(len(self.c.get(P).json()["items"]), 3)

    def test_revision_five_upgrade_and_restore(self):
        self.c.post(m3.LIB, json=DOC)
        # Reproduce the additive migration's predecessor and its standalone M7 archive.
        with zipfile.ZipFile(io.BytesIO(self.archive())) as src:
            index = json.loads(src.read("manifest.json"))
            staged = self.root / "v5.db"
            staged.write_bytes(src.read("recipeink.db"))
        for path in (staged, self.path):
            with closing(sqlite3.connect(path)) as db:
                db.executescript("""DROP TABLE custom_dictionary; DROP TABLE offline_packs;
                                  DELETE FROM schema_migrations WHERE revision=6; PRAGMA user_version=5;""")
        self.restart()
        self.assertEqual(len(list(self.data.glob("recipeink.v5-*.db"))), 1)
        self.assertEqual(self.c.get(m3.LIB).json()["items"][0]["name"], DOC["name"])
        self.install()
        self.save()
        raw = staged.read_bytes()
        index["revision"] = 5
        index["files"][0].update(size=len(raw), sha256=hashlib.sha256(raw).hexdigest())
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as dest:
            dest.writestr("manifest.json", json.dumps(index))
            dest.writestr("recipeink.db", raw)
        plan = self.verify(out.getvalue()).json()
        self.assertEqual((plan["terms"], plan["packs"]), (0, 0))
        self.assertEqual(self.apply(plan).status_code, 204)
        self.restart()
        self.assertFalse(self.c.get(P).json()["items"])
        self.assertFalse(self.c.get(D).json()["glossary"]["terms"])
        self.assertEqual(self.c.get(m3.LIB).json()["total"], 1)
