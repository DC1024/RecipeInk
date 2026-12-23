"""Local uncached M2 PNG measurements. Runs only against a temporary database."""
import json
import platform
import os
from unittest.mock import patch
import resource
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient

from app.main import create_app
from tests.test_examples import fixture
from tools.benchmark import measure, populate, SIZES


def run():
    result = dict(stage="M2", scope="In-process TestClient, one selection, new layout and PNG per request",
                  production_acceptance=False, machine=platform.machine(), system=platform.system(),
                  python=platform.python_version(), render={})
    with TemporaryDirectory() as tmp:
        with patch.dict(os.environ, {"RECIPEINK_SETUP_TOKEN": ""}):
            app = create_app(tmp)
        with closing(sqlite3.connect(Path(tmp, "recipeink.db"))) as db:
            populate(db, 1000)
        with TestClient(app, headers={"X-RecipeInk": "1"}) as client:
            def post(path, body, **headers):
                response = client.post("/api/"+path, json=body, headers=headers)
                response.raise_for_status()
                return response.json()

            token = Path(tmp, "setup-token").read_text().strip()
            post("setup", {"password": "benchmark-only"}, **{"X-Setup-Token": token})
            docs = fixture("party")["docs"]
            items = [dict(post("recipes", doc), servings=2 if i == 0 else 1) for i, doc in enumerate(docs)]
            for w, h in SIZES:
                target = post("devices", dict(name="temporary", profile=dict(
                    native_width=w, native_height=h, transport="browser", formats=["html"], input="touch")))
                def render(i):
                    body = dict(target_id=target["id"], items=[dict(items[0], servings=i % 9 + 1)],
                                selected_page=1)
                    preview = post("display/preview", body)
                    assert preview["can_save"] and len(preview["pages"]) == 1
                    frame = client.get(f"/api/display/preview/{preview['preview_id']}/frame?page=1")
                    frame.raise_for_status()
                    return frame.content

                first = measure(render, 1)
                measurements = measure(render, 30)
                measurements["first_ms"] = first["p50_ms"]
                party = post("display/preview", dict(target_id=target["id"], items=items,
                                                     pages=["overview", "prep", "details"]))
                measurements["party_pages"] = len(party["pages"])
                result["render"][f"{w}x{h}"] = measurements
            result["draft_bytes"] = app.state.previews.usage()
            result["web_bytes"] = sum(f.stat().st_size for f in Path("app/web").glob("*") if f.is_file())
            if platform.system() == "Linux":
                result["test_process_peak_mib"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 2)
    return result


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))

