"""Authenticated M3 HTTP workflow tests. No real provider, key or production database."""
import asyncio
import json
import os
import secrets
import sqlite3
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from app.main import create_app
from app.db.schema import initialize_empty
from tests.search_mock import Simulator, reply, variant

LLM = "/api/settings/llm"
LOOKUP = "/api/search"
CAPTURE = "/api/recipes/capture"
LIB = "/api/recipes"
HEADERS = {"X-RecipeInk": "1"}
PASSWORD = dict(password="local-test-only")
KEY = secrets.token_urlsafe(24) + "1784"
CONFIG = dict(base_url="https://model.invalid/v1", model="recipe-test", web_enabled=True, api_key=KEY)


class M3(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = self.root / "data"
        self.keys = self.root / "vault"
        self.path = self.data / "recipeink.db"
        env = patch.dict(os.environ, {"RECIPEINK_SETUP_TOKEN": "", "RECIPEINK_VAULT_DIR": str(self.keys)})
        env.start()
        self.addCleanup(env.stop)
        self.keys.mkdir()
        (self.keys / "cocktaildb.key").write_text("testfixture")
        self.mock = Simulator()
        self.restart(initial=True)

    def restart(self, initial=False):
        self.app = create_app(self.data, search_transport=self.mock.transport)
        self.guest = self.client()
        self.c = self.client()
        if initial:
            token = (self.data / "setup-token").read_text().strip()
            self.assertEqual(self.c.post("/api/setup", json=PASSWORD,
                                         headers={"X-Setup-Token": token}).status_code, 201)
        else:
            self.assertTrue(self.c.post("/api/login", json=PASSWORD).is_success)

    def client(self):
        c = TestClient(self.app, headers=HEADERS)
        self.addCleanup(c.close)
        return c

    def configure(self, **kw):
        response = self.c.put(LLM, json={**CONFIG, **kw})
        self.assertEqual(response.status_code, 204, response.text)

    def search(self, query="教父", **kw):
        response = self.c.post(LOOKUP, json=dict(query=query, **kw))
        self.assertEqual(response.status_code, 200, response.text[:200])
        return response.json()

    def test_guest_permissions_missing_key_and_local_library(self):
        for method, path, body in [("GET", LLM, None), ("PUT", LLM, CONFIG), ("GET", LLM+"/models", None),
                                   ("POST", LLM+"/test", None), ("POST", LOOKUP, {"query": "教父"}),
                                   ("POST", CAPTURE, dict(request_id="a", candidate_id="c", doc=variant()["doc"]))]:
            res = self.guest.request(method, path, json=body)
            self.assertEqual(res.status_code, 401)
        self.assertEqual(self.search("手冲")["warnings"][0]["code"], "model_missing")
        self.assertEqual(self.search(allow_web=False)["candidates"], [])
        self.assertEqual(self.c.post(LLM+"/test").json()["code"], "model_missing")
        self.assertEqual(self.c.post(LIB, json=dict(schema_version=1, name="自制")).status_code, 201)
        self.assertEqual(self.c.get(LIB, params={"q": "自制"}).json()["total"], 1)
        self.assertFalse(self.mock.requests)
        self.assertEqual(list(self.keys.iterdir()), [self.keys / "cocktaildb.key"])

    def test_optional_public_key_missing_invalid_or_disabled_never_contacts_provider(self):
        key = self.keys / "cocktaildb.key"
        key.unlink()
        for content in (None, b"", b"a/b", b"xx\nkey", b"x" * 260):
            if content is not None:
                key.write_bytes(content)
            self.assertIsNone(self.app.state.search.settings.cocktail_key())
        result = self.search(provider="cocktaildb")
        self.assertEqual(result["candidates"], [])
        self.assertEqual(result["warnings"][0]["code"], "cocktaildb_unconfigured")
        self.assertTrue(self.search("莫吉托", provider="auto", allow_web=False)["candidates"])
        key.write_text("testfixture")
        self.assertEqual(self.search(provider="cocktaildb", allow_web=False)["warnings"][0]["code"], "web_disabled")
        self.assertFalse(self.mock.requests)

    def test_public_key_only_reaches_fixed_provider_and_not_logs_or_document(self):
        paths = []

        def inspect(request):
            paths.append(request.url.path)
            self.assertEqual(request.url.host, "www.thecocktaildb.com")
            self.assertNotIn("authorization", request.headers)
            return httpx.Response(200, json={"drinks": None})

        self.mock.override = inspect
        with self.assertLogs("httpx", level="INFO") as log:
            self.search(provider="cocktaildb")
            self.mock.override = None
            result = self.search(provider="cocktaildb")
        self.assertEqual(paths, ["/api/json/v1/testfixture/search.php"])
        self.assertTrue(result["candidates"])
        self.assertNotIn("testfixture", json.dumps(result) + str(log.output))
        self.mock.override = lambda request: httpx.Response(200, json={"drinks": None, "echo": "testfixture"})
        reply = self.c.post(LOOKUP, json={"query": "教父", "provider": "cocktaildb"})
        self.assertEqual(reply.status_code, 422)
        self.assertNotIn("testfixture", reply.text)

    def test_cocktail_alias_hydration_edit_capture_and_immutable_source(self):
        item = self.search()["candidates"][0]
        self.assertEqual(self.mock.requests[0].url.params["s"], "Godfather")
        self.assertEqual(self.mock.requests[1].url.params["i"], "11475")
        self.assertEqual(item["missing_keys"], ["ice_type", "ice_count", "stir_count", "stir_seconds"])
        doc = item["doc"]
        self.assertEqual(doc["name"], "教父")
        self.assertIsNone(doc["base_servings"])
        self.assertEqual(doc["ingredients"][0]["amount"], "35")
        self.assertTrue(any(p["key"] == "glass" for p in doc["params"]))
        self.assertEqual(self.c.get(LIB).json()["total"], 0)
        doc["source"] = {"origin": "llm", "mode": "knowledge", "url": "https://fake.invalid"}
        doc["params"].append(dict(key="stir_count", value=0))
        body = dict(request_id="request1", candidate_id=item["candidate_id"], doc=doc)
        other = self.client()
        other.post("/api/login", json=PASSWORD)
        self.assertEqual(other.post(CAPTURE, json=body).status_code, 410)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.c.post(CAPTURE, json=body), range(2)))
        for response in results:
            self.assertEqual(response.json(), dict(recipe_id=1, version=1))
        self.assertEqual(self.c.get(LIB).json()["total"], 1)
        saved = self.c.get(LIB+"/1").json()["doc"]
        self.assertEqual(saved["params"][-1]["value"], 0)
        self.assertEqual(saved["source"]["origin"], "public_api")
        self.assertEqual(saved["source"]["mode"], "web")
        self.assertIn("11475", saved["source"]["url"])
        self.assertTrue(saved["source"]["queried_at"])
        self.assertEqual(self.c.get(LIB+"?origin=public_api").json()["total"], 1)
        restarted = TestClient(create_app(self.data, search_transport=self.mock.transport), headers=HEADERS)
        self.addCleanup(restarted.close)
        restarted.cookies.update(self.c.cookies)
        self.assertEqual(restarted.post(CAPTURE, json=body).json(), dict(recipe_id=1, version=1))
        self.assertEqual(restarted.post(CAPTURE, json={**body, "doc": dict(doc, name="changed")}).status_code, 409)
        self.assertEqual(restarted.post(CAPTURE, json={**body, "candidate_id": "forged"}).status_code, 409)

    def test_admin_key_ciphertext_persistence_mask_clear_and_retarget(self):
        self.configure()
        public_settings = self.c.get(LLM)
        self.assertNotIn(KEY, public_settings.text)
        self.assertEqual(public_settings.json()["key_suffix"], "1784")
        self.assertEqual((self.keys/"model.fernet").stat().st_mode & 0o777, 0o600)
        with closing(sqlite3.connect(self.path)) as db:
            config, encrypted = db.execute("SELECT llm_config,llm_secret_ciphertext FROM settings").fetchone()
            self.assertNotIn(KEY, config)
            self.assertNotIn(KEY.encode(), encrypted)
        self.restart()
        self.configure(base_url=CONFIG["base_url"]+"/", model="other", api_key=None)
        self.assertTrue(self.c.post(LLM+"/test").json()["reachable"])
        self.assertEqual(self.mock.requests[-1].headers["Authorization"], "Bearer "+KEY)
        self.assertLessEqual(json.loads(self.mock.requests[-1].content)["max_tokens"], 32)
        self.configure(base_url="http://localhost:11434/v1", model=None, api_key=None)
        self.assertIsNone(self.c.get(LLM).json()["key_suffix"])
        self.assertEqual(self.c.get(LLM+"/models").json()["names"], ["recipe-test", "barista"])
        self.assertNotIn("Authorization", self.mock.requests[-1].headers)
        self.assertEqual(self.c.post(LLM+"/test").json()["code"], "model_missing")
        self.configure()
        self.configure(clear_key=True, api_key=None)
        self.assertIsNone(self.c.get(LLM).json()["key_suffix"])
        self.c.post(LLM+"/test")
        self.assertNotIn("Authorization", self.mock.requests[-1].headers)
        for file in self.data.iterdir():
            self.assertNotIn(KEY.encode(), file.read_bytes())

    def test_lost_protection_key_is_reported_no_plaintext_retry(self):
        self.configure()
        (self.keys/"model.fernet").rename(self.keys/"unmounted")
        self.assertTrue(self.c.get(LLM).json()["key_unavailable"])
        self.assertEqual(self.c.post(LLM+"/test").json()["code"], "key_unavailable")
        self.assertFalse(self.mock.requests)
        self.assertEqual(self.search()["candidates"][0]["doc"]["source"]["origin"], "public_api")
        self.configure(api_key="new-key-after-replacement")
        self.assertTrue(self.c.post(LLM+"/test").is_success)

    def test_endpoint_validation_redirects_and_no_key_in_public_requests(self):
        for url in ("https://user:pw@example.org", "file:///etc/hosts", "https://unknown.invalid?key=a",
                    "https://a.invalid/#x", "https://{WorkspaceId}.invalid", "https://x.invalid:99999",
                    "https://x.invalid/" + "甲"*260):
            self.assertEqual(self.c.put(LLM, json=dict(CONFIG, base_url=url)).status_code, 422)
        self.configure()
        self.search()
        self.assertTrue(all("authorization" not in r.headers for r in self.mock.requests))
        self.mock.override = lambda r: httpx.Response(307, headers={"Location": "https://elsewhere.invalid"})
        self.assertEqual(self.c.post(LLM+"/test").status_code, 503)
        self.assertEqual(len(self.mock.requests), 3)

    def test_knowledge_only_and_no_private_data(self):
        self.configure(web_protocol="qwen")
        self.c.post(LIB, json=dict(schema_version=1, name="DO_NOT_SHARE_LIBRARY"))
        self.c.put(LIB+"/1/preferences", json=dict(private_notes="DO_NOT_SHARE_NOTES"))
        result = self.search(allow_web=False)
        self.assertEqual(len(self.mock.requests), 1)
        request = self.mock.requests[-1]
        data = json.loads(request.content)
        self.assertNotIn("enable_search", data)
        self.assertNotIn("web_search_options", data)
        self.assertNotIn(b"DO_NOT_SHARE", request.content)
        self.assertEqual(result["candidates"][0]["doc"]["source"]["mode"], "knowledge")
        self.configure(web_enabled=False)
        self.search()
        self.assertEqual(len(self.mock.requests), 2)
        self.assertNotIn("enable_search", json.loads(self.mock.requests[-1].content))

    def test_public_empty_timeout_and_model_downgrade(self):
        self.configure()
        result = self.search("饮品", category="cocktail")
        self.assertEqual(result["warnings"][0]["code"], "public_empty")
        self.assertEqual(len(result["candidates"]), 2)
        def fail(request):
            if request.url.host == "www.thecocktaildb.com":
                raise httpx.ReadTimeout("timeout")
            return reply([variant()])
        self.mock.override = fail
        result = self.search()
        self.assertEqual(result["warnings"][0]["code"], "public_timeout")
        self.assertEqual(result["candidates"][0]["doc"]["source"]["mode"], "knowledge")

    def test_web_evidence_not_model_claims(self):
        self.configure(web_protocol="qwen")
        row = variant()
        row["doc"]["source"] = dict(origin="public_api", mode="web", url="https://claimed.invalid")
        self.mock.override = lambda r: reply([row])
        result = self.search("咖啡")
        self.assertTrue(json.loads(self.mock.requests[0].content)["enable_search"])
        source = result["candidates"][0]["doc"]["source"]
        self.assertEqual((source["mode"], source["url"]), ("knowledge", None))
        self.assertEqual(result["warnings"][0]["code"], "web_unverified")
        url = "https://source.invalid/coffee"
        self.mock.override = lambda r: reply([row], search_info={"search_results": [
            {"url": "javascript:bad"}, {"url": url}]})
        result = self.search("咖啡")
        source = result["candidates"][0]["doc"]["source"]
        self.assertEqual((source["mode"], source["url"]), ("web", url))
        self.assertIsNone(self.search("咖啡", allow_web=False)["candidates"][0]["doc"]["source"]["url"])
        self.configure(web_protocol="openai")
        def annotated(req):
            self.assertEqual(json.loads(req.content)["web_search_options"], {})
            payload = reply([row]).json()
            payload["choices"][0]["message"]["annotations"] = [
                {"type": "url_citation", "url_citation": {"url": url}}]
            return httpx.Response(200, json=payload)
        self.mock.override = annotated
        self.assertEqual(self.search("咖啡")["candidates"][0]["doc"]["source"]["mode"], "web")

    def test_shape_limits_partial_invalid_and_empty(self):
        self.configure()
        bad = variant()
        bad["doc"]["params"] = [dict(key="unknown_slot", value=1)]
        self.mock.override = lambda r: reply([bad, variant()])
        result = self.search("coffee")
        self.assertEqual(len(result["candidates"]), 1)
        self.assertEqual(result["warnings"][0]["code"], "partial_results")
        for value in ("{}","not JSON",[variant()]*4,[bad]):
            self.mock.override = lambda r: reply(value)
            res = self.c.post(LOOKUP, json={"query": "coffee"})
            self.assertEqual((res.status_code, res.json()["code"]), (422, "remote_format"))
        self.assertEqual(self.c.get(LIB).json()["total"], 0)

    def test_validate_choice_boolean_nested_steps_and_query(self):
        self.configure()
        for doc in (dict(params=[{"key": "ice_type", "value": "made_up"}]),
                    dict(params=[{"key": "chill_glass", "value": "yes"}]),
                    dict(steps=[{"seq": 2, "text": "bad seq"}]),
                    dict(components=[{"name": "base", "recipe_id": 31}])):
            row = variant()
            row["doc"].update(doc)
            self.mock.override = lambda r: reply([row])
            self.assertEqual(self.c.post(LOOKUP, json={"query": "coffee"}).status_code, 422)
        self.mock.override = lambda r: reply([])
        self.assertEqual(self.search("coffee")["candidates"], [])
        for data in ({"query": " "}, {"query": "x"*201}, {"query": "abc", "description": "a"*801}):
            self.assertEqual(self.c.post(LOOKUP, json=data).status_code, 422)

    def test_status_codes_and_limits(self):
        self.configure()
        for status, expected, code in [(401,401,"remote_auth"), (403,401,"remote_auth"),
                                       (429,429,"remote_limit"), (504,504,"remote_timeout"),
                                       (500,503,"remote_unavailable")]:
            self.mock.override = lambda r: httpx.Response(status, text=KEY)
            res = self.c.post(LOOKUP, json={"query": "coffee"})
            self.assertEqual((res.status_code, res.json()["code"]), (expected, code))
            self.assertNotIn(KEY, res.text)
        self.assertEqual(self.c.post(LOOKUP, json={"query": "coffee"}).json()["code"], "search_limit")
        self.assertEqual(len(self.mock.requests), 5)
        self.assertTrue(self.c.post(LIB, json=dict(schema_version=1, name="仍可手填")).is_success)
        self.assertEqual(self.c.get(LIB).json()["total"], 1)

    def test_size_timeouts_reject_duplicate_keys_and_expiry(self):
        self.configure()
        self.mock.override = lambda r: httpx.Response(200, content=b"x"*524289)
        self.assertEqual(self.c.post(LOOKUP, json={"query":"coffee"}).json()["code"], "remote_size")
        self.mock.override = lambda r: reply('[{"doc":{},"doc":{}}]')
        self.assertEqual(self.c.post(LOOKUP, json={"query":"coffee"}).json()["code"], "remote_format")
        self.mock.override = None
        self.assertEqual(self.c.post(LOOKUP, json={"query":"timeout"}).status_code, 504)
        item = self.search()["candidates"][0]
        with patch("app.search.service.monotonic", return_value=1e15):
            data = dict(candidate_id=item["candidate_id"], request_id="r", doc=item["doc"])
            self.assertEqual(self.c.post(CAPTURE, json=data).status_code, 410)
        self.assertEqual(self.c.get(LIB).json()["total"], 0)

    def test_no_write_lock_while_searching_and_logout_ends_request(self):
        self.configure(timeout_s=3)
        started, release = threading.Event(), threading.Event()
        async def slow(request):
            started.set()
            await asyncio.to_thread(release.wait, 3)
            return reply([variant()])
        self.app.state.search.remote.transport = httpx.MockTransport(slow)
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(self.c.post, LOOKUP, json={"query":"coffee"})
            self.assertTrue(started.wait(2))
            writer = self.client()
            writer.cookies.update(self.c.cookies)
            self.assertEqual(writer.post(LIB, json=dict(schema_version=1, name="手填")).status_code, 201)
            self.assertEqual(writer.post("/api/logout").status_code, 204)
            release.set()
            self.assertEqual(future.result().status_code, 401)

    def test_m2_to_m3_upgrade(self):
        old = self.root / "old"
        old.mkdir()
        path = old / "recipeink.db"
        with closing(sqlite3.connect(path)) as db:
            initialize_empty(db)
            for name in ["002_confirmations.sql", "003_display.sql"]:
                db.executescript((Path(__file__).parents[1]/"app/db/migrations"/name).read_text())
            with db:
                db.execute("INSERT INTO recipes(id,name,current_version) VALUES(1,'M2',1)")
                db.execute("""INSERT INTO recipe_versions(recipe_id,version,doc)
                           VALUES(1,1,'{"schema_version":1,"name":"M2"}')""")
        for _ in range(2):
            with TestClient(create_app(old)) as client:
                self.assertEqual(client.get(LIB+"/1").json()["doc"]["name"], "M2")
        backups = list(old.glob("recipeink.v3-*.db"))
        self.assertEqual(len(backups), 1)
        for p, rev in ((backups[0], 3), (path, 6)):
            with closing(sqlite3.connect(p)) as db:
                self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], rev)
                self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")


    def test_rate_window_and_probe_quota_are_independent(self):
        self.configure()
        with patch("app.auth.monotonic") as clock:
            clock.return_value = 100.0
            for _ in range(5):
                self.assertEqual(self.c.post(LOOKUP, json={"query": "empty"}).status_code, 200)
                self.assertTrue(self.c.get(LLM+"/models").is_success)
                self.assertTrue(self.c.post(LLM+"/test").is_success)
            clock.return_value = 159.9
            self.assertEqual(self.c.post(LOOKUP, json={"query": "empty"}).json()["code"], "search_limit")
            self.assertEqual(self.c.get(LLM+"/models").json()["code"], "probe_limit")
            self.assertEqual(len(self.mock.requests), 15)
            clock.return_value = 160
            self.assertTrue(self.c.get(LLM+"/models").is_success)
            self.assertEqual(self.search("empty")["candidates"], [])

    def test_model_step_suggestions_preserve_unknown_values(self):
        self.configure()
        row = {"variant_label": "搅拌版", "doc": {"name": "教父", "steps": [
            {"seq": 1, "text": "倒入杯中，加冰后搅拌。", "params": [{"key": "stir_seconds", "value": 0}]}]}}
        self.mock.override = lambda r: reply([row])
        item = self.search(allow_web=False)["candidates"][0]
        self.assertEqual(item["missing_keys"], ["method", "ice_type", "ice_count", "stir_count"])
        self.assertEqual(item["doc"]["params"], [])
        self.assertEqual(item["doc"]["steps"][0]["params"][0]["unit"], "s")
        self.assertIsNone(item["doc"]["base_servings"])
        row["doc"]["steps"][0] = {"seq": 1, "text": "不要加冰，不要搅拌。"}
        self.assertEqual(self.search(allow_web=False)["candidates"][0]["missing_keys"], ["method"])
        row["doc"]["steps"][0]["params"] = [{"key": "glass", "value": "杯"}]
        self.assertEqual(self.c.post(LOOKUP, json={"query": "教父", "allow_web": False}).status_code, 422)

    def test_transport_timeout_malformed_responses_and_redaction(self):
        self.configure(timeout_s=1)
        async def delayed(request):
            await asyncio.sleep(3)
            return reply([])
        with patch.object(self.app.state.search.remote, "transport", httpx.MockTransport(delayed)):
            self.assertEqual(self.c.post(LLM+"/test").json()["code"], "remote_timeout")
        for data in (b'{"data":[{"id":"\\ud801"}]}', b'{"value":1e400}',
                     json.dumps({"data": [{"id": KEY}]}).encode()):
            self.mock.override = lambda r: httpx.Response(200, content=data)
            result = self.c.get(LLM+"/models")
            self.assertEqual(result.json()["code"], "remote_format")
            self.assertNotIn(KEY, result.text)

