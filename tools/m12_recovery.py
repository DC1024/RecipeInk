"""Cold-copy rehearsal. Old releases exist on amd64 only. No existing volume is accepted."""
import inspect
import json
import secrets
import time

from tools.m12_install import docker

REGISTRY = "ghcr.io/dc1024/recipeink@sha256:"
BASELINES = {
    "M7": "3fb8202a8a75dc984332bb0b5edfa77d850b7e7fc4493dd303f09041feb5490b",
    "M8": "8600c3347a22635b99463f047fe8d6d3c0eb9236c6464ccb18b135bb76999fe4",
    "M9": "74bd9772c5d8969200d12de787840b19b840eb205ceae91f19fac6a9048b71d3",
}
CURRENT = REGISTRY + "a00a1aa2cc7fa2619ea37705da0ec88d9cb6b3d557b6c35da9d98c0c08db58ba"


def rehearse(stage, version):
    import base64
    import hashlib
    import json
    import os
    import secrets
    import shutil
    import sqlite3
    from contextlib import closing
    from pathlib import Path

    from fastapi.testclient import TestClient
    from app.main import create_app

    def sha(raw):
        return hashlib.sha256(raw).hexdigest()

    roots = (Path("/data"), Path("/keys"))
    target = stage if stage in ("source", "rollback") else "trial"
    if stage == "upgrade":
        for directory in roots:
            for fork in ("trial", "rollback"):
                shutil.copytree(directory / "source", directory / fork)
    data, vault = [p / target for p in roots]
    os.environ["RECIPEINK_VAULT_DIR"] = str(vault)
    ref = data / "ref.json"
    first = stage == "source"
    with TestClient(create_app(data), headers={"X-RecipeInk": "1"}) as c:
        def api(path, body=None, method=None, **kwargs):
            r = c.request(method or ("GET" if body is None else "POST"), "/api/" + path,
                          json=body, **kwargs)
            assert r.is_success, (path, r.status_code)
            return r.json() if r.content else None

        if first:
            password = dict(password=secrets.token_urlsafe(20))
            api("setup", password, headers={"X-Setup-Token": (data / "setup-token").read_text().strip()})
            doc = dict(schema_version=1, name="试制", base_servings=1,
                       ingredients=[dict(name="Gin", amount="1 1/2", unit="oz")],
                       illustration=dict(gray4=base64.b64encode(bytes(range(256)) * 128).decode()))
            if version != "M7":
                term = dict(scope="ingredient", source="Gin", target="琴酒", measure="liquid")
                api("settings/dictionary", dict(revision=0, glossary=dict(schema_version=1, terms=[term])), "PUT")
                api("packs", dict(pack=json.loads(Path("app/web/packs/tea.json").read_text())))
            if version == "M9":
                doc = api("localize", dict(doc=doc))["doc"]
                assert doc["original_lines"]
            selection = dict(api("recipes", doc), servings=1)
            api("recipes/1/preferences", dict(private_notes="synthetic note", favorite=True), "PUT")
            api("collections", dict(name="Test", items=[dict(recipe_id=1, servings=1, seen_version=1)],
                                    options=dict(pages=["overview"])))
            tid = api("devices", dict(name="Test", profile=dict(transport="browser", formats=["html"],
                      input="touch", native_width=800, native_height=480)))["id"]
            plan = dict(target_id=tid, items=[selection], pages=["overview"])
            preview = api("display/preview", plan)
            api("display/current", dict(plan, preview_id=preview["preview_id"]))
            for n in range(1, 5):
                api("recipes/1", dict(expected_version=n, doc=dict(doc, notes=f"rev {n+1}")), "PUT")
            api("settings/llm", dict(base_url="https://synthetic.invalid/v1", model="test",
                api_key=secrets.token_urlsafe(24)), "PUT")
            archive = c.post("/api/backup")
            assert archive.is_success
            (data / "source.zip").write_bytes(archive.content)
        else:
            password, original = json.loads(ref.read_text())
            api("login", password)
            tid = original["tid"]
        saved = api("display/saved/" + tid)
        png = c.post("/api/display/saved/export", json=dict(target_id=tid, batch=saved["batch"],
                     output="png", page=1))
        assert png.is_success and png.content.startswith(b"\x89PNG")
        assert api("recipes/1/versions")["total"] == 3
        assert c.get("/api/recipes/1/versions/1").status_code == 404
        assert api("recipes/1")["doc"]["notes"] == "rev 5"
        assert api("recipes/1/preferences")["private_notes"] == "synthetic note"
        assert api("settings/llm")["key_suffix"]
        live = (stage not in ("source", "rollback"))
        with closing(sqlite3.connect(data / "recipeink.db")) as db:
            assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
            assert not db.execute("PRAGMA foreign_key_check").fetchall()
            revision = db.execute("PRAGMA user_version").fetchone()[0]
            assert revision == (5 if version == "M7" and not live else 6)
            tables = ["recipe_versions", "recipes", "recipe_preferences", "collections", "collection_items",
                      "devices", "display_state", "display_batches", "display_items", "display_pages", "settings"]
            if version != "M7":
                tables += ["custom_dictionary", "offline_packs"]
            content = {t: db.execute(f"SELECT * FROM {t} ORDER BY rowid").fetchall() for t in tables}
        state = dict(tid=tid, png=sha(png.content), rows=sha(repr(content).encode()),
                     counts={k: len(v) for k, v in content.items()})
        if first:
            ref.write_text(json.dumps([password, state]))
        else:
            assert state == original, "Cold copy changed persisted content"
        if stage == "restart2":
            plan = c.post("/api/restore/preview", content=(data / "source.zip").read_bytes(),
                          headers={"Content-Type": "application/zip"})
            assert plan.is_success, plan.status_code
            assert plan.json()["packs"] == plan.json()["terms"] == int(version != "M7")
            assert not plan.json()["warnings"]
            api("recipes", dict(schema_version=1, name="trial only"))
        print(json.dumps(dict(stage=stage, revision=revision, rows=state["rows"], counts=state["counts"],
                              png=state["png"])))


