"""M9 regression checks against an isolated authenticated library."""
import unittest

from tests import test_m3 as m3

PRE = "/api/localize/preview"
APPLY = "/api/localize/apply"
DOC = dict(schema_version=1, name="Gin and Tonic",
           ingredients=[dict(name="Gin", amount=2, unit="oz"), dict(name="Fruit mix")],
           steps=[dict(seq=1, text="Mix well.")])
RULE = dict(scope="ingredient", source="Gin", target="琴酒")


class M9(unittest.TestCase):
    setUp = m3.M3.setUp
    restart = m3.M3.restart
    client = m3.M3.client
    search = m3.M3.search

    def local(self, doc):
        return self.c.post("/api/localize", json=dict(doc=doc)).json()["doc"]

    def dictionary(self, name="琴酒", revision=0):
        result = self.c.put("/api/settings/dictionary", json=dict(revision=revision,
                            glossary=dict(schema_version=1, terms=[dict(RULE, target=name)])))
        self.assertEqual(result.status_code, 200)

    def library(self):
        refs = [self.c.post(m3.LIB, json=dict(DOC, description=str(i))).json() for i in range(2)]
        body = dict(items=refs)
        plan = self.c.post(PRE, json=body).json()
        self.assertIn("Fruit mix", plan["rows"][0]["untranslated"])
        return dict(**body, preview_id=plan["preview_id"], selected=[[1], [0]])

    def test_retranslate_legacy_and_current_while_respecting_edits(self):
        doc = self.local(DOC)
        self.dictionary()
        for row in doc["original_lines"]:
            row.pop("original_name", None)
            row.pop("adopted_name", None)
        doc["ingredients"][0]["amount"] = 42
        updated = self.local(doc)
        gin = updated["ingredients"][0]
        self.assertEqual((gin["name"], gin["amount"], gin["unit"]), ("琴酒", 42, "ml"))
        self.dictionary("杜松子酒", 1)
        self.assertEqual(self.local(updated)["ingredients"][0]["name"], "杜松子酒")
        gin["name"] = "我的原料"
        self.assertEqual(self.local(updated)["ingredients"][0]["name"], "我的原料")
        doc["original_lines"] = []
        self.assertEqual(self.local(doc)["ingredients"][0]["name"], "金酒")

    def test_selective_batch_rollback_and_replay(self):
        change = self.library()
        self.assertEqual(self.guest.post(APPLY, json=change).status_code, 401)
        self.assertEqual(self.c.post(APPLY, json=dict(change, selected=[[1], [999]])).status_code, 422)
        self.assertEqual(self.c.get(m3.LIB+"/1").json()["version"], 1)
        self.assertEqual(self.c.post(APPLY, json=change).status_code, 204)
        self.assertEqual(self.c.post(APPLY, json=change).status_code, 409)
        first, second = [self.c.get(m3.LIB+"/"+id).json()["doc"] for id in ("1", "2")]
        self.assertEqual((first["name"], first["name_en"]), (DOC["name"], None))
        self.assertEqual(first["ingredients"][0]["name"], "金酒")
        self.assertEqual(len(first["original_lines"]), 1)
        self.assertEqual(second["name"], "金汤力")
        self.assertEqual(second["ingredients"][0]["unit"], "oz")

    def test_stale_dictionary_or_recipe(self):
        body = self.library()
        self.dictionary()
        self.assertEqual(self.c.post(APPLY, json=body).status_code, 409)
        plan = self.c.post(PRE, json=dict(items=body["items"])).json()
        self.c.put(m3.LIB+"/2", json=dict(expected_version=1, doc=dict(DOC, notes="other edit")))
        self.assertEqual(self.c.post(APPLY, json=dict(body, preview_id=plan["preview_id"])).status_code, 409)
        self.assertEqual(self.c.get(m3.LIB+"/1").json()["version"], 1)

    def test_local_fuzzy_and_alias(self):
        for query, title in [("mojtio", "莫吉托"), ("珍奶", "珍珠奶茶"), ("馥芮白", "澳白"),
                             ("gnt", "金汤力"), ("莫斯科驴子", "莫斯科骡子")]:
            results = self.search(query, provider="auto", allow_web=False)["candidates"]
            self.assertEqual(results[0]["doc"]["name"], title)
        self.assertFalse(self.mock.requests)
