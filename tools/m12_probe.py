"""Smoke client sent over stdin to disposable release containers. Never print credentials."""
import json
import ssl
import time
from pathlib import Path

import httpx


def probe(action, password, token=None, previous=None):
    tls = action == "proxy"
    origin = "https://recipeink.test:8443" if tls else "http://127.0.0.1:8100"
    options = dict(base_url=origin, timeout=10, trust_env=False,
                   verify=ssl.create_default_context(cafile="/cert.pem") if tls else True)
    credentials = dict(password=password)
    with httpx.Client(headers={"Origin": origin}, **options) as c:
        for _ in range(60):
            try:
                if c.get("/healthz").json()["ready"]:
                    break
            except httpx.ConnectError:
                pass
            time.sleep(.25)
        else:
            raise RuntimeError("Startup timed out")

        if action == "restart":
            assert c.post("/api/login", json=credentials).is_success
            tid, batch = previous
            assert c.get("/api/recipes").json()["total"] == 1
            assert c.get("/api/display/saved/" + tid).json()["batch"] == batch
            return "persisted"

        def post(path, data=None):
            r = c.post("/api/" + path, json=data)
            if not r.is_success:
                raise RuntimeError(f"{path.split('/')[0]} returned {r.status_code}")
            return r.json() if r.content else None

        assert c.get("/api/recipes").json()["total"] == 0
        headers = {"X-Setup-Token": token or Path("/data/setup-token").read_text().strip()}
        assert c.post("/api/setup", headers=headers, json=credentials).status_code == 201
        assert not c.post("/api/setup", headers=headers, json=credentials).is_success
        if not tls:
            assert not Path("/data/setup-token").exists()
        else:
            assert c.post("/api/login", headers={"Origin": "http://recipeink.test:8443"},
                          json=credentials).status_code == 403
            cookie = c.post("/api/login", json=credentials).headers["set-cookie"].lower()
            assert all(flag in cookie for flag in ("secure", "httponly", "samesite=strict"))
        candidate = post("search", dict(query="冰拿铁", provider="house", allow_web=False))["candidates"][0]
        ref = post("recipes/capture", dict(request_id="install12", candidate_id=candidate["candidate_id"],
                                           doc=candidate["doc"]))
        target = post("devices", dict(name="M12", profile=dict(native_width=800, native_height=480,
                      transport="browser", formats=["html"], input="touch")))
        tid = target["id"]

        def save(count):
            plan = dict(items=[dict(ref, servings=count)], target_id=tid, pages=["overview"])
            preview = post("display/preview", plan)
            assert preview["can_save"]
            return post("display/current", dict(plan, preview_id=preview["preview_id"]))["batch"]

        first = save(1)
        if not tls:
            return [tid, first]
        route = "devices/" + tid
        grant = post(route + "/screen-token")
        assert grant["url"] == origin + "/screen/" + grant["token"]
        path = "/api/screen/" + grant["token"]
        with httpx.Client(**options) as reader:
            assert reader.get(grant["url"]).is_success
            assert reader.get(path).json()["batch"] == first
            with reader.stream("GET", path + "/events") as s:
                lines = (line for line in s.iter_lines() if line)
                assert next(lines) == "data: update"
                second = save(2)
                assert second != first and next(lines) == "data: update"
                assert reader.get(path).json()["batch"] == second
            with reader.stream("GET", path + "/events") as s:
                lines = (line for line in s.iter_lines() if line)
                assert next(lines) == "data: update"
                post(route + "/revoke", dict(scope="screen"))
                assert next(lines) == "event: revoked"
            assert reader.get(path).status_code == reader.get(path + "/events").status_code == 401
        return "proxy ok"
