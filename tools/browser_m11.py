"""Check the packaged website, small screens and optional-provider fallback without external calls."""
import shutil
from pathlib import Path
from urllib.parse import urlsplit
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

from tests.search_mock import Simulator
from tools.browser_test import server
from website.build import build


def fits(page):
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"), page.viewport_size


def run():
    mock = Simulator()
    with TemporaryDirectory() as root, sync_playwright() as pw:
        out = Path(root, "site")
        build(out)
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
        errors = []
        page = browser.new_page(locale="zh-CN")
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.set_default_timeout(7000)
        def site(route):
            target = out / urlsplit(route.request.url).path.lstrip("/")
            if target.is_file() and out in target.resolve().parents:
                route.fulfill(path=target)
            else:
                route.fulfill(status=404)

        page.route("https://site.invalid/**", site)
        page.goto("https://site.invalid/index.html")
        for width in (320, 390, 768, 1366):
            page.set_viewport_size({"width": width, "height": 844})
            steps = page.locator(".steps a")
            expect(steps).to_have_count(7)
            for step in steps.all():
                step.click()
                expect(page.locator("#shot")).to_have_attribute("src", step.get_attribute("href"))
                page.locator("#shot").scroll_into_view_if_needed()
                page.eval_on_selector("#shot", "image => image.decode()")
                fits(page)
            page.click("#open-shot")
            expect(page.locator("dialog")).to_be_visible()
            page.keyboard.press("Escape")
            expect(page.locator("dialog")).to_be_hidden()
        with server(root, search_transport=mock.transport) as url:
            headers = {"X-RecipeInk": "1", "X-Setup-Token": Path(root, "setup-token").read_text().strip()}
            assert page.request.post(url + "/api/setup", data={"password": "release-check"}, headers=headers).ok
            for width in (320, 390, 768):
                page.set_viewport_size({"width": width, "height": 844})
                page.goto(url + "/search")
                page.select_option("#provider", "cocktaildb")
                page.fill("#drink", "莫吉托")
                page.click("#find")
                expect(page.locator("#message")).to_contain_text("尚未配置密钥")
                fits(page)
                page.select_option("#provider", "house")
                page.click("#find")
                expect(page.locator("#editor [type=submit]")).to_be_visible()
                expect(page.locator("#editor [data-field=name]").first).to_have_value("莫吉托")
                fits(page)
            assert not mock.requests
        assert not errors, errors
        browser.close()
        print("Release site, full-size views and offline recovery passed.")


if __name__ == "__main__":
    run()
