"""Real recipe editor, anonymous reader and rendered PNG. Uses loopback-only test data."""
import argparse
from io import BytesIO
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from PIL import Image
from playwright.sync_api import expect, sync_playwright

from tools.browser_test import server

ROOT = Path(__file__).resolve().parents[1]


def run(out):
    with TemporaryDirectory() as home, server(home) as url, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
        page = browser.new_page(locale="zh-CN", viewport={"width": 1280, "height": 980})
        reader = browser.new_page(locale="zh-CN", viewport={"width": 800, "height": 480})
        errors = []
        for tab in (page, reader):
            tab.on("pageerror", lambda error: errors.append(str(error)))
            tab.set_default_timeout(8000)
        if out:
            out.mkdir(parents=True, exist_ok=True)
        req = page.request
        headers = {"X-RecipeInk": "1"}
        assert req.post(url + "/api/setup", data={"password": "ink-browser-only"},
                        headers={**headers, "X-Setup-Token": Path(home, "setup-token").read_text().strip()}).ok
        share = json.loads((ROOT / "examples/03-iced-latte.json").read_text())
        assert req.post(url + "/api/recipes/import", data=share, headers=headers).ok

        def submit():
            page.click('#modal [type=submit]')
            expect(page.locator("#modal")).not_to_be_visible()

        def frame(name, size):
            page.click("#preview")
            img = page.locator("#ink")
            expect(img).to_be_visible()
            img.evaluate("el=>el.decode()")
            data = req.get(url + img.get_attribute("src")).body()
            pic = Image.open(BytesIO(data))
            assert pic.size == size and pic.mode == "1"
            if out:
                (out / (name + ".png")).write_bytes(data)
            return data

        page.goto(url + "/recipe/1/edit")
        sample = page.locator("#inkSample img")
        expect(sample).to_have_attribute("src", "/assets/ink/latte.webp")
        page.select_option("#artChoice", "none")
        expect(sample).to_have_count(0)
        page.select_option("#artChoice", "tea")
        expect(sample).to_have_attribute("src", "/assets/ink/tea.png")
        page.select_option("#artChoice", "")
        for width in [320, 390, 1280]:
            page.set_viewport_size(dict(width=width, height=980))
            page.locator("#artChoice").scroll_into_view_if_needed()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
            if out:
                page.screenshot(path=out / f"editor-{width}.png")
        page.goto(url + "/display?recipe=1")
        page.click("#newTarget")
        page.fill("#modal [name=name]", "我的屏幕")
        submit()
        expect(page.locator("#artEnabled")).to_be_checked()
        page.uncheck('#sections [value="prep"]')
        page.uncheck('#sections [value="details"]')
        normal = frame("ink-latte", (800, 480))
        if out:
            page.evaluate("scrollTo(0,0)")
            page.screenshot(path=out / "ink-workbench.png")
        page.uncheck("#artEnabled")
        expect(page.locator("#ink")).to_have_count(0)
        assert frame("no-ink", (800, 480)) != normal
        page.check("#artEnabled")
        assert frame("ink-latte", (800, 480)) == normal
        page.click("#publish")
        expect(page.locator("#feedback")).to_contain_text("已保存")
        page.click("#grant")
        submit()
        reader.goto(page.locator("#screenLink").get_attribute("href"))
        for w, h in [(800, 480), (480, 800), (390, 844)]:
            reader.set_viewport_size(dict(width=w, height=h))
            expect(reader.locator("section img")).to_be_visible()
            reader.locator("section img").evaluate("img=>img.decode()")
            expect(reader.locator("main")).to_contain_text("150 ml")
            reader.wait_for_timeout(120)
            assert reader.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
            assert reader.evaluate("document.body.scrollHeight <= innerHeight + 1")
            if out:
                reader.screenshot(path=out / f"reader-{w}.png")
        page.click("#configure")
        page.select_option('#modal [name="size"]', "480×800")
        submit()
        portrait = frame("ink-portrait", (480, 800))
        page.goto(url + "/recipe/1/edit")
        page.set_input_files("#artFile", dict(name="broken.png", mimeType="image/png", buffer=b"bad"))
        expect(page.locator("#artError")).to_contain_text("无法读取")
        expect(sample).to_have_attribute("src", "/assets/ink/latte.webp")
        page.set_input_files("#artFile", ROOT / "app/web/ink/tall.png")
        expect(page.locator("#artChoice")).to_have_value("photo")
        assert sample.get_attribute("src").startswith("data:image/png")
        page.click("#editor [type=submit]")
        expect(page.locator("#personal")).to_be_visible()
        data = req.get(url + "/api/recipes/1").json()
        assert data["version"] == 2 and len(data["doc"]["illustration"]["gray4"]) == 43692
        page.goto(url + "/recipe/1/history")
        page.click('[data-version="1"]')
        expect(page.locator("#selected > section img")).to_have_attribute("src", "/assets/ink/latte.webp")
        expect(page.locator("#selected")).to_contain_text("饮品插画")
        page.goto(url + "/display?recipe=1")
        assert frame("custom-portrait", (480, 800)) != portrait
        assert not errors, errors
        browser.close()
        print("Recipe illustration, reader, switch, portrait and custom image passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--captures", type=Path)
    run(parser.parse_args().captures)
