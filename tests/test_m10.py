"""Cross-check device geometry and the two independently bounded search indexes."""
import unittest

from app.db.keywords import Keywords
from app.domain.display import DeviceProfile
from app.render.geometry import native_point, reading_point
from tests import test_m8 as m8


class Capacity(unittest.TestCase):
    def test_rotation_and_input_matrix(self):
        for width, height in [(296, 128), (400, 300), (800, 480)]:
            for angle in (0, 90, 180, 270):
                for mode, flip, action in [
                        ("touch", True, "touch_refresh"), ("short", False, "press_refresh"),
                        ("short_long", True, "press_refresh"), ("none", False, "wake")]:
                    with self.subTest(width=width, angle=angle, input=mode):
                        profile = DeviceProfile(native_width=width, native_height=height,
                            transport="pull", formats=["png_bw"], mount_clockwise=angle, input=mode,
                            interactive_controls=mode=="touch", local_pages=3, atomic_batch=True,
                            wake="autonomous" if mode=="none" else "manual")
                        self.assertEqual(profile.can_flip_offline(3), flip)
                        self.assertFalse(profile.can_flip_offline(4))
                        self.assertEqual(profile.next_action, action)
                        for x in [0, width//2, width-1]:
                            for y in [0, height//2, height-1]:
                                u,v = reading_point(profile, x,y)
                                self.assertEqual(native_point(profile,u,v), (x,y))
                        with self.assertRaises(ValueError):
                            reading_point(profile,width,0)

    def test_large_cache_public_fields_and_byte_bounds(self):
        cache = Keywords()
        self.assertEqual(cache.searchable(b'{"name":"Gin","notes":"Tea","private_notes":"no"}'), b"gin\xfftea")
        cache.searchable(b'{"name":"' + b"B"*900 + b'"}')
        self.assertEqual(len(cache.large), 1)
        self.assertEqual(cache.searchable(b'{"name":"Gin"}'), b"gin")
        for i in range(12001):
            cache.searchable(('{"name":"%d"}'%i).encode())
        self.assertLessEqual(len(cache.large), 12000)
        cache.clear()
        self.assertFalse(cache.large)


class OfflineCache(unittest.TestCase):
    setUp = m8.Workflow.setUp
    restart = m8.Workflow.restart
    client = m8.Workflow.client
    search = m8.Workflow.search
    install = m8.Workflow.install
    save = m8.Workflow.save

    def test_invalidation_on_toggle_reinstall_dictionary_and_clear(self):
        self.install()
        def lookup(text):
            return self.search(text, provider="pack")["candidates"]
        cache = self.app.state.search.local
        self.assertTrue(lookup("蓝茶"))
        first = cache.cached
        self.assertFalse(lookup("蝶豆茶"))
        self.assertIs(cache.cached, first)
        self.save()
        self.assertTrue(lookup("蝶豆茶"))
        self.assertIsNot(cache.cached, first)
        def change(method, **kw):
            rev = self.c.get(m8.P).json()["items"][0]["revision"]
            response = self.c.request(method, m8.P+"/blue", json=dict(expected_revision=rev, **kw))
            self.assertEqual(response.status_code, 204)
        change("PUT", enabled=False)
        self.assertFalse(lookup("蓝茶"))
        change("DELETE")
        self.install(dict(m8.PACK, recipes=[dict(doc=dict(m8.DOC, name="玫瑰茶"))]))
        self.assertFalse(lookup("蓝茶"))
        self.assertTrue(lookup("玫瑰茶"))
        self.assertEqual(self.c.post("/api/cache/clear").status_code, 200)
        self.assertIsNone(cache.cached)
