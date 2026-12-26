"""M7 search adapters and authenticated multi-source workflow. No live network."""
import json
import unittest

import httpx

from app.api.models import Search
from app.domain.catalog import builtin_catalog
from app.search.drinks import entries, matches
from app.search.community import chinese_item, howto, twobrew
from tests import test_m3 as m3

COFFEE = dict(name="boring", ingridients=dict(coffee=16, water=240, time=100, temp=92),
              steps=[dict(type="pour", amount=40, time=10), dict(type="bloom", time=25),
                     dict(type="pour", amount=200, time=65)])


def page(title):
    if title == "印度奶茶":
        return """# 印度奶茶的做法
## 必备原料和工具
- 茶
- 锅
## 计算
- 红茶 4 g
- 生姜 1 片
- 牛奶 120 ml
- 水 100 毫升
- 糖 5~8 克
## 操作
1. 红茶与生姜加水煮开。
2. 加入牛奶和糖，小火加热后滤出。
## 附加内容
非步骤信息"""
    return f"""# {title}的做法
## 必备原料和工具
- 35 毫升金酒
- 100 毫升汤力水
- 冰块
## 制作方法
加冰搅拌。
## 装饰
无
## 附加内容
[link](https://example.org/)"""


def sample(request):
    name = request.url.path.split("/")[-1]
    if name == "v_60.json":
        return httpx.Response(200, json=[COFFEE])
    return httpx.Response(200, text=page(name.removesuffix(".md")))


class Adapters(unittest.TestCase):
    def setUp(self):
        self.index = list(entries(builtin_catalog()))

    def test_house_bilingual_exact_and_limits(self):
        house = [x for x in self.index if x.doc]
        self.assertEqual(len(house), 56)
        for row in house:
            self.assertEqual(row.doc.base_servings, 1)
            self.assertTrue(row.doc.ingredients and row.doc.steps)
            self.assertTrue(all(i.unit in ("ml", "g", "片", "颗", "枝", "滴", "块", "个") or i.param_key
                                for i in row.doc.ingredients))
            self.assertEqual(matches(Search(query=row.title, provider="house"), house)[0][1], row)
        for q, expected in [("Iced latte", "冰拿铁"), ("Ｇ＆Ｔ", "金汤力"), ("米酒", None),
                            ("Matcha Latte", "冰抹茶拿铁"), ("negroni", "尼格罗尼")]:
            found = matches(Search(query=q, provider="house"), self.index)
            self.assertEqual(found[0][1].title if found else None, expected)

    def test_raw_urls_come_from_index(self):
        for row in self.index:
            if row.doc:
                continue
            url = httpx.URL(row.url(raw=True))
            self.assertEqual(url.host, "raw.githubusercontent.com")
            self.assertNotIn("..", url.path)
            self.assertFalse(url.query)
        self.assertFalse(matches(Search(query="../../secrets", provider="howtocook"), self.index))

    def test_quantity_boundaries(self):
        self.assertEqual(chinese_item("水(600cc)").unit, "ml")
        self.assertEqual(chinese_item("1/2 吧勺糖浆").amount, "1/2")
        self.assertEqual(chinese_item("1 : 1 糖浆 20 毫升").name, "1 : 1 糖浆")
        self.assertIsNone(chinese_item("16 年威士忌").amount)
        self.assertEqual(chinese_item("牛奶 5～10 克").scale_mode, "manual")
        self.assertEqual(chinese_item("牛奶 5 克（可选）").scale_mode, "manual")
        row = next(x for x in self.index if x.title == "金汤力" and not x.doc)
        doc = howto(row, page("金汤力").replace("35 毫升金酒", "35 毫升金酒 10 毫升糖浆"))
        self.assertEqual(len(doc.ingredients), 4)
        self.assertIsNone(doc.base_servings)
        self.assertEqual(len(doc.steps), 1)
        with self.assertRaises(ValueError):
            howto(row, page("其他配方"))

    def test_inconsistent_coffee_rejected(self):
        row = next(x for x in self.index if x.path == "v_60.json")
        for value in [dict(water=245), dict(time=30), dict(coffee=True), dict(temp=102)]:
            bad = dict(COFFEE, ingridients={**COFFEE["ingridients"], **value})
            with self.assertRaises(ValueError):
                twobrew(row, json.dumps([bad]), "V60")
            self.assertEqual(len(twobrew(row, json.dumps([bad, COFFEE]), "V60")), 1)


