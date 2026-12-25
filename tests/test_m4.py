"""Exercise the device HTTP protocol, rotation and private recovery on temporary databases."""

import hashlib
import io
import json
import sqlite3
import tempfile
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from app.db import backup
from app.main import create_app
from app.render.geometry import reading_point
from tests import test_m1 as m1
from tests import test_m2 as m2

DEVICE = "/api/device/"
TARGET = "/api/devices/"
NEXT = DEVICE + "next"
RESTORE = "/api/restore"


class Workflows(unittest.TestCase):
    client = m1.M1.client
    setUp = m2.Display.setUp
    post = m2.Display.post
    plan = m2.Display.plan
    add = m2.Display.add
    device = m2.Display.device
    preview = m2.Display.preview
    publish = m2.Display.publish

    def pull(self, mode="touch", pages=10, w=800, h=480, **kw):
        return self.device(
            w,
            h,
            transport="pull",
            formats=["png_bw"],
            input=mode,
            interactive_controls=mode == "touch",
            atomic_batch=pages > 1,
            local_pages=pages,
            wake="autonomous" if mode == "none" else "manual",
            **kw,
        )["id"]

    def code(self, tid):
        return self.post(TARGET + tid + "/pair-code")["code"]

    def pair(self, tid):
        res = self.guest.post(DEVICE + "pair", json={"code": self.code(tid)})
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json()["target_id"], tid)
        return {"X-Device-Token": res.json()["token"]}

    def save(self, tid, **kw):
        preview = self.preview(target_id=tid, **kw)
        self.assertTrue(preview["can_save"], preview["notices"])
        return self.publish(preview, target_id=tid, **kw)

    def test_pair_atomic_expiry_replacement_revoke_and_wrong_scope(self):
        tid = self.pull()
        self.assertEqual(self.guest.post(TARGET + tid + "/pair-code").status_code, 401)
        self.assertEqual(self.c.post(TARGET + self.tid + "/pair-code").status_code, 422)
        self.assertEqual(self.c.post(TARGET + tid + "/screen-token").status_code, 422)
        self.assertEqual(self.c.get(NEXT).status_code, 401)
        code = self.code(tid)
        with ThreadPoolExecutor(2) as pool:
            replies = list(
                pool.map(lambda _: self.guest.post(DEVICE + "pair", json={"code": code}), range(2))
            )
        self.assertEqual(sorted(x.status_code for x in replies), [200, 401])
        hdr = {"X-Device-Token": next(x for x in replies if x.is_success).json()["token"]}
        self.assertEqual(self.guest.get(NEXT, headers=hdr).status_code, 204)
        other = self.pair(tid)
        self.assertEqual(self.guest.get(NEXT, headers=hdr).status_code, 401)
        self.assertEqual(self.guest.get("/api/backup", headers=other).status_code, 405)
        code = self.code(tid)
        with closing(sqlite3.connect(self.dbfile)) as db, db:
            db.execute("UPDATE devices SET pair_expires_at=1")
        self.assertEqual(self.guest.post(DEVICE + "pair", json={"code": code}).status_code, 401)
        code = self.code(tid)
        self.post(TARGET + tid + "/revoke", {"scope": "device"})
        self.assertEqual(self.guest.get(NEXT, headers=other).status_code, 401)
        self.assertEqual(self.guest.post(DEVICE + "pair", json={"code": code}).status_code, 401)
        for _ in range(4):
            self.assertEqual(self.guest.post(DEVICE + "pair", json={"code": code}).status_code, 401)
        self.assertEqual(self.guest.post(DEVICE + "pair", json={"code": code}).status_code, 429)

    def test_scoped_read_etag_grace_expiry_and_restart(self):
        tid, other = self.pull(), self.pull()
        h, h2 = self.pair(tid), self.pair(other)
        self.save(tid, start_page=2)
        self.save(other)
        res = self.guest.get(NEXT, headers=h)
        header = dict(h, **{"If-None-Match": res.headers["etag"]})
        self.assertEqual(self.guest.get(NEXT, headers=header).status_code, 304)
        ref = res.json()
        self.assertEqual((ref["start_page"], ref["page_count"]), (2, 5))
        for url in (ref["image_url"], ref["manifest_url"]):
            self.assertEqual(self.c.get(url).status_code, 401)
            self.assertEqual(self.guest.get(url, headers=h2).status_code, 410)
            self.assertEqual(self.guest.get(url, headers=h).status_code, 200)
        png = self.guest.get(ref["image_url"], headers=h).content
        fresh = self.client(create_app(self.folder))
        self.assertEqual(fresh.get(ref["image_url"], headers=h).content, png)
        self.save(tid)
        self.assertEqual(fresh.get(NEXT, headers=header).status_code, 200)
        self.assertEqual(fresh.get(ref["image_url"], headers=h).content, png)
        with closing(sqlite3.connect(self.dbfile)) as db, db:
            db.execute("UPDATE pull_sets SET expires_at=1 WHERE batch=?", (ref["batch"],))
        self.assertEqual(fresh.get(ref["manifest_url"], headers=h).status_code, 410)
        self.assertEqual(fresh.get(ref["image_url"], headers=h).status_code, 410)
        self.post(TARGET + tid + "/revoke", {"scope": "device"})
        self.assertEqual(fresh.get(NEXT, headers=h).status_code, 401)
        self.assertEqual(fresh.get(NEXT, headers=h2).status_code, 200)

    def test_rotation_touch_coordinates_and_static_download(self):
        for angle, by in [(0, "server"), (90, "server"), (180, "server"), (270, "server"), (90, "device")]:
            tid = self.pull(mount_clockwise=angle, rotation_by=by, safe_margin_px=(5, 7, 9, 11))
            h = self.pair(tid)
            preview = self.preview(target_id=tid)
            result = self.publish(preview, target_id=tid)
            self.assertEqual(result["next_action"], "touch_refresh")
            manifest = self.guest.get(DEVICE + "manifest?batch=" + result["batch"], headers=h).json()
            self.assertTrue(manifest["offline_pages"])
            first = manifest["frames"][0]
            self.assertEqual(
                [x["action"] for x in first["controls"]], ["prev", "overview", "next", "refresh"]
            )
            profile = self.app.state.previews.drafts[preview["preview_id"]].profile
            xs = []
            for box in first["controls"]:
                x, y = box["left"] + box["width"] // 2, box["top"] + box["height"] // 2
                u, v = reading_point(profile, x, y) if by == "server" else (x, y)
                self.assertGreater(v, profile.reading_size[1] - 80)
                xs.append(u)
            self.assertEqual(xs, sorted(xs))
            for frame in manifest["frames"]:
                data = self.guest.get(frame["url"], headers=h).content
                self.assertEqual(len(data), frame["size_bytes"])
                self.assertEqual(hashlib.sha256(data).hexdigest(), frame["sha256"])
                with Image.open(io.BytesIO(data)) as img:
                    self.assertEqual((img.mode, img.size), ("1", (frame["width"], frame["height"])))
                    img.load()
            static = self.c.post(
                m2.D + "export", json=dict(preview_id=preview["preview_id"], output="png", page=1)
            )
            visible = self.c.get(m2.D + f"preview/{preview['preview_id']}/frame?page=1")
            self.assertEqual(static.status_code, 200)
            self.assertNotEqual(visible.content, static.content)

    def test_capabilities_and_small_panels(self):
        for mode, pages, multi, action in (
            ("short", 8, False, "press_refresh"),
            ("short_long", 2, False, "press_refresh"),
            ("none", 10, False, "wake"),
            ("short_long", 10, True, "press_refresh"),
            ("touch", 1, True, "touch_refresh"),
        ):
            tid = self.pull(mode, pages)
            preview = self.preview(target_id=tid)
            self.assertEqual(preview["can_save"], multi)
            result = self.publish(preview, target_id=tid) if multi else self.save(tid, selected_page=2)
            self.assertEqual(result["next_action"], action)
            h = self.pair(tid)
            info = self.guest.get(DEVICE + "manifest?batch=" + result["batch"], headers=h).json()
            self.assertEqual(info["offline_pages"], mode == "short_long" and multi)
            self.assertEqual(info["page_count"] > 1, multi)
            self.assertEqual(bool(info["frames"][0]["controls"]), mode == "touch")
        for w, h in [(400, 300), (300, 400), (296, 128), (128, 296)]:
            tid = self.pull(w=w, h=h, pages=100)
            self.save(tid)
        for method in ("tool", "none", "pull"):
            profile = dict(transport=method, native_width=800, native_height=480, formats=["png_bw"])
            self.assertEqual(
                self.c.post("/api/devices", json=dict(name="X", profile=profile)).status_code, 422
            )

    def test_cache_clear_lru_and_durable_images(self):
        tid = self.pull()
        first = self.preview(target_id=tid)
        self.publish(first, target_id=tid)
        headers = self.pair(tid)
        url = self.guest.get(NEXT, headers=headers).json()["image_url"]
        before = self.guest.get(url, headers=headers).content
        self.assertGreater(self.c.get("/api/usage").json()["cache_bytes"], 0)
        old = first["preview_id"]
        second = self.preview()["preview_id"]
        self.c.get(m2.D + f"preview/{old}/frame?page=1")
        self.assertEqual(next(iter(self.app.state.previews.drafts)), second)
        self.assertEqual(self.post("/api/cache/clear")["cache_bytes"], 0)
        self.assertEqual(self.c.get(m2.D + f"preview/{old}/frame?page=1").status_code, 409)
        self.assertEqual(self.guest.get(url, headers=headers).content, before)
        self.assertEqual(self.c.get(m2.R).json()["total"], 3)

    def archive(self):
        result = self.c.post("/api/backup")
        self.assertEqual(result.status_code, 200)
        return result.content

    def verify(self, data, client=None):
        return (client or self.c).post(
            RESTORE + "/preview", content=data, headers={"Content-Type": "application/zip"}
        )

    def apply(self, plan, client=None, **updates):
        body = {"preview_id": plan["preview_id"], "confirm_replace": True, **updates}
        return (client or self.c).post(RESTORE, json=body)

    def test_restore_empty_database_and_frozen_pruned_version(self):
        tid = self.pull()
        self.save(tid)
        h = self.pair(tid)
        original = self.guest.get(self.guest.get(NEXT, headers=h).json()["image_url"], headers=h).content
        grant = self.post(TARGET + self.tid + "/screen-token")
        group = self.post(
            m2.C,
            dict(
                name="周末",
                items=[dict(recipe_id=i, servings=2, seen_version=1) for i in (3, 1, 2)],
                options=dict(pages=["details", "overview"]),
            ),
        )
        prefs = dict(favorite=True, stars=4, private_notes="私密记录")
        self.assertTrue(self.c.put(m2.R + "/1/preferences", json=prefs).is_success)
        self.assertTrue(m1.M1.update(self, m2.R + "/1", 1, "新版本").is_success)
        scope = dict(scope="all", keep=1, purpose="change_limit")
        confirmation = self.post("/api/history/preview", scope)
        self.assertTrue(
            self.c.put(
                "/api/settings/history", json=dict(keep=1, preview_id=confirmation["preview_id"])
            ).is_success
        )
        self.assertEqual(self.c.get(m2.R + "/1/versions/1").status_code, 404)
        self.assertTrue(
            self.c.put(
                "/api/settings/llm",
                json=dict(
                    base_url="https://mock.invalid/v1", model="sample", api_key="synthetic-only-key-4187"
                ),
            ).is_success
        )
        data = self.archive()
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            self.assertEqual(sorted(z.namelist()), ["manifest.json", "recipeink.db"])
            raw = z.read("recipeink.db")
            for value in [grant["token"], h["X-Device-Token"], "synthetic-only-key-4187", "pbkdf2_sha256"]:
                self.assertNotIn(value.encode(), raw)
        with tempfile.TemporaryDirectory() as tmp:
            other = self.client(create_app(Path(tmp)))
            pwd = dict(password="recipient-only-password")
            other.post(
                "/api/setup",
                json=pwd,
                headers={"X-Setup-Token": Path(tmp, "setup-token").read_text().strip()},
            )
            report = self.verify(data, other).json()
            self.assertEqual((report["current_recipes"], report["recipes"], report["displays"]), (0, 3, 1))
            self.assertEqual(report["warnings"][0]["code"], "key_unavailable")
            self.assertEqual(self.apply(report, other).status_code, 204)
            self.assertEqual(other.get("/api/settings/llm").status_code, 401)
            self.assertTrue(other.post("/api/login", json=pwd).is_success)
            self.assertTrue(other.get("/api/settings/llm").json()["key_unavailable"])
            self.assertEqual(other.get("/api/settings/history").json()["keep"], 1)
            self.assertEqual(other.get(m2.C + "/1").json(), group)
            self.assertEqual(other.get(m2.R + "/1/preferences").json(), prefs)
            self.assertEqual(other.get(NEXT, headers=h).status_code, 401)
            self.assertEqual(other.get("/api/screen/" + grant["token"]).status_code, 401)
            code = other.post(TARGET + tid + "/pair-code").json()["code"]
            token = other.post(DEVICE + "pair", json={"code": code}).json()["token"]
            new = {"X-Device-Token": token}
            url = other.get(NEXT, headers=new).json()["image_url"]
            self.assertEqual(other.get(url, headers=new).content, original)
            prior = next(Path(tmp).glob("before-restore-*.zip"))
            check = self.verify(prior.read_bytes(), other).json()
            self.assertEqual((check["current_recipes"], check["recipes"]), (3, 0))
            self.assertEqual(self.apply(check, other).status_code, 204)
            self.assertEqual(other.get(m2.R).json()["total"], 0)

    def test_restore_confirmation_conflict_session_expiry_and_rollback(self):
        self.save(self.tid)
        data = self.archive()
        self.add(dict(schema_version=1, name="before rollback"))
        report = self.verify(data).json()
        self.assertEqual(self.apply(report, confirm_replace=False).status_code, 422)
        other = self.client()
        other.post("/api/login", json=m1.PASSWORD)
        self.assertEqual(self.apply(report, other).status_code, 410)
        self.assertEqual(self.apply(report).status_code, 409)
        report = self.verify(data).json()
        self.app.state.restores.discard(report["preview_id"])
        self.assertEqual(self.apply(report).status_code, 410)
        for fail in ("backup", "write"):
            report = self.verify(data).json()

            def broken(db):
                db.execute("DELETE FROM display_state")
                db.execute("DELETE FROM sessions")
                raise sqlite3.OperationalError("test rollback")

            target = "make_archive" if fail == "backup" else "replace_rows"
            with patch.object(backup, target, side_effect=OSError() if fail == "backup" else broken):
                self.assertEqual(self.apply(report).status_code, 503)
            self.assertEqual(self.c.get(m2.R).json()["total"], 4)
            self.assertEqual(self.c.get(m2.D + "saved/" + self.tid).status_code, 200)
        report = self.verify(data).json()
        self.add(dict(schema_version=1, name="concurrent edit"))
        self.assertEqual(self.apply(report).status_code, 409)
        self.assertEqual(self.c.get(m2.R).json()["total"], 5)
        report = self.verify(data).json()
        self.assertEqual(self.apply(report).status_code, 204)
        self.assertEqual(self.c.get("/api/usage").status_code, 401)
        self.assertTrue(self.c.post("/api/login", json=m1.PASSWORD).is_success)
        self.assertEqual(self.c.get(m2.R).json()["total"], 3)
        self.assertEqual(self.c.get("/api/usage").json()["cache_bytes"], 0)
        self.assertEqual(self.apply(report).status_code, 410)

    def test_archive_validation_even_with_recomputed_hash(self):
        self.save(self.pull())
        data = self.archive()
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            original, manifest = z.read("recipeink.db"), json.loads(z.read("manifest.json"))

        def bundle(content, name="recipeink.db", checksum=True):
            index = json.loads(json.dumps(manifest))
            index["files"][0]["size"] = len(content)
            if checksum:
                index["files"][0]["sha256"] = hashlib.sha256(content).hexdigest()
            out = io.BytesIO()
            with zipfile.ZipFile(out, "w") as z:
                z.writestr("manifest.json", json.dumps(index))
                z.writestr(name, content)
            return out.getvalue()

        bad = [
            data[:-20],
            b"bad",
            bundle(original, "../outside"),
            bundle(b"bad db"),
            bundle(original + b"!", checksum=False),
        ]
        for query in [
            "CREATE TABLE unexpected(x)",
            "DELETE FROM display_pages WHERE page=1",
            "UPDATE pull_frames SET png=x'00' WHERE page=2",
            "UPDATE devices SET pair_digest=x'01' WHERE rowid=1",
            "UPDATE recipes SET name='mismatch' WHERE id=1",
            "PRAGMA user_version=999",
        ]:
            path = self.folder / "modified.db"
            path.write_bytes(original)
            with closing(sqlite3.connect(path)) as db, db:
                db.execute(query)
            bad.append(bundle(path.read_bytes()))
        for payload in bad:
            self.assertEqual(self.verify(payload).status_code, 422)
        self.assertEqual(self.c.get(m2.R).json()["total"], 3)
        self.assertFalse(list(self.folder.glob(".restore-*")))
        self.assertFalse(list(self.folder.glob("before-restore-*")))

    def test_admin_only_maintenance_and_content_type(self):
        for path in ("/api/backup", "/api/cache/clear"):
            self.assertEqual(self.guest.post(path).status_code, 401)
        self.assertEqual(self.verify(self.archive(), self.guest).status_code, 401)
        self.assertEqual(self.apply({"preview_id": "fake"}, self.guest).status_code, 401)
        self.assertEqual(self.c.post(RESTORE + "/preview", json={}).status_code, 422)
        self.assertEqual(
            self.c.post("/api/backup", headers={"Origin": "https://untrusted.invalid"}).status_code, 403
        )

    def test_m3_upgrade_keeps_private_data_and_is_idempotent(self):
        root = self.folder / "old"
        root.mkdir()
        path = root / "recipeink.db"
        with closing(sqlite3.connect(path)) as db:
            from app.db.schema import initialize_empty

            initialize_empty(db)
            for n in (2, 3, 4):
                db.executescript(next(Path("app/db/migrations").glob(f"{n:03}_*.sql")).read_text())
            with db:
                db.execute("UPDATE settings SET history_limit=9")
        for _ in range(2):
            create_app(root)
        self.assertEqual(len(list(root.glob("recipeink.v4-*.db"))), 1)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 6)
            self.assertEqual(db.execute("SELECT history_limit FROM settings").fetchone()[0], 9)
