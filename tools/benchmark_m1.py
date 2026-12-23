"""Local M1 query timings. Exercise the HTTP app in process, without any listener."""
import json
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app
from tools.benchmark import measure, populate


def run():
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        app = create_app(directory)
        with closing(sqlite3.connect(directory / "recipeink.db")) as db:
            populate(db, 1000)
        with TestClient(app) as client:
            def request(path):
                result = client.get(path)
                result.raise_for_status()
                return result.content

            request("/api/recipes")
            return {
                "stage": "M1",
                "scope": "TestClient · 1000 recipes with 3 versions each · one local sample",
                "production_acceptance": False,
                "list": measure(lambda i: request("/api/recipes?limit=25"), 200),
                "keyword": measure(lambda i: request("/api/recipes?q=牛奶&limit=25"), 200),
                "detail": measure(lambda i: request(f"/api/recipes/{i+1}"), 200),
            }


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
