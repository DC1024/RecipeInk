"""Mobile-sized touch contexts on desktop engines. No user accounts or real device claims."""
import argparse
import base64
import io
import json
import secrets
import shutil
import tempfile
import time
import zipfile
from pathlib import Path

import zxingcpp
from PIL import Image
from playwright.sync_api import expect, sync_playwright

from tests.search_mock import Simulator
from tests.test_examples import fixture
from tests.test_restore_cleanup import abandoned
from tools.browser_test import server


def flow(browser, rotate):
    started = time.monotonic()
    mock = Simulator()
    with tempfile.TemporaryDirectory() as root, server(root, search_transport=mock.transport) as url:
        options = dict(locale="zh-CN", viewport=dict(width=390, height=844), has_touch=True, is_mobile=True)
        admin = browser.new_context(**options)
        readers = [browser.new_context(**options) for _ in range(3)]
        errors = []
        for context in [admin, *readers]:
            context.set_default_timeout(10000)
            context.on("weberror", lambda error: errors.append(type(error).__name__))
        page = admin.new_page()
        password = secrets.token_urlsafe(20)

        def confirm():
            page.tap("#modal [type=submit]")
            expect(page.locator("#modal")).to_be_hidden()

        def fits(tab):
            tab.wait_for_timeout(100)
            assert tab.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")

        def download(selector):
            with page.expect_download() as dl:
                page.tap(selector)
            return dl.value.path().read_bytes()

        def login(first=False):
            page.goto(url + "/login")
            if first:
                page.fill("[name=token]", Path(root, "setup-token").read_text().strip())
                page.fill("[name=confirm]", password)
            page.fill("[name=password]", password)
            page.tap("#access button")
            page.wait_for_url(url + "/")

        try:
            login(first=True)
            # Seed the three known recipes via the authenticated HTTP entry point.
            for doc in fixture("party")["docs"]:
                assert admin.request.post(url + "/api/recipes", data=doc, headers={"X-RecipeInk": "1"}).ok
            page.goto(url + "/search")
            page.select_option("#provider", "house")
            page.fill("#drink", "生椰拿铁")
            page.tap("#find")
            title = page.locator('[data-field="name"]')
            expect(title).to_have_value("生椰拿铁")
            if rotate:
                page.set_viewport_size(dict(width=844, height=390))
            title.fill("合成生椰拿铁")
            fits(page)
            page.tap("#editor [type=submit]")
            page.tap("#openCaptured")
            expect(page.locator("#personal")).to_be_visible()
            page.set_viewport_size(options["viewport"])
            assert admin.request.get(url + "/api/recipes").json()["total"] == 4
            print("capture", flush=True)

            page.goto(url + "/display?recipe=1")
            for key in ("2", "3"):
                page.select_option("#pick", key)
                page.tap("#add")
            expect(page.locator("#layout")).to_have_value("together")
            page.tap("#newTarget")
            page.fill("#modal [name=name]", "触屏演练")
            confirm()
            page.tap("#preview")
            expect(page.locator("#ink")).to_be_visible()
            fits(page)
            with Image.open(io.BytesIO(download("#png"))) as image:
                image.verify()
            with zipfile.ZipFile(io.BytesIO(download("#zip"))) as z:
                assert z.testzip() is None and len(z.namelist()) == 5
            page.tap("#publish")
            expect(page.locator("#feedback")).to_contain_text("已保存")
            page.tap("#grant")
            confirm()
            source = page.locator(".qr img").get_attribute("src")
            with Image.open(io.BytesIO(base64.b64decode(source.split(",")[1]))) as image:
                decoded = zxingcpp.read_barcode(image.convert("L")).text
            assert decoded == page.locator("#screenLink").get_attribute("href")
            assert decoded.startswith(url + "/screen/")
            tabs = [ctx.new_page() for ctx in readers]
            for i, tab in enumerate(tabs):
                tab.goto(decoded, wait_until="domcontentloaded")
                expect(tab.locator("#index")).to_have_text("1 / 5")
                if rotate:
                    tab.set_viewport_size(dict(width=844, height=390))
                for _ in range(i):
                    tab.get_by_role("button", name="下一页").tap()
                fits(tab)
            for i, tab in enumerate(tabs):
                expect(tab.locator("#index")).to_have_text(f"{i+1} / 5")
            for i, context in enumerate(readers):
                context.set_offline(True)
                try:
                    page.locator("[data-do=plus]").first.tap()
                    page.tap("#preview")
                    page.tap("#publish")
                    expect(page.locator("#feedback")).to_contain_text("已保存")
                finally:
                    context.set_offline(False)
                tabs[i].get_by_role("button", name="刷新").tap()
                for tab in tabs:
                    expect(tab.locator("main")).to_contain_text(f"×{i+2}", timeout=15000)
            page.tap("#revoke")
            confirm()
            for tab in tabs:
                expect(tab.locator("[role=status]")).to_contain_text("已失效", timeout=15000)
                expect(tab.locator("section")).to_have_count(0)
            print("display, files, QR decode, independent pages, refresh and revoke", flush=True)

            page.goto(url + "/settings")
            page.tap("#addTerm")
            page.fill("#modal [name=source]", "茉莉花茶汤")
            page.fill("#modal [name=target]", "茉莉茶底")
            confirm()
            terms = json.loads(download("#exportTerms"))
            terms["terms"].append(dict(scope="drink", source="白桃茉莉", target="桃香茉莉茶"))
            page.set_input_files("#importTermsFile", dict(name="dict.json", mimeType="application/json",
                                                          buffer=json.dumps(terms).encode()))
            confirm()
            expect(page.locator("#termCount")).to_contain_text("2 / 500")
            page.set_input_files("#importPackFile", Path("app/web/packs/tea.json").resolve())
            confirm()
            expect(page.locator("#packCards article")).to_have_count(1)
            incoming = download("#backup")
            page.set_input_files("#restoreFile", dict(name="sample.zip", mimeType="application/zip", buffer=incoming))
            expect(page.locator(".restore-counts")).to_be_visible()
            page.tap("#modal .actions [data-close]")
            expect(page.locator("#modal")).to_be_hidden()
            assert not list(Path(root).glob("before-restore-*"))
            # The cancelled preview stays leased until expiry. Review a different,
            # synthetic expired copy, first cancelling and then consenting by touch.
            safety = Path(root, "before-restore-browser.zip")
            safety.write_bytes(incoming)
            with zipfile.ZipFile(io.BytesIO(incoming)) as archive:
                scratch = abandoned(Path(root), archive.read("recipeink.db"))
            page.tap("#reviewCleanup")
            expect(page.locator("#cleanupCounts")).to_contain_text("1 份过期副本")
            expect(page.locator("#cleanupCounts")).to_contain_text("保留 1 份安全备份")
            fits(page)
            page.tap("#modal .actions [data-close]")
            assert scratch.is_dir()
            page.tap("#reviewCleanup")
            page.tap("#modal [type=submit]")
            expect(page.locator("#modal")).to_be_visible()
            assert scratch.is_dir()
            page.locator("#modal [name=approved]").check()
            confirm()
            expect(page.locator("#cleanupStatus")).to_contain_text("已删除 1 份副本")
            assert not scratch.exists() and safety.read_bytes() == incoming
            page.tap("#reviewCleanup")
            expect(page.locator("#cleanupStatus")).to_contain_text("没有可清理的副本")
            assert admin.request.get(url + "/api/recipes").json()["total"] == 4
            fits(page)
            assert not mock.requests and not errors
            print(json.dumps(dict(engine=browser.browser_type.name, version=browser.version, rotate=rotate,
                                  elapsed_s=round(time.monotonic()-started, 3))), flush=True)
        finally:
            for ctx in [admin, *readers]:
                ctx.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("engine", choices=("chromium", "webkit"))
    engine = parser.parse_args().engine
    with sync_playwright() as pw:
        chromium = shutil.which("chromium") if engine == "chromium" else None
        browser = getattr(pw, engine).launch(executable_path=chromium)
        for rotate in (False, True):
            flow(browser, rotate)
        browser.close()
