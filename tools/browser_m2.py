"""Real Chromium, separate admin and reader contexts, temporary local data only."""
import argparse
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
from playwright.sync_api import sync_playwright, expect

from tests.test_examples import fixture
from tools.browser_test import server


def run(captures):
    with TemporaryDirectory() as root, server(root) as url, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"), headless=True)
        context = browser.new_context(locale="zh-CN", viewport={"width": 1280, "height": 930})
        page = context.new_page()
        reader = browser.new_page(viewport={"width": 1280, "height": 720}, locale="zh-CN")
        errors = []
        for tab in (page, reader):
            tab.set_default_timeout(6000)
            tab.on("pageerror", lambda error: errors.append(str(error)))
        request = context.request
        headers = {"X-RecipeInk": "1"}
        assert request.post(url+"/api/setup", data={"password": "m2-test-only"},
                            headers={**headers, "X-Setup-Token": Path(root, "setup-token").read_text().strip()}).ok
        for doc in fixture("party")["docs"]:
            assert request.post(url+"/api/recipes", headers=headers, data=doc).ok

        def shot(name, tab=page, width=1280, height=930, start=True):
            tab.set_viewport_size(dict(width=width, height=height))
            if name == "m2-phone":
                tab.locator("#stage").evaluate("e=>e.scrollIntoView()")
            if start:
                tab.evaluate("scrollTo(0,0)")
            tab.wait_for_timeout(150)
            if captures:
                captures.mkdir(parents=True, exist_ok=True)
                tab.screenshot(path=captures/(name+".png"))
            overflow = tab.evaluate("document.documentElement.scrollWidth-innerWidth")
            assert overflow < 2, (name, overflow)
            print(name, flush=True)

        def submit():
            page.click('#modal [type=submit]')
            expect(page.locator("#modal")).not_to_be_visible()

        def preview():
            page.click("#preview")
            expect(page.locator("#ink")).to_be_visible()
            page.locator("#ink").evaluate("img => img.decode()")

        try:
            page.goto(url+"/recipe/1")
            page.click('[href="/display?recipe=1"]')
            page.click('[data-do=plus]')
            expect(page.locator("#layout")).to_have_value("auto")
            page.select_option("#pick", "2")
            page.click("#add")
            expect(page.locator("#layout")).to_have_value("together")
            page.click("#advanced summary")
            page.check("#summary")
            page.locator("[data-do=remove]").last.click()
            expect(page.locator("#layout")).to_have_value("auto")
            expect(page.locator("#summary")).not_to_be_checked()
            for key in ("2", "3"):
                page.select_option("#pick", key)
                page.click("#add")
            expect(page.locator("#layout")).to_have_value("together")
            page.click("#saveGroup")
            page.fill("#modal [name=name]", "周末小聚")
            submit()
            page.click("#newTarget")
            page.fill("#modal [name=name]", "厨房平板")
            submit()
            preview()
            expect(page.locator("#notice")).to_have_text("", timeout=6000)
            shot("m2-display", height=1130)
            for w in (320, 390, 768):
                shot("m2-admin-"+str(w), width=w, height=844)
            page.click("#nextFrame")
            page.click("#start")
            expect(page.locator("#start")).to_be_disabled()
            shot("m2-phone", width=390, height=844, start=False)
            with page.expect_download() as result:
                page.click("#zip")
            assert result.value.suggested_filename.endswith(".zip")
            page.click("#publish")
            expect(page.locator("#feedback")).to_contain_text("已保存")
            page.click("#grant")
            submit()
            link = page.locator("#screenLink").get_attribute("href")
            assert link.startswith(url+"/screen/")
            reader.goto(link, wait_until="domcontentloaded")
            expect(reader.locator("main")).to_contain_text("70 ml")
            reader.get_by_role("button", name="总览").click()
            shot("together-800", reader, 800, 480)
            columns = reader.locator("section").evaluate_all(
                "rows => rows.map(row => row.getBoundingClientRect().left)")
            assert len(set(columns)) == 3
            assert reader.evaluate("document.body.scrollHeight <= innerHeight + 1")
            shot("together-portrait", reader, 480, 800)
            rows = reader.locator("section").evaluate_all(
                "rows => rows.map(row => row.getBoundingClientRect().top)")
            assert len(set(rows)) == 3
            assert reader.evaluate("document.body.scrollHeight <= innerHeight + 1")
            shot("m2-reader", reader, 1280, 720)
            for w, h in ((390, 844), (768, 1024), (720, 720)):
                shot("m2-reader-"+str(w), reader, w, h)
            reader.locator("h1 button").first.click()
            expect(reader.locator("#index")).to_have_text("3 / 5")
            page.click('[data-do=plus] >> nth=0')
            preview()
            page.click("#publish")
            expect(reader.locator("#index")).to_have_text("1 / 5")
            expect(reader.locator("main")).to_contain_text("×3")
            expect(page.locator("#savedPage")).to_have_value("1")
            page.fill("#seconds", "2")
            with page.expect_response("**/api/display/mode") as updated:
                page.click("#mode")
            assert updated.value.ok, updated.value.status
            expect(page.locator("#seconds")).to_have_value("2")
            expect(reader.locator("#index")).to_have_text("2 / 5", timeout=7500)
            page.fill("#seconds", "")
            page.click("#mode")
            reader.context.set_offline(True)
            page.click('[data-do=minus] >> nth=0')
            preview()
            page.click("#publish")
            expect(page.locator("#feedback")).to_contain_text("已保存")
            reader.context.set_offline(False)
            reader.reload(wait_until="domcontentloaded")
            expect(reader.locator("main")).to_contain_text("×2")
            page.click("#revoke")
            submit()
            expect(reader.locator('[role=status]')).to_contain_text("已失效")
            page.click("#configure")
            page.select_option('[name=input]', "none")
            submit()
            expect(page.locator("#sections input:checked")).to_have_count(1)
            preview()
            expect(page.locator("#overviewInfo")).to_contain_text("金汤力")
            expect(page.locator("#publish")).to_be_enabled()
            expect(page.locator("#page option")).to_have_count(1)
            page.once("dialog", lambda d: d.dismiss())
            page.select_option("#layout", "minimal")
            expect(page.locator("#layout")).to_have_value("together")
            page.once("dialog", lambda d: d.accept())
            page.select_option("#layout", "minimal")
            preview()
            expect(page.locator("#canvas")).to_contain_text("查看本页省略项")
            page.select_option("#layout", "full")
            page.locator("[data-do=plus]").first.click()
            expect(page.locator("#layout")).to_have_value("full")
            expect(page.locator("#sections input:checked")).to_have_value("details")
            page.select_option("#layout", "together")
            page.locator("[data-do=minus]").first.click()
            page.click("#newTarget")
            page.select_option('[name=kind]', "file")
            page.select_option('[name=size]', "296×128")
            page.select_option('[name=angle]', "90")
            submit()
            with page.expect_download() as card:
                page.click("#calibrate")
            assert card.value.suggested_filename == "recipeink-test.png"
            preview()
            expect(page.locator("#publish")).to_be_disabled()
            page.click("#only")
            expect(page.locator("#publish")).to_be_enabled()
            page.click("#publish")
            expect(page.locator("#feedback")).to_contain_text("导入")
            page.reload()
            expect(page.locator("#again")).to_be_visible()
            page.select_option("#group", "1")
            expect(page.locator(".mix")).to_have_count(3)
            expect(page.locator("#layout")).to_have_value("together")
            page.click("#language")
            expect(page.locator("h1")).to_have_text("Display")
            shot("m2-english", width=390, height=844)
            assert not errors, errors
            print("Saved, downloaded, synced across sessions, flipped, rotated, revoked and reopened.")
        except BaseException:
            print("Errors", errors, "Admin", page.locator("body").inner_text()[:850], flush=True)
            print("Reader", reader.locator("body").inner_text()[:250], flush=True)
            raise
        finally:
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--captures", type=Path)
    run(parser.parse_args().captures)

