"""Normal authorized and denied workflows with synthetic public/private markers."""
import io
import sqlite3
import unittest
import zipfile
from contextlib import closing

from app import auth
from tests import test_m1 as m1, test_m2 as m2, test_m4 as m4, test_m8 as m8
from tests.test_ink import PHOTO

PRIVATE = "private-note-m12"
PUBLIC = "public-note-m12"


class Access(unittest.TestCase):
    setUp = m4.Workflows.setUp
    client = m4.Workflows.client
    add = m4.Workflows.add
    post = m4.Workflows.post
    plan = m4.Workflows.plan
    device = m4.Workflows.device
    preview = m4.Workflows.preview
    publish = m4.Workflows.publish
    pair = m4.Workflows.pair
    code = m4.Workflows.code
    pull = m4.Workflows.pull
    save = m4.Workflows.save
    archive = m4.Workflows.archive
    verify = m4.Workflows.verify
    apply = m4.Workflows.apply

    def test_public_share_pack_and_identical_cards(self):
        doc = dict(m8.DOC, notes=PUBLIC, illustration=PHOTO,
                   original_lines=[dict(path="name", before="original-marker", after="Blue Tea")])
        ref = self.post(m2.R, doc)
        path = f"{m2.R}/{ref['recipe_id']}"
        plan = dict(items=[dict(ref, servings=1)], pages=["overview", "details"])

        def pictures():
            draft = self.preview(**plan)
            exported = self.c.post(m2.D + "export", json=dict(preview_id=draft["preview_id"], output="zip"))
            exported.raise_for_status()
            with zipfile.ZipFile(io.BytesIO(exported.content)) as z:
                return [z.read(item) for item in z.namelist()]

        before = pictures()
        self.assertTrue(before)
        prefs = dict(favorite=True, private_notes=PRIVATE, stars=5)
        self.c.put(path + "/preferences", json=prefs).raise_for_status()
        self.assertEqual(self.c.get(path + "/preferences").json()["private_notes"], PRIVATE)
        self.assertEqual(pictures(), before)
        self.assertEqual(self.guest.get(m2.R + "?favorite=true").status_code, 403)
        for url in (m2.R, path, path + "/export"):
            response = self.guest.get(url)
            self.assertEqual(response.status_code, 200)
            self.assertNotIn(PRIVATE, response.text)
            self.assertNotIn("private_notes", response.text)
            if url != m2.R:
                public = response.json()["doc"]
                self.assertEqual(public["notes"], PUBLIC)
                self.assertEqual(public["illustration"], PHOTO)
                self.assertEqual(public["original_lines"][0]["before"], "original-marker")
        pack = self.post(m8.P + "/build", dict(items=[ref], pack_id="sample", name="Sample", version=1))
        self.assertEqual(pack["recipes"], [dict(doc=dict(m8.DOC, notes=PUBLIC))])
        self.save(self.tid, **plan)
        grant = self.post(m4.TARGET + self.tid + "/screen-token")
        self.assertNotIn(PRIVATE, self.guest.get("/api/screen/" + grant["token"]).text)
        for suffix in ("/preferences", "/versions", "/versions/1/export"):
            self.assertEqual(self.guest.get(path + suffix).status_code, 401)
        for url, body in ((m2.R, doc), ("/api/backup", None), ("/api/search", dict(query="test")),
                          (m8.P + "/build", dict(items=[ref], pack_id="sample", name="Sample", version=1))):
            self.assertEqual(self.guest.post(url, json=body).status_code, 401)
        with zipfile.ZipFile(io.BytesIO(self.archive())) as z:
            raw = z.read("recipeink.db")
            self.assertIn(PRIVATE.encode(), raw)
            self.assertNotIn(grant["token"].encode(), raw)
            self.assertNotIn(self.c.cookies[auth.COOKIE].encode(), raw)

    def test_restore_invalidates_all_local_grants(self):
        one, two = self.pull(), self.pull()
        self.save(one)
        self.save(two, items=[self.items[0]])
        self.save(self.tid)
        token, other = self.pair(one), self.pair(two)
        screen = "/api/screen/" + self.post(m4.TARGET + self.tid + "/screen-token")["token"]
        self.assertEqual(self.guest.get(screen).status_code, 200)
        urls = self.guest.get(m4.NEXT, headers=token).json()
        for url in (urls["manifest_url"], urls["image_url"]):
            self.assertEqual(self.guest.get(url, headers=token).status_code, 200)
            self.assertEqual(self.guest.get(url, headers=other).status_code, 410)
        self.assertEqual(self.guest.post("/api/backup", headers=token).status_code, 401)
        self.assertEqual(self.guest.get("/api/devices", headers=token).status_code, 401)
        pending = self.code(two)
        second = self.client()
        second.post("/api/login", json=m1.PASSWORD).raise_for_status()
        plan = self.verify(self.archive()).json()
        self.assertEqual(self.apply(plan).status_code, 204)
        self.assertEqual(second.get("/api/usage").status_code, 401)
        self.assertEqual(self.guest.get(screen).status_code, 401)
        self.assertEqual(self.guest.get(screen + "/events").status_code, 401)
        for url in (m4.NEXT, urls["image_url"], urls["manifest_url"]):
            self.assertEqual(self.guest.get(url, headers=token).status_code, 401)
        self.assertEqual(self.guest.post(m4.DEVICE + "pair", json=dict(code=pending)).status_code, 401)
        self.c.post("/api/login", json=m1.PASSWORD).raise_for_status()
        renewed = self.pair(one)
        self.assertEqual(self.guest.get(urls["image_url"], headers=renewed).status_code, 200)
        new = self.post(m4.TARGET + self.tid + "/screen-token")
        self.assertEqual(self.guest.get("/api/screen/" + new["token"]).status_code, 200)

    def test_admin_origin_and_session_expiration(self):
        response = self.c.post(m2.R, headers={"Origin": "https://different.invalid"}, json=m8.DOC)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.c.get(m2.R).json()["total"], 3)
        self.assertEqual(self.c.get("/api/usage").status_code, 200)
        with closing(sqlite3.connect(self.dbfile)) as db, db:
            db.execute("UPDATE sessions SET expires_at=1")
        self.assertEqual(self.c.get("/api/usage").status_code, 401)
        self.assertEqual(self.c.post("/api/backup").status_code, 401)
        self.assertEqual(self.c.get(m2.R).status_code, 200)