class Workflow(unittest.TestCase):
    setUp = m3.M3.setUp
    restart = m3.M3.restart
    client = m3.M3.client
    search = m3.M3.search
    configure = m3.M3.configure

    def test_auto_rank_dedupe_and_capture(self):
        self.mock.override = sample
        self.configure()
        result = self.search("金汤力", provider="auto", localization={}, description="private description")
        self.assertEqual(len(self.mock.requests), 2)
        for r in self.mock.requests:
            self.assertEqual(r.url.host, "raw.githubusercontent.com")
            self.assertNotIn("authorization", r.headers)
            self.assertFalse(r.url.query or r.content or r.headers.get("cookie"))
        first, other = result["candidates"]
        self.assertEqual(first["doc"]["source"]["origin"], "builtin")
        self.assertEqual(other["doc"]["source"]["provider"], "howtodrink")
        self.assertIn("MoYuM/HowToDrink", other["doc"]["source"]["url"])
        self.assertIsNone(other["doc"]["ingredients"][-1]["amount"])
        self.assertEqual(self.c.get(m3.LIB).json()["total"], 0)
        for i, item in enumerate([first, other], 1):
            doc = item["doc"]
            doc["source"] = dict(origin="llm")
            body = dict(request_id=f"m7_{i}", candidate_id=item["candidate_id"], doc=doc)
            resp = self.c.post(m3.CAPTURE, json=body)
            self.assertEqual(resp.status_code, 201)
            self.assertEqual(resp.json(), self.c.post(m3.CAPTURE, json=body).json())
        for origin in ("builtin", "public_api"):
            self.assertEqual(self.c.get(m3.LIB+"?origin="+origin).json()["total"], 1)

    def test_coffee_and_tea(self):
        self.mock.override = sample
        result = self.search("V60", provider="twobrew")["candidates"][0]["doc"]
        self.assertEqual(result["ingredients"][1]["unit"], "ml")
        self.assertEqual(result["ingredients"][0]["param_key"], "dose_g")
        self.assertEqual([s["start_s"] for s in result["steps"]], [0, 10, 35])
        self.assertIn("200 ml", result["steps"][2]["text"])
        tea = self.search("masala chai", provider="auto", localization={})["candidates"][0]["doc"]
        self.assertEqual(tea["category"], "tea")
        self.assertEqual(tea["source"]["provider"], "howtocook")
        self.assertEqual(tea["ingredients"][-1]["amount"], "5–8")
        self.assertNotIn("非步骤信息", str(tea))
        self.assertIsNone(tea["base_servings"])

    def test_offline_never_calls_model_or_external_provider(self):
        self.configure()
        for q in ("鸡尾酒", "Matcha latte", "V60", "冰拿铁", "龙井", "热可可", "金汤力"):
            result = self.search(q, provider="auto", allow_web=False)
            self.assertTrue(0 < len(result["candidates"]) <= 3)
            self.assertTrue(all(c["doc"]["source"]["origin"] == "builtin" for c in result["candidates"]))
        self.assertFalse(self.search("找不到", provider="house")["candidates"])
        self.assertFalse(self.search("黑咖啡", provider="auto", allow_web=False, category="cocktail")["candidates"])
        for source in ("howtocook", "howtodrink", "twobrew", "cocktaildb"):
            self.assertEqual(self.search(provider=source, allow_web=False)["warnings"][0]["code"], "web_disabled")
        self.assertFalse(self.mock.requests)

    def test_provider_selection_and_model_privacy(self):
        self.configure()
        result = self.search("冰拿铁", provider="model", allow_web=False, localization={})
        self.assertEqual(result["candidates"][0]["doc"]["source"]["origin"], "llm")
        self.assertNotIn("provider", json.loads(self.mock.requests[0].content)["messages"][-1]["content"])
        self.assertFalse(self.search("冰拿铁", provider="howtodrink")["candidates"])
        self.assertEqual(len(self.mock.requests), 1)
        self.assertEqual(self.c.post(m3.LOOKUP, json=dict(provider="https://example.com", query="咖啡")).status_code, 422)
        self.assertEqual(self.guest.post(m3.LOOKUP, json=dict(provider="house", query="茶")).status_code, 401)

    def test_failure_isolation_and_status(self):
        for status in (302, 429, 504, 200):
            self.mock.override = lambda _: httpx.Response(status, content=b"!" * 65537)
            result = self.search("金汤力", provider="auto")
            self.assertEqual(result["candidates"][0]["doc"]["source"]["origin"], "builtin")
            self.assertEqual({w["path"] for w in result["warnings"]}, {"howtocook", "howtodrink"})

    def test_config_disables_public_requests(self):
        self.configure(web_enabled=False)
        self.assertTrue(self.search("拿铁", provider="auto")["candidates"])
        self.assertFalse(self.search("不存在", provider="auto")["candidates"])
        self.assertFalse(self.search("印度奶茶", provider="howtocook")["candidates"])
        self.assertFalse(self.mock.requests)
