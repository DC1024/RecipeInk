"""M3 acceptance tests in Chromium with synthetic external responses."""
import argparse
import secrets
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright
from tests.search_mock import Simulator
from tools.browser_test import server


def run(captures):
    mock = Simulator()
    with TemporaryDirectory() as root, server(root, search_transport=mock.transport, cocktail_fixture=True) as url, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"), headless=True)
        context = browser.new_context(locale="zh-CN", viewport=dict(width=1280, height=940))
        page = context.new_page()
        page.set_default_timeout(7000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        token = Path(root, "setup-token").read_text().strip()
        assert context.request.post(url+"/api/setup", data={"password":"browser-test-M3"},
                                    headers={"X-RecipeInk":"1", "X-Setup-Token":token}).ok

        def shot(name, width=1280, height=940, anchor=None):
            page.set_viewport_size(dict(width=width, height=height))
            if anchor:
                page.locator(anchor).evaluate("e=>e.scrollIntoView()")
            else:
                page.evaluate("scrollTo(0,0)")
            page.wait_for_timeout(120)
            if captures:
                captures.mkdir(exist_ok=True, parents=True)
                page.screenshot(path=captures/f"{name}.png")
            assert page.evaluate("document.documentElement.scrollWidth-innerWidth") < 2, name
            print(name, flush=True)

        def find(name):
            page.fill("#drink", name)
            with page.expect_response("**/api/search") as res:
                page.click("#find")
            expect(page.locator("#find")).to_be_enabled()
            return res.value

        try:
            page.goto(url)
            page.locator('[href="/search"]').first.click()
            expect(page.locator("#find")).to_be_visible()
            shot("m3-search")
            shot("m3-search-mobile",390,844)
            page.select_option("#provider", "cocktaildb")
            assert find("教父").ok
            expect(page.locator("#missing")).to_contain_text("可补充 4 项")
            expect(page.locator("#review")).to_contain_text("TheCocktailDB")
            shot("m3-review-mobile",390,844,"#choices")
            glass = page.locator('label').filter(has_text="杯型").locator("input")
            assert glass.evaluate("e=>e.scrollWidth<=e.clientWidth+1")
            page.click("#toggle")
            expect(page.locator("#draft")).to_be_in_viewport()
            expect(page.locator("#draft")).not_to_contain_text("搅拌圈数")
            page.click("#toggle")
            expect(page.locator("#missing")).to_be_in_viewport()
            shot("m3-review",1280,1010)
            assert context.request.get(url+"/api/recipes").json()["total"] == 0
            turns = page.locator('label').filter(has_text="搅拌圈数").locator("input")
            turns.fill("12")
            expect(page.locator("#missing")).to_contain_text("可补充 3 项")
            turns.fill("")
            expect(page.locator("#missing")).to_contain_text("可补充 4 项")
            turns.fill("0")
            expect(page.locator("#draft")).to_contain_text("0 次")
            expect(page.locator("#draft")).not_to_contain_text("冰型")
            page.click('#editor [type=submit]')
            page.click("#openCaptured")
            expect(page.locator("#main")).to_contain_text("TheCocktailDB")
            expect(page.locator(".read")).not_to_contain_text("冰型")
            page.route("**/api/settings/llm", lambda route: route.fulfill(
                status=503, json={"code":"database"}), times=1)
            page.click('a[href="/settings"]')
            expect(page.locator("#model")).to_contain_text("模型设置读取失败")
            page.fill("#limit input", "1")
            page.click("#limit .primary")
            expect(page.locator("dialog[open]")).to_be_visible()
            page.click("dialog [data-close]")
            page.reload()
            expect(page.locator("#modelForm")).to_be_visible()
            page.select_option("#preset", label="Ollama")
            expect(page.locator('[name=base_url]')).to_have_value("http://localhost:11434/v1")
            page.fill('[name=base_url]',"https://model.invalid/v1")
            page.fill("#limit input", "5")
            page.click("#limit .primary")
            expect(page.locator("#notice")).to_contain_text("已保存")
            expect(page.locator('[name=base_url]')).to_have_value("https://model.invalid/v1")
            key = secrets.token_urlsafe(24) + "2345"
            page.fill('[name=api_key]', key)
            page.click('#modelForm [type=submit]')
            expect(page.locator("#modelResult")).to_contain_text("已保存")
            expect(page.locator('[name=api_key]')).to_have_value("")
            assert key not in page.content()
            page.click("#modelList")
            page.select_option("#modelPick","recipe-test")
            page.click('#modelForm [type=submit]')
            page.click("#modelTest")
            expect(page.locator("#modelResult")).to_contain_text("连接成功")
            page.click("#model details summary")
            shot("m3-settings",1280,1050,"#model")
            shot("m3-settings-mobile",390,844,"#model")
            page.fill('[name=api_key]', "discard-me")
            page.fill('[name=base_url]',"https://other.invalid/v1")
            expect(page.locator('[name=api_key]')).to_have_value("")
            expect(page.locator("#preset")).to_have_value("")
            expect(page.locator("#modelTest")).to_be_disabled()
            page.goto(url+"/search")
            expect(page.locator("#allowWeb")).to_be_checked()
            page.select_option("#provider", "model")
            page.uncheck("#allowWeb")
            expect(page.locator("#privacy")).to_contain_text("仍会向配置的模型")
            expect(page.locator("#privacy")).to_contain_text("可能产生费用")
            assert find("冰拿铁").ok
            expect(page.locator("[data-variant]")).to_have_count(2)
            expect(page.locator(".review-title")).to_contain_text("模型知识")
            shot("m3-options",1280,1020)
            page.fill('[data-field=name]',"我的拿铁")
            page.click("[data-variant='1']")
            expect(page.locator("[data-field=name]")).to_have_value("燕麦冰拿铁")
            page.click("[data-variant='0']")
            expect(page.locator("[data-field=name]")).to_have_value("我的拿铁")
            assert find("timeout").status == 504
            expect(page.locator("#problem")).to_contain_text("超时")
            expect(page.locator("[data-field=name]")).to_have_value("我的拿铁")
            assert find("empty").ok
            expect(page.locator("#message")).to_contain_text("上次结果")
            assert find("invalid").status == 422
            expect(page.locator("#problem")).to_contain_text("返回格式")
            assert find("再查询一次").status == 429
            expect(page.locator("#problem")).to_contain_text("5 次")
            page.click("#manual")
            expect(page.locator("[data-field=name]")).to_have_value("再查询一次")
            page.click("[data-variant='0']")
            expect(page.locator("[data-field=name]")).to_have_value("我的拿铁")
            page.click('#editor [type=submit]')
            expect(page.locator("#openCaptured")).to_be_visible()
            assert context.request.get(url+"/api/recipes").json()["total"] == 2
            page.click("#language")
            expect(page.locator("h1")).to_have_text("Find recipes")
            shot("m3-english", 320, 740)
            assert not errors, errors
            print("Lookup, optional values, capture, model list/test, independent edits and error retention passed.")
        except BaseException:
            print(errors, page.locator("body").inner_text()[:700], flush=True)
            raise
        finally:
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--captures", type=Path)
    run(parser.parse_args().captures)

