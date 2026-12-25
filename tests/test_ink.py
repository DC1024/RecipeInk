"""Illustration layout, device paths, sharing and snapshot regression cases."""
from base64 import b64decode, b64encode
from io import BytesIO
import json
from pathlib import Path
import unittest

from PIL import Image
from pydantic import ValidationError

from app.display.content import Content
from app.display.snapshot import SnapshotItem
from app.domain.catalog import builtin_catalog
from app.domain.display import DeviceProfile, PageOptions
from app.domain.recipe import Recipe
from app.render.cards import Layout, font
from app.render.ink import FILES, artwork, raster
from tests import test_m1 as m1
from tests.test_together import drinks


LATTE = json.loads((Path(__file__).resolve().parents[1] / "examples/03-iced-latte.json").read_text())["doc"]
PHOTO = {"gray4": b64encode(bytes(range(256)) * 128).decode()}


def layout(docs, width=800, height=480, enabled=True, profile=None, **kwargs):
    opts = PageOptions(**{"layout": "together" if len(docs) > 1 else "auto", **kwargs},
                       show_illustrations=enabled)
    items = [SnapshotItem(doc=d, recipe_id=i + 1, version=1, servings=1) for i, d in enumerate(docs)]
    content = Content(opts, items, builtin_catalog().slots, {}, "zh-CN")
    return Layout(content, profile or DeviceProfile(transport="file", formats=["png_bw"],
                                                   native_width=width, native_height=height))


class Ink(unittest.TestCase):
    def test_library_and_manual_choices(self):
        for doc, target in [(LATTE, "latte"), (dict(LATTE, name="白毫银针", category="tea"), "tea"),
                            (dict(LATTE, name="饮品", category="coffee"), "coffee"),
                            (dict(LATTE, name="饮品", category="other"), None),
                            (dict(LATTE, name="Drink", name_en="ICED LATTE"), "latte"),
                            (dict(LATTE, name="燕麦拿铁", tags=["iced"]), "latte"),
                            (dict(LATTE, illustration="none"), None)]:
            self.assertEqual(artwork(Recipe(**doc)), target)
        for key in FILES:
            choice = artwork(Recipe(**LATTE, illustration=key))
            self.assertEqual(choice, key)
            self.assertEqual(raster(choice, 96).getextrema(), (0, 255))
        for invalid in ("file:///foo", "https://example.com/foo.png", {"gray4": "!" * 43692},
                        {"gray4": "A" * 43692}, {"gray4": ""}, {**PHOTO, "url": "network"}):
            with self.assertRaises(ValidationError):
                Recipe(**LATTE, illustration=invalid)

    def test_text_first(self):
        for w, h in ((800, 480), (480, 800), (400, 300), (296, 128), (128, 296), (1200, 825)):
            for docs in ([LATTE], drinks(), [dict(LATTE, notes="超长内容" * 25)]):
                on, off = (layout(docs, w, h, enabled=flag) for flag in (True, False))
                pages, plain = on.plan(), off.plan()
                self.assertEqual(len(pages), len(plain))
                for sheet, base in zip(pages, plain, strict=True):
                    for panel, original in zip(sheet.panels, base.panels, strict=True):
                        self.assertEqual(panel.visible, original.visible)
                        self.assertEqual(panel.omitted, original.omitted)
                        if not panel.ink:
                            continue
                        _, x, y, side = panel.ink
                        self.assertTrue(on.x <= x <= on.right - side)
                        self.assertTrue(on.top <= y <= on.bottom - side)
                        for mark in panel.marks:
                            a, _, b, c = font(mark.px, mark.bold).getbbox(mark.value, anchor="lt")
                            self.assertTrue(mark.x + b - min(a, 0) <= x or mark.x >= x + side
                                            or mark.y >= y + side or mark.y + c <= y)
                if (w, h) in ((800, 480), (480, 800)) and docs == [LATTE]:
                    self.assertIsNotNone(pages[0].panels[0].ink)
                if (w, h) == (800, 480) and len(docs) == 3:
                    self.assertTrue(all(panel.ink for panel in pages[0].panels))
                if min(w, h) < 150:
                    self.assertFalse(any(panel.ink for sheet in pages for panel in sheet.panels))

    def test_disable_prep_and_pulled_rotation(self):
        for angle in (0, 90, 180, 270):
            profile = DeviceProfile(transport="pull", formats=["png_bw"], native_width=800,
                                    native_height=480, input="touch", interactive_controls=True,
                                    safe_margin_px=[3, 6, 9, 12], mount_clockwise=angle)
            for enabled in (True, False):
                plan = layout([dict(LATTE, illustration=PHOTO)], enabled=enabled,
                              profile=profile, pages=["overview", "prep"])
                sheets = plan.plan()
                frame = plan.render(sheets[0], 1, len(sheets))
                self.assertEqual(bool(frame.browser.illustrations), enabled)
                self.assertFalse(sheets[-1].panels[0].ink)
                if enabled:
                    pic = Image.open(BytesIO(b64decode(frame.browser.illustrations[0])))
                    self.assertEqual(pic.mode, "1")
                    _, x, y, side = sheets[0].panels[0].ink
                    actual = Image.open(BytesIO(frame.png)).crop((x, y, x + side, y + side))
                    self.assertEqual(pic.tobytes(), actual.tobytes())
                self.assertTrue(frame.controls)
                device = Image.open(BytesIO(frame.device_png))
                self.assertEqual(device.size, (800, 480))
                self.assertEqual(device.rotate(-angle, expand=True).tobytes(),
                                 Image.open(BytesIO(frame.interactive_preview)).tobytes())


class Persistence(unittest.TestCase):
    client = m1.M1.client

    def setUp(self):
        m1.M1.setUp(self)
        self.c = m1.M1.setup_admin(self)

    def test_photo_versions_backup_and_share(self):
        c = self.c
        url = "/api/recipes/1"
        self.assertEqual(c.post("/api/recipes", json=dict(LATTE, illustration=PHOTO)).json()["version"], 1)
        package = c.get(url + "/export").json()
        self.assertEqual(package["doc"]["illustration"], PHOTO)
        self.assertEqual(c.post("/api/recipes/import", json=package).json()["recipe_id"], 2)
        self.assertEqual(c.get("/api/recipes/2").json()["doc"]["illustration"], PHOTO)
        c.put(url, json=dict(expected_version=1, doc=dict(LATTE, illustration="none"))).raise_for_status()
        self.assertEqual(c.get(url).json()["doc"]["illustration"], "none")
        c.post(url + "/versions/1/restore", json=dict(expected_version=2)).raise_for_status()
        self.assertEqual(c.get(url).json()["doc"]["illustration"], PHOTO)
        backup = c.post("/api/backup").content
        report = c.post("/api/restore/preview", content=backup, headers={"Content-Type": "application/zip"})
        self.assertTrue(report.is_success, report.text[:200])
        c.post("/api/restore", json=dict(preview_id=report.json()["preview_id"],
                                         confirm_replace=True)).raise_for_status()
        c.post("/api/login", json=m1.PASSWORD).raise_for_status()
        self.assertEqual(c.get(url).json()["doc"]["illustration"], PHOTO)
