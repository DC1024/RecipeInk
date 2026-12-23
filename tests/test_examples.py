import json
import unittest
from pathlib import Path

from pydantic import ValidationError

from app.domain.catalog import builtin_catalog
from app.domain.display import Confirm, DeviceProfile, NextFrame
from app.domain.recipe import Recipe, present
from app.domain.rules import prep_list, water_rows
from app.render.geometry import native_point, reading_point


def fixture(name):
    return json.loads(Path(__file__).with_name("fixtures").joinpath(name + ".json").read_text())


def sample(name):
    f = fixture(name)
    return Recipe.model_validate(f["doc"]), f["expected"]


def shown(doc):
    return [p.key for p in doc.params if present(p.value)]


class RecipeExamples(unittest.TestCase):
    def test_godfather_fill_clear_zero(self):
        catalog = builtin_catalog()
        doc, expect = sample("godfather")
        self.assertEqual(list(catalog.missing(doc)), expect["missing"])
        self.assertEqual(shown(doc), expect["shown"])
        for value, count in ((1, 3), ("", 4), (None, 4), (" ", 4), (0, 3)):
            data = fixture("godfather")["doc"]
            data["params"].append(dict(key="stir_count", value=value))
            current = Recipe.model_validate(data)
            self.assertEqual(len(catalog.missing(current)), count)
            self.assertEqual("stir_count" in shown(current), count == 3)
        self.assertEqual(doc.steps[0].text, "加冰，搅拌至冷却。")

    def test_missing(self):
        doc, expect = sample("missing")
        self.assertEqual(shown(doc), expect["shown"])
        self.assertEqual(list(prep_list([(doc, 1)]).review), expect["review"])
        self.assertEqual(doc.ingredients[0].name, "薄荷")
        self.assertIsNone(doc.ingredients[0].amount)
        self.assertTrue(all(not present(v) for v in ([], {}, (), None, "  ")))

    def test_iced_pour(self):
        coffee, expect = sample("iced_pour")
        self.assertEqual([r.total for r in water_rows(coffee)], expect["cumulative_g"])
        two = prep_list([(coffee, 2)])
        self.assertEqual({r.key: r.total for r in two.rows}, expect["double_prep_g"])
        self.assertEqual(coffee.steps[0].start_s, 0)
        self.assertEqual(coffee.steps[-1].water_add_g, 60)
        self.assertEqual(coffee.steps[-1].drip_finish_s, 120)
        data = fixture("iced_pour")["doc"]
        del data["steps"][1]["water_add_g"]
        self.assertEqual([r.total for r in water_rows(Recipe.model_validate(data))],
                         expect["missing_middle_g"])

    def test_conflicting_or_ambiguous_water(self):
        data = fixture("iced_pour")["doc"]
        data["steps"][1]["water_total_g"] = 80
        rows = water_rows(Recipe.model_validate(data))
        self.assertTrue(rows[1].conflict)
        self.assertIsNone(rows[2].total)
        del data["steps"][1]["water_add_g"]
        rows = water_rows(Recipe.model_validate(data))
        self.assertEqual((rows[1].added, rows[2].total), ("50", "140"))
        data["steps"][1]["water_add_g"] = "约50"
        self.assertIsNone(water_rows(Recipe.model_validate(data))[2].total)

    def test_complex_tea(self):
        tea, expect = sample("complex_tea")
        self.assertEqual(len(tea.ingredients), expect["ingredients"])
        self.assertEqual(len(tea.steps), expect["steps"])
        self.assertFalse(set(expect["hidden"]) & set(shown(tea)))
        prep = prep_list([(tea, 1)])
        self.assertEqual(list(prep.review), expect["review"])
        self.assertEqual(next(r.total for r in prep.rows if r.key == "milk"), expect["milk_ml"])
        self.assertTrue(tea.custom_slots[0].value)

    def test_three_drinks_four_servings(self):
        example = fixture("party")
        doc = [Recipe.model_validate(d) for d in example["docs"]]
        request = Confirm.model_validate(example["confirm"])
        expected = example["expected"]
        selection = [(d, sel.servings) for d, sel in zip(doc, request.items, strict=True)]
        self.assertEqual(len(selection), expected["drinks"])
        self.assertEqual(sum(s for d, s in selection), expected["cups"])
        result = prep_list(selection)
        amounts = {(r.key, r.unit): r.total for r in result.rows}
        self.assertEqual(amounts["scotch", "ml"], expected["scotch_ml"])
        self.assertEqual(amounts["ice", "g"], expected["ice_g"])
        self.assertEqual(result.unknown_ice_drinks, expected["unknown_ice_drinks"])
        nxt = NextFrame.model_validate(example["next"])
        self.assertEqual(request.start_page, nxt.start_page)
        kinds = [kind for kind in request.pages for _ in
                 range(len(request.items) if kind == "details" else 1)]
        self.assertEqual(kinds, expected["kinds"])
        self.assertEqual(len(kinds), nxt.page_count)

    def test_units_specs_unknown_and_fixed(self):
        items = [dict(name="A", ingredient_key="a", amount=q, unit=u, spec=s) for q, u, s in [
            ("0.07", "L", "x"), ("0.1", "ml", "x"), (12, "g", "x"), (8, "ml", "y"),
            ("3-5", "ml", "x"), (2, "未知", "x")]]
        items.append(dict(name="B", amount=3, unit="g", scale_mode="fixed"))
        data = dict(name="test", schema_version=1, ingredients=items)
        self.assertEqual(prep_list([(Recipe(**data), 2)]).rows, ())
        out = prep_list([(Recipe(**data, base_servings=2), 2)])
        self.assertEqual([r.total for r in out.rows], ["70.1", "12", "8"])
        self.assertEqual(out.review, ("1/5", "1/6"))

    def test_invalid_recipes(self):
        for patch in (dict(name="   "), dict(base_servings=False), dict(schema_version=2),
                      dict(steps=[{"seq": 2}]), dict(private_notes="x"),
                      dict(params=[{"key": "ice_g"}, {"key": "ice_g"}]),
                      dict(ingredients=[{"name": "冰", "param_key": "ice_g"}])):
            with self.subTest(patch=patch), self.assertRaises(ValidationError):
                Recipe.model_validate({"name": "a", "schema_version": 1, **patch})


