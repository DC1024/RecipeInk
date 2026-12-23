"""Local HTTP timings for a five-page pull and a private backup round trip."""

import json
import os
import platform
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import create_app
from tests.test_examples import fixture
from tools.benchmark import measure, populate

NEXT = "/api/device/next"


def run():
    web = Path(__file__).resolve().parents[1] / "app" / "web"
    report = dict(
        stage="M4",
        production_acceptance=False,
        python=platform.python_version(),
        system=platform.system(),
        machine=platform.machine(),
        sqlite=sqlite3.sqlite_version,
        scope="Local TestClient, SQLite and response bodies. Excludes network and physical screens. "
        "Each maintenance operation is timed once.",
        web_bytes=sum(f.stat().st_size for f in web.rglob("*") if f.is_file()),
    )
    with (
        tempfile.TemporaryDirectory() as folder,
        patch.dict(
            os.environ,
            {"RECIPEINK_SETUP_TOKEN": "", "RECIPEINK_VAULT_DIR": str(Path(folder) / "vault")},
        ),
    ):
        root = Path(folder)
        app = create_app(root)
        with TestClient(app, headers={"X-RecipeInk": "1"}) as client:

            def post(url, **options):
                return client.post("/api/" + url, **options).raise_for_status()

            def timed(name, url, **options):
                start = time.perf_counter_ns()
                res = post(url, **options)
                report[name + "_ms"] = round((time.perf_counter_ns() - start) / 1e6, 3)
                return res

            password = dict(password="only-for-local-timing")
            post(
                "setup",
                json=password,
                headers={"X-Setup-Token": (root / "setup-token").read_text().strip()},
            )
            with closing(sqlite3.connect(root / "recipeink.db")) as db:
                populate(db, 1000)
            items = [
                dict(post("recipes", json=doc).json(), servings=2 if i == 0 else 1)
                for i, doc in enumerate(fixture("party")["docs"])
            ]
            profile = dict(
                transport="pull",
                native_width=800,
                native_height=480,
                input="touch",
                interactive_controls=True,
                local_pages=10,
                atomic_batch=True,
                formats=["png_bw"],
                wake="manual",
            )
            target = post("devices", json=dict(name="sample", profile=profile)).json()["id"]
            plan = dict(target_id=target, items=items, pages=["overview", "prep", "details"])
            preview = post("display/preview", json=plan).json()
            post("display/current", json=dict(plan, preview_id=preview["preview_id"]))
            code = post(f"devices/{target}/pair-code").json()["code"]
            token = post("device/pair", json={"code": code}).json()["token"]
            device = {"X-Device-Token": token}
            client.cookies.clear()
            response = client.get(NEXT, headers=device).raise_for_status()
            ref = response.json()
            assert ref["page_count"] == 5
            conditional = dict(device, **{"If-None-Match": response.headers["etag"]})

            def read(url, headers, status):
                res = client.get(url, headers=headers)
                assert res.status_code == status
                return res.content

            for label, url, headers, status in (
                ("next", NEXT, device, 200),
                ("unchanged", NEXT, conditional, 304),
                ("manifest", ref["manifest_url"], device, 200),
                ("first_page", ref["image_url"], device, 200),
            ):
                read(url, headers, status)
                report[label] = measure(lambda _: read(url, headers, status), 50)

            post("login", json=password)
            data = timed("export", "backup").content
            report["archive_bytes"] = len(data)
            post("recipes", json=dict(schema_version=1, name="after export"))
            result = timed(
                "verify", "restore/preview", content=data, headers={"Content-Type": "application/zip"}
            ).json()
            assert result["current_recipes"] == 1004
            assert result["recipes"] == 1003 and result["versions"] == 3003 and result["displays"] == 1
            report.update(
                recipes=result["recipes"], versions=result["versions"], pages=ref["page_count"]
            )
            timed(
                "replace", "restore", json=dict(preview_id=result["preview_id"], confirm_replace=True)
            )
            assert client.get(NEXT, headers=device).status_code == 401
            assert client.get("/api/recipes").json()["total"] == 1003
            assert len(list(root.glob("before-restore-*.zip"))) == 1
    return report


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
