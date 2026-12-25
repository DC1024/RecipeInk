"""M6 deterministic conversion, browser-equivalent review and history boundaries."""
from fractions import Fraction
import json
import unittest

import httpx

from app.api.models import LocalizeOptions
from app.display.content import Content
from app.domain.quantities import amount_number, parse
from app.domain.recipe import Recipe
from app.domain.rules import prep_list
from app.localization import localize
from app.search.providers import ingredient
from tests import test_m3 as m3
from tests.search_mock import public, reply, variant


def preview(*rows, options=None, **details):
    doc = Recipe(schema_version=1, name=details.pop("name", "Mix"),
                 ingredients=[ingredient(*r) if isinstance(r, tuple) else r for r in rows], **details)
    return localize(doc, LocalizeOptions(**(options or {})))


def values(result):
    return [(r.name, r.amount, r.unit) for r in result.doc.ingredients]


class Conversion(unittest.TestCase):
    def test_parse_whole_measure_only(self):
        for raw in ("1 1/2", "1½", "1 ½", "1 1 ⁄ 2", "3/2", "1.5"):
            self.assertEqual(amount_number(raw), Fraction(3, 2), raw)
            self.assertEqual(parse(raw + " oz", None), ((Fraction(3, 2),), "oz"))
        for raw in ("1/0", "0/0", "1 3/2", "-3/4", "3–1", "1+2", "about 3",
                    "1:16", "5e2", "1/2/3", "1 2", "4 1/2 6", "9" * 300):
            self.assertIsNone(parse(raw, None), raw)
        self.assertIsNone(parse("2 oz", "ml"))
        self.assertEqual(parse("1½ – 2¼ oz", None), ((Fraction(3, 2), Fraction(9, 4)), "oz"))
        self.assertEqual(amount_number("⅓") * 3, 1)

    def test_mojito_range_and_missing(self):
        review = preview(("Light rum", "2-3 oz"), ("Lime", "Juice of 1"), ("Sugar", "2 tsp"),
                         ("Mint", "2-4"), ("Soda water", ""), name="Mojito",
                         params=[dict(key="glass", value="Highball glass"), dict(key="ice_count")])
        self.assertEqual(values(review), [("淡色朗姆酒", "60–90", "ml"), ("青柠", "1", "个"),
                                         ("糖", "2", "茶匙"), ("薄荷", "2–4", None),
                                         ("苏打水", None, None)])
        self.assertEqual(review.doc.ingredients[1].prep, "榨汁")
        self.assertEqual(review.doc.ingredients[0].scale_mode, "manual")
        self.assertEqual(review.doc.params[0].value, "高球杯")
        self.assertIsNone(review.doc.params[1].value)
        self.assertIsNone(review.doc.base_servings)
        self.assertEqual(review.doc.name_en, "Mojito")
        self.assertEqual(review.doc.name, "莫吉托")
        self.assertEqual([w.code for w in review.warnings], ["range_measure"] * 2)
        self.assertFalse(localize(review.doc, LocalizeOptions()).changes)

    def test_three_ounce_standards_and_unambiguous_units(self):
        for mode, expected in (("bar", "45"), ("us", "44.4"), ("imperial", "42.6")):
            got = preview(("Scotch", "1 1/2 oz"), ("X", "1 US fl. oz."), ("Y", "2 imp fl oz"),
                          ("Unknown", "1 fl oz"), ("Gin", "½ cl"), ("Milk", ".2 L"),
                          options=dict(ounce=mode, translate=False))
            self.assertEqual(values(got), [("Scotch", expected, "ml"), ("X", "29.6", "ml"),
                                           ("Y", "56.8", "ml"), ("Unknown", {"bar": "30", "us": "29.6",
                                           "imperial": "28.4"}[mode], "ml"), ("Gin", "5", "ml"),
                                           ("Milk", "200", "ml")])
        self.assertEqual(values(preview(("Gin", "2 oz"), ("Water", "2 cl"), options=dict(ounce="keep"))),
                         [("金酒", "2", "oz"), ("水", "20", "ml")])

    def test_no_guessing(self):
        got = preview(("Sugar", "1 oz"), ("House blend", "2 oz"), ("Ice", "a handful"),
                      ("Water", "1/0 oz"), ("Gin", "1/99999 oz"), ("Bitters", "2 dashes"),
                      ("Coffee beans", "1 oz wt"), ("Mint", "to taste"), ("Vermouth", "1 dash"),
                      ("Salt", "0 g"), ("Gin", "0.123456789 ml"))
        self.assertEqual(values(got), [("糖", "1", "oz"), ("House blend", "2", "oz"),
                                       ("冰块", "a handful", None), ("水", "1/0 oz", None),
                                       ("金酒", "1/99999 oz", None), ("苦精", "2", "dashes"),
                                       ("咖啡豆", "28.35", "g"), ("薄荷", "按口味", None),
                                       ("味美思", "1", "dash"), ("盐", "0", "g"),
                                       ("金酒", "0.123456789", "ml")])
        self.assertEqual([w.code for w in got.warnings].count("ambiguous_ounce"), 2)

    def test_linked_params_coffee_tea_and_free_text(self):
        got = preview(dict(name="Milk", param_key="milk_ml"), ("Green tea", "½ kg"),
                      category="tea", params=[dict(key="milk_ml", value="1/2", unit="oz"),
                                              dict(key="water_c", value="203", unit="°F"),
                                              dict(key="method", value="stir"),
                                              dict(key="tea_type", value="Green tea")],
                      components=[dict(name="Simple syrup", amount="1½", unit="oz", scale_mode="fixed")],
                      steps=[dict(seq=1, title="Steep", text="Do not stir for 2 min.",
                                  params=[dict(key="temperature_c", value=-4, unit="℉")])],
                      custom_slots=[dict(label="糖浆", value="3/4", unit="cl")])
        self.assertEqual(values(got), [("牛奶", None, None), ("绿茶", "500", "g")])
        self.assertEqual([(p.value, p.unit) for p in got.doc.params],
                         [("15", "ml"), ("95", "°C"), ("stir", None), ("绿茶", None)])
        self.assertEqual(got.doc.components[0].amount, "45")
        self.assertEqual(got.doc.components[0].scale_mode, "fixed")
        self.assertEqual(got.doc.steps[0].title, "浸泡")
        self.assertEqual(got.doc.steps[0].text, "Do not stir for 2 min.")
        self.assertEqual(got.doc.steps[0].params[0].value, "-20")
        self.assertEqual(got.doc.custom_slots[0].value, "7.5")
        self.assertFalse(localize(got.doc, LocalizeOptions()).changes)

    def test_portions_and_manual_quantities(self):
        got = preview(("Scotch", "1 1/2 oz"), ("Amaretto", "3/4 oz"), ("Light rum", "2–3 oz"),
                      source=dict(origin="public_api"), base_servings=1)
        prep = prep_list([(got.doc, 2)])
        self.assertEqual([r.total for r in prep.rows], ["90", "45"])
        self.assertEqual(len(prep.review), 1)
        self.assertEqual(Content.scaled(None, got.doc.ingredients[0], Fraction(2), True), 90)
        raw = preview(dict(name="Tea", amount="⅓", unit="g"), base_servings=1,
                      options=dict(metric=False, translate=False))
        self.assertEqual(Content.scaled(None, raw.doc.ingredients[0], Fraction(3), True), 1)
        self.assertEqual(prep_list([(raw.doc, 3)]).rows[0].total, "1")
        self.assertFalse(raw.changes)

    def test_independent_options_no_reapplication(self):
        names = preview(("Gin", "1 1/2 oz"), options=dict(metric=False))
        self.assertEqual(values(names), [("金酒", "1 1/2 oz", None)])
        result = localize(names.doc, LocalizeOptions())
        self.assertEqual(values(result), [("金酒", "45", "ml")])
        self.assertEqual(result.doc.original_lines[0].before, "Gin 1 1/2 oz")
        repeat = localize(result.doc, LocalizeOptions(ounce="us"))
        self.assertEqual(repeat.doc, result.doc)
        self.assertFalse(repeat.changes)
        self.assertEqual(preview(name="Americano", category="cocktail").doc.name, "Americano")


