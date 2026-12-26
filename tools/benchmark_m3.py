"""Measure local provider mapping and candidate serialization with no external requests."""
import asyncio
import json
import platform
from pathlib import Path
from tempfile import TemporaryDirectory

from app.api.models import ModelConfig, Search
from app.search.remote import Remote
from app.search.service import SearchService
from app.search.settings import ModelSettings
from tests.search_mock import Simulator
from tools.benchmark import measure


def run():
    web = Path(__file__).resolve().parents[1] / "app" / "web"
    report = dict(stage="M3", production_acceptance=False, python=platform.python_version(),
                  system=platform.system(), machine=platform.machine(),
                  scope="In-process provider routing, mock responses, validation and JSON serialization. "
                        "Excludes HTTP server, network, model inference, database and rendering.",
                  web_bytes=sum(f.stat().st_size for f in web.rglob("*") if f.is_file()))
    config = ModelConfig(base_url="https://model.invalid/v1", model="recipe-test", web_enabled=True)
    with TemporaryDirectory() as tmp, asyncio.Runner() as runner:
        mock = Simulator()
        service = SearchService(Remote(mock.transport), ModelSettings(Path(tmp)))
        service.settings.cocktail_key = lambda: "testfixture"
        for label, query, mode, count in (
            ("cocktail", Search(query="教父"), "web", 1),
            ("model", Search(query="冰拿铁", allow_web=False), "knowledge", 2),
            ("fallback", Search(query="饮品", category="cocktail"), "knowledge", 2),
        ):
            def process(_):
                mock.requests.clear()
                result = runner.run(service.candidates(query, config, None))
                assert len(result.candidates) == count
                assert all(c.doc.source.mode == mode for c in result.candidates)
                return result.model_dump_json().encode()

            process(None)
            report[label] = measure(process, 100)
    return report


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=2))

