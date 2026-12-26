"""M6 local-only browser tests with a deterministic legacy cocktail response."""
import argparse
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

import httpx
from playwright.sync_api import expect, sync_playwright

from tests.search_mock import Simulator, public
from tools.browser_test import server


def run(out):
    mock = Simulator()
    sample = dict(public(), strMeasure1="1 1/2 oz", strMeasure2="3/4 oz")
    mock.override = lambda _: httpx.Response(200, json={"drinks": [sample]})
    with TemporaryDirectory() as home, server(home, search_transport=mock.transport, cocktail_fixture=True) as url, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
        page = browser.new_page(locale="zh-CN", viewport={"width": 390, "height": 844})
        page.set_default_timeout(8500)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        client = page.request
        headers = {"X-RecipeInk": "1", "X-Setup-Token": Path(home, "setup-token").read_text().strip()}
        assert client.post(url + "/api/setup", data={"password": "localize-test"}, headers=headers).ok
        field = page.locator('[data-field="ingredients.0.amount"]')
        mode = page.locator('[data-unit-mode]')
        changes = page.locator('#modal .comparison')
        submit = page.locator('#modal [type=submit]')

        def capture(name):
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
            if out:
                out.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=out / (name + ".png"))

        page.goto(url + "/search")
        page.select_option("#provider", "cocktaildb")
        page.fill("#drink", "教父")
        page.click("#find")
        expect(field).to_have_value("45")
        expect(page.locator("#draft")).to_contain_text("杏仁利口酒")
        page.click(".originals summary")
        expect(page.locator(".originals")).to_contain_text("Scotch 1 1/2 oz")
        page.locator("#choices").evaluate("el=>el.scrollIntoView()")
        capture("m6-search")
        page.click("#toggleOriginal")
        expect(field).to_have_value("1 1/2 oz")
        page.click("#toggleOriginal")
        expect(field).to_have_value("45")
        page.click("#toggleOriginal")
        page.click('#editor [type=submit]')
        page.click("#openCaptured")
        expect(page.locator(".read")).to_contain_text("Scotch")
        page.click("#localize")
        expect(changes).to_contain_text("45 ml")
        capture("m6-localize")
        assert page.locator("#modal").evaluate("e=>e.scrollWidth<=e.clientWidth+1")
        mode.select_option("us")
        expect(changes).to_contain_text("44.4 ml")
        page.keyboard.press("Escape")
        assert client.get(url + "/api/recipes/1").json()["version"] == 1
        page.set_viewport_size(dict(width=1120, height=920))
        page.click("#localize")
        expect(changes).to_contain_text("22.5 ml")
        capture("m6-preview")
        page.locator('[data-translate]').uncheck()
        expect(changes).to_contain_text("Scotch 45 ml")
        page.locator('[data-translate]').check()
        expect(changes).to_contain_text("苏格兰威士忌 45 ml")
        submit.click()
        expect(page.locator(".read")).to_contain_text("苏格兰威士忌")
        expect(page.locator(".read")).not_to_contain_text("Scotch")
        expect(page.locator(".originals")).to_be_visible()
        page.click("#localize")
        expect(page.locator("#conversion")).to_contain_text("没有需要修改")
        expect(submit).to_be_disabled()
        page.keyboard.press("Escape")
        page.goto(url + "/recipe/1/edit")
        page.click(".originals summary")
        page.click("#forgetOriginals")
        page.click('#editor [type=submit]')
        expect(page.locator("#localize")).to_be_visible()
        assert not client.get(url + "/api/recipes/1").json()["doc"]["original_lines"]
        page.goto(url + "/settings")
        mode.select_option("imperial")
        page.goto(url + "/search")
        expect(mode).to_have_value("imperial")
        page.select_option("#provider", "cocktaildb")
        page.fill("#drink", "教父")
        page.click("#find")
        expect(field).to_have_value("42.6")
        page.click('#editor [type=submit]')
        page.click("#openCaptured")
        expect(page.locator(".read")).to_contain_text("42.6")
        assert len(mock.requests) == 4
        assert not errors, errors
        browser.close()
        print("M6 search, switching, comparison, history, per-browser defaults and mobile widths passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path)
    run(parser.parse_args().out)
