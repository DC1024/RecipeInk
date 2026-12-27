"""Additional post-crash checks executed inside the original isolated M13 large-data runner."""
import hashlib
import http.client
import json
import os
import time
import zipfile
from contextlib import closing
from pathlib import Path


def verify(probe):
    from m5_probe import API, CLOCK, DATA, log
    assert __debug__ and os.environ["RI_TEST_CONTAINER"] == "isolated" and DATA == Path("/data")
    state = json.loads(probe.STATE.read_text())
    c = API()
    c.api("login", state["password"])
    cleanup = "restore/cleanup"

    def hashes(files):
        result = []
        for file in files:
            with file.open("rb") as fp:
                result.append(hashlib.file_digest(fp, "sha256").hexdigest())
        return result

    files = sorted(DATA.glob("before-restore-*.zip"))
    assert len(files) == 4
    before = hashes(files)
    for file in files:
        with zipfile.ZipFile(file) as z:
            assert z.testzip() is None
    dirs = list(DATA.glob(".restore-*"))
    sizes = [(p/"recipeink.db").stat().st_size for p in dirs]
    assert len(sizes) == 3 and sum(sizes) > 750*1024**2
    early = c.api(cleanup+"/preview", {})
    assert early["tasks"] + early["skipped"] == 3 and early["backups"] == 4
    assert early["skipped"] >= 1
    # Wait out the real production TTL, even if the last interrupted task just started.
    wait = max(0, max((p/".recipeink-owned-v1").stat().st_mtime for p in dirs)+603-time.time())
    assert wait < 610
    log("waiting_for_expiry", wait_s=round(wait, 3), early_skipped=early["skipped"],
        bytes=sum(sizes), backups_sha256=before)
    time.sleep(wait)
    assert probe.fingerprint() == state["expected"]
    start = CLOCK()
    plan = c.api(cleanup+"/preview", {})
    assert plan["tasks"] == 3 and plan["bytes"] == sum(sizes) and plan["backups"] == 4
    assert all(p.exists() for p in dirs)
    requested = dict(preview_id=plan["preview_id"], confirm_delete=True)
    report = c.api(cleanup, requested)
    assert report == dict(removed=3, bytes=sum(sizes), skipped=0, errors=0)
    elapsed = CLOCK()-start
    c.fetch("/api/"+cleanup, requested, expect=410)
    assert not list(DATA.glob(".restore-*")) and c.api(cleanup+"/preview", {})["tasks"] == 0
    after = hashes(files)
    assert before == after and probe.fingerprint() == state["expected"]
    log("reclaimed", bytes_before=sum(sizes), bytes_after=0, elapsed_s=round(elapsed, 3),
        backups_sha256=after, replay=410, removed=report["removed"])
    # Roll back from an actual retained archive via the same upload and confirm HTTP endpoints.
    probe.ARCHIVE = files[-1]
    plan = probe.transfer(c, upload=True)
    assert plan["recipes"] == plan["current_recipes"] + 1
    body = dict(preview_id=plan["preview_id"], confirm_replace=True)
    start = CLOCK()
    with closing(http.client.HTTPConnection("127.0.0.1", 8100, timeout=240)) as conn:
        conn.request("POST", "/api/restore", json.dumps(body), c.headers)
        res = conn.getresponse()
        assert res.status == 204 and not res.read()
    c.fetch("/api/usage", expect=401)
    c.api("login", state["password"])
    assert c.api("recipes")["total"] == plan["recipes"]
    elapsed = CLOCK()-start
    assert probe.fingerprint() == state["before"]
    assert not list(DATA.glob(".restore-*")) and hashes(files) == before
    safety = list(DATA.glob("before-restore-*.zip"))
    assert len(safety) == 5
    log("rolled_back", elapsed_s=round(elapsed, 3), retained=len(files), safety_count=len(safety),
        recipes=plan["recipes"], restored_sha256=state["before"])