class Workflow(unittest.TestCase):
    setUp = m3.M3.setUp
    restart = m3.M3.restart
    client = m3.M3.client
    search = m3.M3.search
    configure = m3.M3.configure

    def test_search_is_optional_and_provider_never_gets_options(self):
        sample = dict(public(), strMeasure1="1 1/2 oz", strMeasure2="3/4 oz")
        self.mock.override = lambda _: httpx.Response(200, json={"drinks": [sample]})
        raw = self.search()["candidates"][0]
        self.assertIsNone(raw["original_doc"])
        item = self.search(localization={})["candidates"][0]
        self.assertEqual(item["original_doc"]["ingredients"], raw["doc"]["ingredients"])
        self.assertEqual(item["doc"]["ingredients"][0]["amount"], "45")
        self.assertEqual(item["missing_keys"], raw["missing_keys"])
        self.assertEqual(self.c.get(m3.LIB).json()["total"], 0)
        self.configure()
        one = variant()
        one["doc"]["original_lines"] = [dict(path="name", before="fake", after="假的")]
        one["doc"]["ingredients"] = [dict(name="Milk", amount="2", unit="oz")]
        self.mock.override = lambda _: reply([one])
        candidate = self.search("拿铁", localization={"ounce": "us"})["candidates"][0]
        self.assertEqual(candidate["doc"]["ingredients"][0]["amount"], "59.1")
        self.assertNotIn("fake", json.dumps(candidate))
        self.assertNotIn(b"localization", self.mock.requests[-1].content)

    def test_preview_version_conflict_restore_and_private_records(self):
        recipe = dict(schema_version=1, name="Gin and Tonic", illustration="tall", notes="notes",
                      ingredients=[dict(name="Gin", amount="2", unit="oz")])
        self.assertEqual(self.c.post(m3.LIB, json=recipe).status_code, 201)
        url = m3.LIB + "/1"
        prefs = dict(favorite=True, stars=5, private_notes="private mark")
        self.assertEqual(self.c.put(url + "/preferences", json=prefs).status_code, 204)
        self.assertEqual(self.guest.post("/api/localize", json=dict(doc=recipe)).status_code, 401)
        self.assertEqual(self.c.post("/api/localize", json=dict(doc=recipe, options=dict(ounce="bad"))).status_code, 422)
        draft = self.c.post("/api/localize", json=dict(doc=self.c.get(url).json()["doc"])).json()
        self.assertFalse(self.mock.requests)
        self.assertNotIn("private mark", json.dumps(draft))
        self.assertEqual(self.c.get(url).json()["version"], 1)
        self.assertEqual(draft["doc"]["illustration"], "tall")
        self.assertEqual(draft["doc"]["notes"], "notes")
        body = dict(expected_version=1, doc=draft["doc"])
        self.assertEqual(self.c.put(url, json=body).json()["version"], 2)
        self.assertEqual(self.c.put(url, json=body).status_code, 409)
        self.assertEqual(self.guest.get(url).json()["doc"]["original_lines"][1]["before"], "Gin 2 oz")
        self.assertEqual(self.c.get(url + "/preferences").json(), prefs)
        self.assertEqual(self.c.post(url + "/versions/1/restore", json=dict(expected_version=2)).status_code, 200)
        self.assertEqual(self.c.get(url).json()["doc"]["name"], "Gin and Tonic")
