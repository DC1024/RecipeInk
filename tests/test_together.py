"""Regression cases for compact overviews, using only in-memory recipes."""
import unittest

from pydantic import ValidationError

from app.display.content import Content
from app.display.snapshot import SnapshotItem
from app.domain.catalog import builtin_catalog
from app.domain.display import DeviceProfile, PageOptions, PlanRequest
from app.domain.recipe import Recipe
from app.render.cards import Layout


def drink(name, ingredients, method, step, glass="Highball glass"):
    return Recipe(schema_version=1, name=name, category="cocktail",
                  ingredients=[dict(name=n, amount=a, unit=u) for n, a, u in ingredients],
                  params=[dict(key="glass", value=glass), dict(key="method", value=method)],
                  steps=[dict(seq=1, text=step)])


def drinks():
    return [
        drink("金汤力", [("Gin", "2", "oz"), ("Tonic water", "5", "oz"), ("Lime", "1", None)],
              "stir", "将杜松子酒和奎宁水倒入几乎装满冰块的高球杯中。搅拌均匀。用青柠角装饰。"),
        drink("莫吉托", [("White rum", "2", "oz"), ("Lime juice", "1", "oz"), ("Sugar", "2", "tsp"),
                       ("Mint", "6", "leaves"), ("Soda water", None, None)],
              "muddle", "轻压薄荷叶，加入糖和青柠汁。加入冰、朗姆酒与苏打水，轻轻搅匀。"),
        drink("教父", [("Scotch", "35", "ml"), ("Amaretto", "35", "ml")],
              "stir", "将两种酒倒入装有冰块的杯中，轻轻搅匀。", "Old-fashioned glass"),
    ]


class Together(unittest.TestCase):
    def make(self, docs=None, profile=None, **options):
        docs = docs or drinks()
        items = [SnapshotItem(doc=doc, recipe_id=i+1, version=1, servings=1) for i, doc in enumerate(docs)]
        options = PageOptions(**{"layout": "together", "quantity_view": "total", **options})
        content = Content(options, items, builtin_catalog().slots, {}, "zh-CN")
        profile = profile or DeviceProfile(transport="browser", formats=["html"],
                                           native_width=800, native_height=480)
        layout = Layout(content, profile)
        return layout, layout.plan()

    def test_default_only_for_different_recipes(self):
        a = dict(recipe_id=1, version=1, servings=3)
        b = dict(a, recipe_id=2)
        for items, expected in [([a], "auto"), ([a, a], "auto"), ([a, b], "together")]:
            request = PlanRequest(target_id="test", items=items)
            self.assertEqual(request.layout, expected)
        self.assertEqual(PlanRequest(target_id="test", items=[a, b], layout="auto").layout, "auto")

    def test_unknown_servings_without_loss_in_both_orientations(self):
        _, legacy = self.make(layout="auto")
        self.assertEqual(len(legacy), 3)
        for angle in (0, 90, 180, 270):
            profile = DeviceProfile(transport="pull", formats=["png_bw"], native_width=800,
                                    native_height=480, mount_clockwise=angle, input="touch",
                                    interactive_controls=True, safe_margin_px=[2, 2, 2, 2])
            layout, sheets = self.make(profile=profile)
            self.assertEqual(len(sheets), 1, angle)
            page = layout.render(sheets[0], 1, 1)
            self.assertEqual(page.page.item_positions, (1, 2, 3))
            self.assertTrue(page.browser.together)
            self.assertFalse(page.page.summary)
            self.assertEqual([c.action for c in page.controls], ["refresh"])
            for section, original in zip(page.browser.sections, layout.content.cards, strict=True):
                self.assertIn("原量", section[0])
                for row in original.rows:
                    if row.kind != "instruction":
                        self.assertIn(row.text, section)
                        self.assertIn(row.path, page.page.content_paths)
            self.assertTrue(any("原方份数未填" in notice for notice in layout.content.notices))

    def test_only_consented_omissions_and_complete_details(self):
        with self.assertRaises(ValidationError):
            PageOptions(layout="minimal")
        docs = drinks()
        docs[0] = docs[0].model_copy(update={"notes": "核对用量" * 120})
        _, split = self.make(docs)
        self.assertGreater(len(split), 1)
        self.assertFalse(any(p.omitted for s in split for p in s.panels))
        for style in ("together", "minimal"):
            layout, sheets = self.make(docs, layout=style, acknowledge_summary=True,
                                       pages=["overview", "details"])
            first = layout.render(sheets[0], 1, len(sheets))
            self.assertEqual(len(first.browser.sections), 3)
            self.assertTrue(first.page.summary)
            self.assertIn("摘要", str(first.browser.lines))
            self.assertIn("/items/0/doc/notes", [i.path for i in first.page.omitted])
            self.assertTrue(all(i.message_key in ("display.step", "display.note")
                                for i in first.page.omitted))
            details = [p for s in sheets if s.kind == "details" for p in s.panels]
            self.assertTrue(all(not p.omitted for p in details))
            self.assertTrue(any("核对用量" in r.text for p in details for r in p.visible))
        _, full = self.make(docs, layout="full", acknowledge_summary=True)
        self.assertTrue(all(len(s.panels) == 1 and not s.panels[0].omitted for s in full))

    def test_reading_floor_and_group_limit(self):
        profile = DeviceProfile(transport="browser", formats=["html"], native_width=800,
                                native_height=480, reading_font_px=32)
        layout, sheets = self.make(profile=profile)
        self.assertGreater(len(sheets), 1)
        self.assertTrue(all(m.px >= 32 for s in sheets for p in s.panels for m in p.marks))
        docs = [Recipe(schema_version=1, name=f"茶 {i}", base_servings=1,
                       ingredients=[dict(name="茶叶", amount="3.25", unit="g")]) for i in range(5)]
        layout, sheets = self.make(docs)
        self.assertEqual([[p.card.position for p in s.panels] for s in sheets], [[1, 2, 3, 4], [5]])
        self.assertTrue(any("2 页" in notice for notice in layout.content.notices))