class Devices(unittest.TestCase):
    def test_device_example(self):
        data = fixture("device")
        p = DeviceProfile.model_validate(data["profile"])
        expected = data["expected"]
        self.assertEqual(list(p.reading_size), expected["reading_size"])
        self.assertEqual(p.next_action, expected["next_action"])
        self.assertEqual(p.can_flip_offline(5), expected["offline_flip"])

    def test_four_rotations(self):
        for w, h in [(800, 480), (400, 300), (296, 128), (480, 800), (300, 400), (128, 296), (400, 400)]:
            corners = [(0, 0), (h - 1, 0), (w - 1, h - 1), (0, w - 1)]
            for idx, angle in enumerate([0, 90, 180, 270]):
                p = DeviceProfile(native_width=w, native_height=h, transport="none", mount_clockwise=angle)
                self.assertEqual(reading_point(p, 0, 0), corners[idx])
                self.assertEqual(p.reading_size, (h, w) if idx % 2 else (w, h))
                for point in [(0, 0), (11, 20), (0, h - 1), (w - 1, h - 1), (w - 1, 0)]:
                    self.assertEqual(native_point(p, *reading_point(p, *point)), point)

    def test_actions_follow_capabilities(self):
        base = dict(native_width=800, native_height=480, formats=["png_bw", "html"],
                    local_pages=5, atomic_batch=True)
        for transport, control, touch, wake, action, flip in [
            ("browser", "none", False, "none", "browser", False),
            ("pull", "touch", True, "manual", "touch_refresh", True),
            ("pull", "touch", False, "manual", None, False),
            ("pull", "short_long", False, "manual", "press_refresh", True),
            ("pull", "short", False, "manual", "press_refresh", False),
            ("pull", "none", False, "autonomous", "wake", False),
            ("file", "none", False, "external_import", "download", False),
            ("tool", "none", False, "none", None, False),
            ("none", "none", False, "none", None, False),
        ]:
            p = DeviceProfile(**base, transport=transport, input=control, wake=wake,
                              interactive_controls=touch)
            self.assertEqual((p.next_action, p.can_flip_offline(5)), (action, flip))
            self.assertFalse(p.can_flip_offline(6))

    def test_invalid_profile(self):
        for changes in [dict(safe_margin_px=[0, 11, 0, 10]), dict(mount_clockwise=45),
                        dict(native_width=8192, native_height=8192), dict(transport="pull")]:
            with self.assertRaises(ValidationError):
                DeviceProfile.model_validate({"native_width": 21, "native_height": 100,
                                              "transport": "none", **changes})
