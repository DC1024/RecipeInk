"""Search source selection, two independent drafts, network opt-out and capture."""
import argparse
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

from tests.test_m7 import sample
from tests.search_mock import Simulator
from tools.browser_test import server


def run(out):
    mock = Simulator()
    mock.override = sample
    with TemporaryDirectory() as home, server(home, search_transport=mock.transport) as url, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
        page = browser.new_page(locale="zh-CN", viewport={"width": 1280, "height": 960})
        page.set_default_timeout(7500)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        token = Path(home, "setup-token").read_text().strip()
        assert page.request.post(url + "/api/setup", data={"password": "temporary-test"},
                                 headers={"X-RecipeInk": "1", "X-Setup-Token": token}).ok
        choices = page.locator("[data-variant]")
        name = page.locator('[data-field="name"]')

        def find(provider, drink):
            page.select_option("#provider", provider)
            page.click(f'[data-example="{drink}"]')
            expect(page.locator("#drink")).to_have_value(drink)
            with page.expect_response("**/api/search") as result:
                page.click("#find")
            assert result.value.ok
            expect(page.locator("#find")).to_be_enabled()

        def shot(key):
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
            if out:
                out.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=out/(key + ".png"))

        page.goto(url + "/search")
        expect(page.locator("#provider")).to_have_value("auto")
        find("auto", "金汤力")
        expect(choices).to_have_count(2)
        expect(choices.nth(0)).to_contain_text("RecipeInk")
        expect(choices.nth(1)).to_contain_text("HowToDrink")
        page.evaluate("window.scrollTo(0, 0)")
        shot("m7-search")
        choices.nth(1).click()
        expect(page.locator(".review-title .origin-link")).to_have_attribute(
            "href", "https://github.com/MoYuM/HowToDrink/blob/master/drink/cocktail/" +
            "%E9%87%91%E6%B1%A4%E5%8A%9B/%E9%87%91%E6%B1%A4%E5%8A%9B.md")
        name.fill("我的金汤力")
        choices.first.click()
        expect(name).to_have_value("金汤力")
        choices.last.click()
        expect(name).to_have_value("我的金汤力")
        page.click("#editor [type=submit]")
        page.click("#openCaptured")
        expect(page.locator("#main")).to_contain_text("HowToDrink")
        page.goto(url + "/search")
        page.set_viewport_size({"width": 390, "height": 844})
        find("twobrew", "V60")
        expect(page.locator("#draft")).to_contain_text("200 ml")
        expect(page.locator(".review-title")).to_contain_text("2brew")
        find("howtocook", "印度奶茶")
        expect(page.locator("#draft")).to_contain_text("5–8 g")
        expect(page.locator("#missing")).to_be_visible()
        expect(choices.first).to_be_in_viewport()
        shot("m7-tea")
        count = len(mock.requests)
        page.select_option("#provider", "auto")
        page.uncheck("#allowWeb")
        find("auto", "龙井")
        expect(page.locator("#draft")).to_contain_text("80 °C")
        expect(page.locator("#privacy")).to_contain_text("不调用模型")
        find("house", "生椰拿铁")
        expect(name).to_have_value("生椰拿铁")
        page.set_viewport_size({"width": 320, "height": 720})
        shot("m7-narrow")
        page.click("#editor [type=submit]")
        page.click("#openCaptured")
        expect(page.locator("#main")).to_contain_text("内置配方")
        assert page.request.get(url + "/api/recipes?origin=builtin").json()["total"] == 1
        assert len(mock.requests) == count
        assert not errors, errors
        browser.close()
        print("M7 provider selection, mobile, comparisons, capture and network opt-out passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path)
    run(parser.parse_args().out)
