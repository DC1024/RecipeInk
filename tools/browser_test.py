"""Scripted Chromium acceptance run on a temporary loopback-only application."""
import argparse
import json
import os
from unittest.mock import patch
import shutil
import socket
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import uvicorn
from playwright.sync_api import sync_playwright

from app.main import create_app


@contextmanager
def server(directory, *, search_transport=None, cocktail_fixture=False):
    if cocktail_fixture and search_transport is not None:
        key = Path(directory, "secrets", "cocktaildb.key")
        key.parent.mkdir(exist_ok=True)
        key.write_text("testfixture")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        url = "http://127.0.0.1:" + str(sock.getsockname()[1])
        with patch.dict(os.environ, {"RECIPEINK_SETUP_TOKEN": "", "RECIPEINK_VAULT_DIR": ""}):
            instance = uvicorn.Server(uvicorn.Config(create_app(directory, search_transport=search_transport), log_level="warning"))
        thread = threading.Thread(target=instance.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(150):
                if instance.started:
                    break
                time.sleep(.02)
            assert instance.started
            yield url
        finally:
            instance.should_exit = True
            thread.join(8)


def run(captures):
    with tempfile.TemporaryDirectory() as root, server(root) as url, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"), headless=True)
        context = browser.new_context(locale="zh-CN", viewport={"width": 1280, "height": 860})
        page = context.new_page()
        page.set_default_timeout(4000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        console_errors = []
        page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)

        def shot(name, width=1280, height=860):
            page.set_viewport_size({"width": width, "height": height})
            page.wait_for_timeout(100)
            if captures:
                captures.mkdir(exist_ok=True, parents=True)
                page.screenshot(path=captures / (name + ".png"))
            overflow = page.evaluate("document.documentElement.scrollWidth - innerWidth")
            assert overflow < 2, (name, overflow)
            print(name, page.title(), flush=True)

        def at(key):
            return page.locator('[data-field="' + key + '"]')

        def add(key):
            page.locator('[data-add="' + key + '"]').click()

        try:
            page.goto(url)
            page.wait_for_selector("#access")
            shot("setup")
            shot("setup-mobile", 390, 844)
            page.fill('[name=token]', Path(root, "setup-token").read_text().strip())
            for key in ("password", "confirm"):
                page.fill("[name="+key+"]", "testing-123")
            page.click("#access button")
            page.wait_for_selector(".empty")
            shot("empty-mobile", 390, 844)
            shot("empty")
            page.locator('a[href="/new"]').first.click()
            at("name").fill("冰手冲")
            at("name_en").fill("Iced pour over")
            at("category").select_option("coffee")
            at("base_servings").fill("1")
            page.click('[data-tag=pour_over]')
            page.click('[data-tag=iced]')
            at("params.0.value").fill("15")
            at("params.1.value").fill("150")
            at("params.2.value").fill("1:12")
            assert "粉水比" in page.locator("#ratio-hint").inner_text()
            at("params.2.value").fill("1:10")
            assert not page.locator("#ratio-hint").inner_text()
            add("ingredients")
            at("ingredients.0.name").fill("咖啡粉")
            page.locator('[data-item="ingredients.0"] summary').click()
            at("ingredients.0.param_key").select_option("dose_g")
            page.evaluate("scrollTo(0,0)")
            shot("editor")
            shot("editor-mobile", 390, 844)
            for i, grams in enumerate(["30", "60", "60"]):
                add("steps")
                at(f"steps.{i}.text").fill(["闷蒸", "绕圈", "中心"][i])
                at(f"steps.{i}.start_s").fill(str([0, 30, 70][i]))
                at(f"steps.{i}.water_add_g").fill(grams)
            assert "150 g" in page.locator('[data-sum="2"]').inner_text()
            at("steps.1.water_add_g").fill("")
            assert "累计" not in page.locator('[data-sum="2"]').inner_text()
            at("steps.1.water_add_g").fill("60")
            at("steps.2.water_total_g").fill("100")
            assert "不一致" in page.locator('[data-sum="2"]').inner_text()
            at("steps.2.water_total_g").fill("")
            shot("timeline", 390, 844)
            page.click("#toggle")
            assert "累计 150 g" in page.locator("#draft").inner_text()
            page.click("#editor [type=submit]")
            page.wait_for_selector("#personal")
            shot("detail-mobile", 390, 844)
            shot("detail")
            page.check("[name=favorite]")
            page.select_option("[name=stars]", "5")
            page.fill("[name=private_notes]", "M1 私密测试")
            page.click("#personal button")
            page.wait_for_selector("#notice:not(:empty)")
            assert "不含私人笔记" in page.locator("#exportNotice").inner_text()
            with page.expect_download() as shared:
                page.click("a[download]")
            exported = shared.value.path().read_text()
            assert "M1 私密测试" not in exported and "private_notes" not in exported
            page.click('nav a[href="/?favorite=true"]')
            page.wait_for_selector(".card")
            shot("favorites")
            page.click(".card")
            page.click('a[href$="/edit"]')
            at("name").fill("冰手冲 · 修订")
            page.click("#editor [type=submit]")
            page.wait_for_selector("#personal")
            page.click('a[href$="/history"]')
            page.click("[data-version='1']")
            page.wait_for_selector("#restore")
            shot("history")
            page.click("#restore")
            page.click("dialog [type=submit]")
            page.wait_for_selector("#personal")
            assert "V3" in page.locator(".titleline").inner_text()
            page.click('nav a[href="/settings"]')
            page.fill("#limit input", "1")
            page.click("#limit .primary")
            page.wait_for_selector("dialog[open]")
            shot("cleanup", 390, 844)
            page.click("dialog [type=submit]")
            page.wait_for_selector("dialog", state="hidden")
            page.goto(url + "/")
            page.wait_for_selector(".card")
            for fixture in ["godfather", "complex_tea"]:
                doc = json.loads((Path(__file__).resolve().parents[1] /
                                  f"tests/fixtures/{fixture}.json").read_text())["doc"]
                page.set_input_files("#file", {"name": "test.json", "mimeType": "application/json",
                    "buffer": json.dumps({"schema_version": 1, "doc": doc}).encode()})
                page.click("dialog [type=submit]")
                page.wait_for_selector("#personal")
                with page.expect_download() as download:
                    page.click("a[download]")
                package = json.loads(download.value.path().read_text())
                assert package["doc"]["name"] == doc["name"]
                assert "private_notes" not in json.dumps(package)
                page.goto(url + "/")
                page.wait_for_selector(".card")
            shot("library")
            shot("library-phone", 390, 844)
            shot("library-narrow", 320, 720)
            page.fill("#q", "威士忌")
            page.locator(".card").nth(1).wait_for(state="detached")
            page.click(".card")
            page.click('a[href$="/edit"]')
            page.wait_for_selector("#missing")
            assert "4" in page.locator("#missing").inner_text()
            at("params.3.value").fill("0")
            assert "3" in page.locator("#missing").inner_text()
            at("params.3.value").fill("")
            assert "4" in page.locator("#missing").inner_text()
            at("params.3.value").fill("0")
            at("name").fill("保留我的编辑")
            # Simulate another editor submitting first.
            changed = context.request.put(url+"/api/recipes/2",
                data={"expected_version": 1, "doc": {"name": "另一次修改", "schema_version": 1}},
                headers={"X-RecipeInk": "1"})
            assert changed.status == 200
            page.click("#editor [type=submit]")
            page.wait_for_selector("dialog[open]")
            assert at("name").input_value() == "保留我的编辑"
            shot("conflict", 390, 844)
            page.click("dialog [type=submit]")
            page.wait_for_selector("#personal")
            assert "保留我的编辑" in page.locator("h1").inner_text()
            assert "0 次" in page.locator(".read").inner_text()
            page.click("#delete")
            page.click("dialog [type=submit]")
            page.wait_for_selector(".card")
            page.goto(url + "/settings")
            page.wait_for_selector("#locale")
            page.click("#language")
            page.wait_for_selector("#locale")
            assert "Settings" in page.locator("h1").inner_text()
            shot("settings-en", 390, 844)
            page.click("#logout")
            page.wait_for_selector(".card")
            page.click(".card")
            page.wait_for_selector(".read")
            assert not page.locator("#personal").count()
            assert "M1 私密测试" not in page.content()
            assert all("M1 私密测试" not in message for message in console_errors)
            assert not errors, errors
        except Exception:
            print("UI errors:", errors, page.locator("body").inner_text()[:800])
            if captures:
                page.screenshot(path=captures / "failure.png")
            raise
        finally:
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--captures", type=Path)
    run(parser.parse_args().captures)
