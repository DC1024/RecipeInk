"""Only use independent synthetic installations. Never point these tests at an existing directory."""
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
import hashlib
import os
from pathlib import Path
import threading
import time
import unittest
from unittest.mock import patch

from app import restore_cleanup as rc
from tests import test_m3 as m3, test_m4 as m4

CLEAN = "/api/restore/cleanup"
REVIEW = CLEAN + "/preview"


def abandoned(folder, content=b"synthetic", *, expired=True):
    """Drop only the fixture's file descriptors to mimic the end of a worker."""
    task = rc.Task(folder)
    with task.new(rc.DATABASE) as out:
        out.write(content)
    task.seal(hashlib.sha256(content).hexdigest(),
              datetime.now(UTC) + timedelta(seconds=-60 if expired else 600))
    for fd in task.owned.values():
        os.close(fd)
    os.close(task.fd)
    assert (Path(task.name) / rc.MARK).is_file()
    return Path(task.name)


@unittest.skipUnless(rc.supported(), "Local POSIX lease support required")
class Cleanup(unittest.TestCase):
    setUp = m3.M3.setUp
    client = m3.M3.client
    restart = m3.M3.restart
    verify = m4.Workflows.verify
    archive = m4.Workflows.archive
    apply = m4.Workflows.apply

    def plan(self):
        response = self.c.post(REVIEW)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def confirm(self, plan, client=None, **extra):
        return (client or self.c).post(CLEAN, json=dict(
            {"preview_id": plan["preview_id"], "confirm_delete": True}, **extra))

    def test_admin_origin_exact_scope_expiration_and_replay(self):
        old = abandoned(self.data)
        protected = self.data / "before-restore-archive.zip"
        protected.write_bytes(self.archive())
        original = protected.read_bytes()
        fresh = abandoned(self.data, expired=False)
        self.assertEqual(self.guest.post(REVIEW).status_code, 401)
        self.assertEqual(self.c.post(REVIEW, headers={"Origin": "https://other.invalid"}).status_code, 403)
        plan = self.plan()
        self.assertEqual((plan["tasks"], plan["bytes"], plan["skipped"], plan["backups"]), (1, 9, 1, 1))
        self.assertNotIn(str(self.data), str(plan))
        self.assertTrue(old.is_dir())
        self.assertEqual(self.confirm(plan, self.guest).status_code, 401)
        session = self.client()
        session.post("/api/login", json=m3.PASSWORD).raise_for_status()
        self.assertEqual(self.confirm(plan, session).status_code, 410)
        for arg in (False, 1, "true", None):
            self.assertEqual(self.confirm(plan, confirm_delete=arg).status_code, 422)
        self.assertEqual(self.confirm(plan, path="../../recipeink.db").status_code, 422)
        self.assertEqual(self.confirm(plan, preview_id="../../recipeink.db").status_code, 422)
        with patch.object(rc, "time") as clock:
            clock.monotonic.return_value = time.monotonic() + rc.REVIEW_TTL + 1
            self.assertEqual(self.confirm(plan).status_code, 410)
        self.assertTrue(old.exists())
        plan = self.plan()
        later = abandoned(self.data)
        self.assertEqual(self.confirm(plan).json(), dict(removed=1, bytes=9, skipped=0, errors=0))
        self.assertEqual(self.confirm(plan).status_code, 410)
        self.assertFalse(old.exists())
        self.assertTrue(later.exists() and fresh.exists())
        self.assertEqual(protected.read_bytes(), original)

    def test_reject_links_unsealed_forged_and_malformed_records(self):
        old = self.data / ".restore-legacy"
        old.mkdir()
        (old/rc.DATABASE).write_bytes(b"personal data")
        anchor = self.root / "sentinel"
        anchor.write_bytes(b"keep")
        foreign = self.root/"outside"
        foreign.mkdir()
        (foreign / rc.DATABASE).write_bytes(b"outside")
        (self.data/(".restore-"+"a"*32)).symlink_to(foreign, target_is_directory=True)
        for name in (rc.DATABASE, rc.MARK):
            for method in ("hard", "symbolic"):
                f = abandoned(self.data)/name
                f.unlink()
                f.hardlink_to(anchor) if method == "hard" else f.symlink_to(anchor)
        forged = abandoned(self.data)
        (forged/rc.MARK).write_bytes(bytes(40))
        (abandoned(self.data)/"rollback.zip").write_bytes(b"rollback")
        (abandoned(self.data)/"private.txt").write_bytes(b"private")
        renamed = abandoned(self.data)
        renamed.rename(self.data/(".restore-"+"b"*32))
        plan = self.plan()
        self.assertEqual((plan["tasks"], plan["skipped"]), (0, 10))
        self.assertEqual(self.confirm(plan).status_code, 410)
        self.assertEqual(anchor.read_bytes(), b"keep")
        self.assertEqual((foreign/rc.DATABASE).read_bytes(), b"outside")
        self.assertEqual((old/rc.DATABASE).read_bytes(), b"personal data")

    def test_recheck_changes_links_and_reacquired_lease_on_confirm(self):
        changed, link, busy, extra, swapped = [abandoned(self.data) for _ in range(5)]
        plan = self.plan()
        self.assertEqual(plan["tasks"], 5)
        (changed/rc.DATABASE).write_bytes(b"synthetic")
        (link/rc.DATABASE).unlink()
        (link/rc.DATABASE).symlink_to(self.path)
        (extra/"before-restore-keep.zip").write_bytes(b"keep")
        swapped.rename(self.root / "away")
        swapped.symlink_to(self.root / "away", target_is_directory=True)
        fd = os.open(busy, rc.DIR)
        try:
            rc.exclusive(fd)
            result = self.confirm(plan).json()
            self.assertEqual((result["removed"], result["skipped"]), (0, 5))
        finally:
            os.close(fd)
        self.assertEqual((extra/"before-restore-keep.zip").read_bytes(), b"keep")
        self.assertTrue(self.path.exists() and (link/rc.DATABASE).is_symlink())
        self.assertTrue(all((p/rc.DATABASE).exists() for p in (changed, busy, extra, swapped)))

    def test_partial_failure_retry_and_missing_key_fail_closed(self):
        old, good = abandoned(self.data), abandoned(self.data)
        plan = self.plan()
        keyfile = self.keys / rc.KEY
        keyfile.rename(self.keys/"saved")
        self.assertEqual(self.confirm(plan).status_code, 503)
        self.assertEqual(self.plan()["tasks"], 0)
        (self.keys/"saved").rename(keyfile)
        plan = self.plan()
        unlink = os.unlink

        def faulty(name, *, dir_fd):
            if name == rc.DATABASE and os.fstat(dir_fd).st_ino == old.stat().st_ino:
                raise PermissionError()
            unlink(name, dir_fd=dir_fd)

        # Mock the deletion primitive without changing platform feature detection.
        with patch.object(rc, "supported", return_value=True), patch.object(os, "unlink", faulty):
            self.assertEqual(self.confirm(plan).json(), dict(removed=1, bytes=9, skipped=0, errors=1))
        self.assertTrue(old.exists())
        self.assertFalse(good.exists())
        self.assertEqual(self.confirm(self.plan()).json()["removed"], 1)
        self.assertEqual(self.plan()["tasks"], 0)

    def test_concurrent_restore_and_concurrent_confirmation(self):
        zip_data = self.archive()
        old = abandoned(self.data)
        current = self.verify(zip_data).json()
        # Even a wall-clock jump past expiration cannot override a live lease.
        with patch.object(rc, "time") as clock:
            clock.time.return_value = time.time()+3600
            clock.monotonic.side_effect = time.monotonic
            plan = self.plan()
        self.assertEqual((plan["tasks"], plan["skipped"]), (1, 1))
        entered, release = threading.Event(), threading.Event()
        inspect = rc.inspect

        def block(*args):
            entered.set()
            assert release.wait(15)
            return inspect(*args)

        with ThreadPoolExecutor(1) as pool, patch.object(rc, "inspect", block):
            job = pool.submit(self.confirm, plan)
            try:
                self.assertTrue(entered.wait(5))
                for result in (self.verify(zip_data), self.apply(current), self.confirm(plan), self.c.post(REVIEW)):
                    self.assertEqual((result.status_code, result.json()["code"]), (409, "restore_busy"))
            finally:
                release.set()
            self.assertEqual(job.result().json()["removed"], 1)
        self.assertFalse(old.exists())
        self.assertEqual(self.apply(current).status_code, 204)

    def test_active_cleanup_does_not_touch_swapped_or_unowned_files(self):
        task = rc.Task(self.data)
        with task.new(rc.DATABASE) as f:
            f.write(b"owned")
        folder = Path(task.name)
        (folder/rc.DATABASE).unlink()
        (folder/rc.DATABASE).write_bytes(b"other")
        (folder/"rollback.zip").write_bytes(b"backup")
        task.cleanup()
        task.cleanup()
        self.assertEqual((folder/rc.DATABASE).read_bytes(), b"other")
        self.assertEqual((folder/"rollback.zip").read_bytes(), b"backup")
