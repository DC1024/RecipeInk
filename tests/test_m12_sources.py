"""Offline provider boundary and packaging checks. All credentials are synthetic."""
import io
import json
import secrets
import unittest
import zipfile
from pathlib import Path

import httpx

from tests import test_m3 as m3, test_m8 as m8
from tools.package_m5 import ROOT, members


class ProviderBoundary(unittest.TestCase):
    setUp = m3.M3.setUp
    restart = m3.M3.restart
    client = m3.M3.client
    configure = m3.M3.configure
    search = m3.M3.search
    save = m8.Workflow.save
    archive = m8.Workflow.archive

    def test_live_key_rotation_and_removal_without_fallback(self):
        self.configure()
        path = self.keys / "cocktaildb.key"
        keys = [secrets.token_hex(16) for _ in range(2)]
        observed = []

        def record(request):
            self.assertEqual(request.url.host, "www.thecocktaildb.com")
            self.assertNotIn("Authorization", request.headers)
            observed.append(request.url.path.split("/")[-2])
            return httpx.Response(200, json={"drinks": None})

        self.mock.override = record
        with self.assertLogs("httpx", level="INFO") as log:
            results = []
            for key in keys:
                path.write_text(key + "\n")
                results.append(self.search(provider="cocktaildb"))
            path.unlink()
            results.append(self.search(provider="cocktaildb"))
        self.assertEqual(observed, keys)
        self.assertEqual(results[-1]["warnings"][0]["code"], "cocktaildb_unconfigured")
        with zipfile.ZipFile(io.BytesIO(self.archive())) as z:
            public = json.dumps(results).encode() + str(log.output).encode() + z.read("recipeink.db")
        for marker in (*keys, m3.KEY):
            self.assertNotIn(marker.encode(), public)

    def test_explicit_failure_never_uses_model(self):
        self.configure()
        cases = [
            (401, 401, "public_unavailable"),
            (429, 429, "public_limit"),
            (httpx.ReadTimeout, 504, "public_timeout"),
            (httpx.ConnectError, 503, "public_unavailable"),
        ]
        for index, (failure, status, code) in enumerate(cases, 1):
            def respond(request):
                self.assertEqual(request.url.host, "www.thecocktaildb.com")
                if isinstance(failure, int):
                    return httpx.Response(failure, text="synthetic-response-detail")
                raise failure("synthetic-response-detail")

            self.mock.override = respond
            reply = self.c.post(m3.LOOKUP, json=dict(query="教父", provider="cocktaildb"))
            self.assertEqual((reply.status_code, reply.json()["code"]), (status, code))
            self.assertNotIn("synthetic-response-detail", reply.text)
            self.assertEqual(len(self.mock.requests), index)

    def test_local_vs_explicit_model_payload(self):
        self.configure()
        doc = dict(m8.DOC, name="library-marker")
        self.c.post(m3.LIB, json=doc).raise_for_status()
        self.c.put(m3.LIB + "/1/preferences", json=dict(private_notes="private-marker")).raise_for_status()
        self.save([dict(m8.T, target="dictionary-marker")])
        for source in ("auto", "house", "pack", "cocktaildb"):
            self.search("unknown-drink", provider=source, allow_web=False)
        self.assertFalse(self.mock.requests)
        self.search("iced coffee", provider="model", description="user-input", allow_web=False)
        request, = self.mock.requests
        self.assertEqual(request.url.host, "model.invalid")
        self.assertEqual(request.headers["authorization"], "Bearer " + m3.KEY)
        payload = json.loads(request.content)
        self.assertNotIn("tools", payload)
        query = json.loads(payload["messages"][-1]["content"])
        self.assertEqual(query["description"], "user-input")
        self.assertLessEqual(set(query), {"query", "category", "method", "description"})
        for marker in ("library-marker", "private-marker", "dictionary-marker", "testfixture", m3.KEY):
            self.assertNotIn(marker, str(request.url) + request.content.decode())


class Distribution(unittest.TestCase):
    def test_release_files_match_application(self):
        from app import __version__ as version
        self.assertEqual(json.loads((ROOT / "contracts/openapi.m13.json").read_text())["info"]["version"], version)
        for path, template in (
            ("compose.yaml", "image: recipeink:{}"),
            ("README.md", "/releases/tag/v{}"),
            ("website/index.html", "/releases/tag/v{}"),
            ("docs/install.md", "RecipeInk-{}-linux-amd64.tar.gz"),
            ("docs/release-notes.md", "ghcr.io/dc1024/recipeink:{}"),
            ("CHANGELOG.md", "## {} "),
            (".github/workflows/ci.yml", "org.opencontainers.image.version={}"),
            (".github/workflows/ci.yml", "RecipeInk-{}-linux-$ARCH.tar.gz"),
        ):
            self.assertIn(template.format(version), (ROOT / path).read_text(), path)
        self.assertIn("contracts/openapi.m13.json", (ROOT / ".github/workflows/release.yml").read_text())
        licenses = (ROOT / "docs/runtime-licenses.txt").read_text().splitlines()
        for requirement in (ROOT / "requirements.txt").read_text().splitlines():
            if "==" in requirement:
                self.assertIn(requirement, licenses)

    def test_private_files_excluded_and_notices_present(self):
        files = {p.relative_to(ROOT).as_posix() for p in members()}
        self.assertTrue({"LICENSE", "app/resources/fonts/COPYRIGHT", "docs/runtime-licenses.txt",
                         "website/assets/FONT-LICENSE.txt", "docs/m12.md", "CHANGELOG.md", "NOTICE.md",
                         "website/assets/table.svg", "tools/ink/latte.svg", "app/web/ink/latte.png"} <= files)
        self.assertFalse(any(file.endswith(".webp") for file in files))
        for file in files:
            self.assertNotIn(Path(file).name, ("setup-token", ".env", "model.fernet", "cocktaildb.key"))
            self.assertFalse(file.endswith((".key", ".pem", ".db", ".fernet")))
        rules = (ROOT / ".dockerignore").read_text().splitlines()
        for pattern in ("**/*.key", "**/*.fernet", "**/.env*", "**/setup-token", "**/keys/**"):
            self.assertIn(pattern, rules)
