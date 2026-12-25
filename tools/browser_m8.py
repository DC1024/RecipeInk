"""Offline sample, pack builder, dictionary import and capture in a real browser."""
import argparse
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

from tests.search_mock import Simulator
from tools.browser_test import server


def run(out):
    mock = Simulator()
    with TemporaryDirectory() as home, server(home, search_transport=mock.transport) as url, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
        page = browser.new_page(locale="zh-CN", viewport={"width": 1280, "height": 1290})
        page.set_default_timeout(7500)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        token = Path(home, "setup-token").read_text().strip()
        assert page.request.post(url + "/api/setup", data={"password": "temporary-test"},
                                 headers={"X-RecipeInk": "1", "X-Setup-Token": token}).ok

        def shot(key):
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
            if out:
                out.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=out / (key + ".png"))

        def confirm():
            page.click("#modal [type=submit]")
            expect(page.locator("#modal")).not_to_be_visible()

        page.goto(url + "/settings")
        page.click("#addTerm")
        page.fill('#modal [name=source]', "茉莉花茶汤")
        page.fill('#modal [name=target]', "茉莉茶底")
        confirm()
        expect(page.locator("#termCount")).to_contain_text("1 / 500")
        with page.expect_download() as file:
            page.click("#exportTerms")
        glossary = json.loads(file.value.path().read_text())
        glossary["terms"].append(dict(scope="drink", source="白桃茉莉", target="桃香茉莉茶"))
        page.set_input_files("#importTermsFile", {"name": "dict.json", "mimeType": "application/json",
                                                  "buffer": json.dumps(glossary).encode()})
        confirm()
        expect(page.locator("#termCount")).to_contain_text("2 / 500")
        page.click('[data-sample="tea"]')
        expect(page.locator("#modal")).to_contain_text("白桃茉莉")
        confirm()
        page.click('[data-sample="coffee"]')
        confirm()
        expect(page.locator("#packCards article")).to_have_count(2)
        page.reload()
        expect(page.locator("#packCards article")).to_have_count(2)
        page.evaluate("window.scrollTo(0, 0)")
        shot("m8-settings")
        page.set_viewport_size({"width": 390, "height": 844})
        page.click('[data-sample="cocktail"]')
        expect(page.locator("#modal")).to_contain_text("清爽调酒")
        shot("m8-install")
        page.click("#modal .actions [data-close]")
        page.click('[href="/search?pack=ri_tea"]')
        expect(page.locator("#provider")).to_have_value("pack")
        expect(page.locator("#packChoice")).to_have_value("ri_tea")
        expect(page.locator("#allowWeb")).not_to_be_visible()
        page.click('[data-example="白桃茉莉"]')
        page.click("#find")
        expect(page.locator('[data-field="name"]')).to_have_value("桃香茉莉茶")
        expect(page.locator("#draft")).to_contain_text("茉莉茶底")
        expect(page.locator(".review-title")).to_contain_text("花果茶饮")
        shot("m8-review")
        page.click("#editor [type=submit]")
        page.click("#openCaptured")
        expect(page.locator("#main")).to_contain_text("花果茶饮")
        page.goto(url + "/settings#packs")
        page.click("#buildPack")
        page.fill('#modal [name=name]', "我的茶饮")
        page.fill('#modal [name=pack_id]', "mytea")
        page.check("#packRows input")
        page.set_viewport_size({"width": 320, "height": 740})
        shot("m8-build")
        with page.expect_download() as export:
            confirm()
        pack = json.loads(export.value.path().read_text())
        assert "source" not in pack["recipes"][0]["doc"]
        page.set_input_files("#importPackFile", export.value.path())
        confirm()
        page.click('[data-toggle="mytea"]')
        expect(page.locator('[data-toggle="mytea"]')).to_have_text("启用")
        page.click('[data-uninstall="mytea"]')
        confirm()
        expect(page.locator("#packCards article")).to_have_count(2)
        assert not mock.requests
        assert not errors, errors
        browser.close()
        print("M8 dictionary, sample packs, offline capture, mobile export and reinstall passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path)
    run(parser.parse_args().out)
