"""Rehearse M3/M4 to M5 on cold volume copies. Uses only locally available images."""

import argparse
import inspect
import json
from contextlib import closing
from pathlib import Path

from tools.acceptance_m5 import docker
from tools.m5_probe import API


def check(stage, old):
    import hashlib
    import io
    import os
    import secrets
    import sqlite3
    import time
    import zipfile
    from pathlib import Path

    assert os.environ["RI_TEST_CONTAINER"] == "isolated"
    root = Path(os.environ["RECIPEINK_DATA"])
    assert root.parent == Path("/data") and root.name in ("original", "trial", "rollback")
    c = API()
    for _ in range(200):
        try:
            if json.loads(c.fetch("/healthz"))["ready"]:
                break
        except OSError:
            time.sleep(0.1)
    else:
        raise TimeoutError("health check failed")
    first = stage == "source"
    target = stage in ("upgrade", "restart")
    if first:
        assert c.api("recipes")["total"] == 0
        password = secrets.token_urlsafe(24)
        c.api(
            "setup",
            dict(password=password),
            extra={"X-Setup-Token": (root / "setup-token").read_text().strip()},
        )
        doc = dict(
            schema_version=1,
            name="冰咖啡 Cold brew",
            base_servings=1,
            ingredients=[dict(name="牛奶", amount="120", unit="ml")],
        )
        c.api("recipes", doc)
        c.api("recipes/1", dict(expected_version=1, doc=dict(doc, notes="V2")), "PUT")
        c.api("recipes/1/preferences", dict(favorite=True, private_notes="test-private"), "PUT")
        key = secrets.token_urlsafe(24)
        c.api(
            "settings/llm", dict(base_url="https://model.invalid/v1", model="test", api_key=key), "PUT"
        )
        tid = c.api(
            "devices",
            dict(
                name="test",
                profile=dict(
                    transport="browser",
                    formats=["html"],
                    native_width=800,
                    native_height=480,
                    input="touch",
                ),
            ),
        )["id"]
        plan = dict(
            target_id=tid,
            items=[dict(recipe_id=1, version=1, servings=2)],
            pages=["overview", "details"],
            start_page=2,
        )
        preview = c.api("display/preview", plan)
        assert preview["can_save"]
        batch = c.api("display/current", dict(plan, preview_id=preview["preview_id"]))["batch"]
        token = c.api(f"devices/{tid}/screen-token", {})["token"]
        ref = dict(password=password, token=token, tid=tid, batch=batch, suffix=key[-4:])
        if old == "m4":
            z = c.fetch("/api/backup", {})
            with zipfile.ZipFile(io.BytesIO(z)) as archive:
                assert archive.testzip() is None
            (root / "old.zip").write_bytes(z)
    else:
        ref = json.loads((root / "test.json").read_text())
        c.api("login", dict(password=ref["password"]))
    total = c.api("recipes")["total"]
    assert total == (2 if stage == "restart" else 1)
    assert c.api("recipes/1/versions")["total"] == 2
    assert c.api("recipes/1")["doc"]["notes"] == "V2"
    assert c.api("recipes/1/preferences")["private_notes"] == "test-private"
    assert c.api("recipes?q=%E7%89%9B%E5%A5%B6")["total"] == 1
    assert c.api("settings/llm")["key_suffix"] == ref["suffix"]
    saved = c.api("display/saved/" + ref["tid"])
    assert saved["batch"] == ref["batch"] and saved["start_page"] == 2
    screen = API().api("screen/" + ref["token"])
    assert screen["batch"] == ref["batch"] and screen["start_page"] == 2
    png = c.fetch(
        "/api/display/saved/export",
        dict(target_id=ref["tid"], batch=ref["batch"], output="png", page=2),
    )
    digest = hashlib.sha256(png).hexdigest()
    if first:
        (root / "test.json").write_text(json.dumps(dict(ref, png=digest)))
    else:
        assert digest == ref["png"]
    with closing(sqlite3.connect(root / "recipeink.db")) as db:
        revision = db.execute("PRAGMA user_version").fetchone()[0]
        assert revision == (5 if target or old == "m4" else 4)
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
    copies = list(root.glob("recipeink.v4-*.db"))
    assert len(copies) == int(old == "m3" and target)
    if copies:
        with closing(sqlite3.connect(copies[0])) as db:
            assert db.execute("PRAGMA user_version").fetchone()[0] == 4
            assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    if stage == "upgrade":
        if old == "m4":
            preview = c.api(
                "restore/preview",
                (root / "old.zip").read_bytes(),
                extra={"Content-Type": "application/zip"},
            )
            assert preview["versions"] == 2 and not preview["warnings"]
        c.api("recipes", dict(schema_version=1, name="After upgrade"))
    print(
        json.dumps(
            dict(
                stage=stage,
                old=old,
                revision=revision,
                recipes=total,
                versions=2,
                frozen_page_sha256=digest,
                pre_migration_copies=len(copies),
                consistent=True,
            )
        )
    )


def copy_volumes():
    import os
    import shutil
    from pathlib import Path

    assert os.environ["RI_TEST_CONTAINER"] == "isolated"
    for root in [Path("/data"), Path("/keys")]:
        for name in ("trial", "rollback"):
            shutil.copytree(root / "original", root / name)


def exercise(old):
    base = "recipeink:" + old
    images = {
        name: json.loads(docker("image", "inspect", name))[0]["Id"] for name in (base, "recipeink:m5")
    }
    flags = [
        "--read-only",
        "--network",
        "none",
        "--security-opt",
        "no-new-privileges",
        "--cap-drop",
        "ALL",
    ]
    holder = docker("create", *flags, "-v", "/data", "-v", "/keys", images[base]).strip()
    flags.extend(["--volumes-from", holder, "-e", "RI_TEST_CONTAINER=isolated"])
    stages = []
    try:
        for name, tag, checks in [
            ("original", base, ("source",)),
            ("trial", "recipeink:m5", ("upgrade", "restart")),
            ("rollback", base, ("rollback",)),
        ]:
            cid = docker(
                "run",
                "-d",
                *flags,
                "-e",
                f"RECIPEINK_DATA=/data/{name}",
                "-e",
                f"RECIPEINK_VAULT_DIR=/keys/{name}",
                images[tag],
            ).strip()
            try:
                for stage in checks:
                    if stage == "restart":
                        docker("restart", "--time", "5", cid)
                    source = (
                        "import json, http.client, time\nfrom contextlib import closing\nCLOCK=time.monotonic\n"
                        + inspect.getsource(API)
                        + "\n"
                        + inspect.getsource(check)
                        + f"\ncheck({stage!r},{old!r})\n"
                    )
                    stages.append(json.loads(docker("exec", "-i", cid, "python", "-", input=source)))
            finally:
                docker("stop", "--time", "5", cid)
                docker("container", "rm", cid)
            if name == "original":
                docker(
                    "run",
                    "--rm",
                    "-i",
                    *flags,
                    images[base],
                    "python",
                    "-",
                    input=inspect.getsource(copy_volumes) + "\ncopy_volumes()\n",
                )
        return dict(images=images, stages=stages)
    finally:
        docker("container", "rm", "-v", holder)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("old", choices=["m3", "m4"])
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    with args.out.open("x") as report:
        json.dump(exercise(args.old), report, indent=2)
        report.write("\n")