READ_ONLY = """
import sqlite3
from pathlib import Path
from app.db.schema import migrate
path = Path("/data/source/recipeink.db")
assert path.is_file()
try:
    migrate(path)
except (OSError, sqlite3.OperationalError):
    with sqlite3.connect("file:/data/source/recipeink.db?mode=ro&immutable=1", uri=True) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 5
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    print("Read-only migration refused, original revision 5 intact")
else:
    raise AssertionError("Read-only copy should not migrate")
"""


def main():
    if not __debug__ or docker("info", "-f", "{{.Architecture}}") != "x86_64":
        raise RuntimeError("Use native amd64 Linux with assertions enabled")
    for version, digest in BASELINES.items():
        old = REGISTRY + digest
        print(version, old, flush=True)
        volumes = []
        try:
            mounts = []
            for path in ("data", "keys"):
                name = docker("volume", "create", "m12-" + secrets.token_hex(12))
                volumes.append(name)
                mounts += ["-v", f"{name}:/{path}"]
            for stage in ("source", "upgrade", "restart1", "restart2", "rollback"):
                image = old if stage in ("source", "rollback") else CURRENT
                code = inspect.getsource(rehearse) + f"\nrehearse({stage!r}, {version!r})\n"
                if stage == "upgrade" and version == "M7":
                    print(docker("run", "--rm", "-i", "--network", "none", "--read-only",
                                 "-v", volumes[0] + ":/data:ro", CURRENT, "python", "-", data=READ_ONLY))
                start = time.monotonic()
                out = docker("run", "--rm", "-i", "--network", "none", "--read-only", *mounts,
                             image, "python", "-", data=code)
                print(json.dumps(dict(json.loads(out), elapsed_s=round(time.monotonic()-start, 2))), flush=True)
        finally:
            for volume in volumes:
                docker("volume", "rm", volume)


if __name__ == "__main__":
    main()
