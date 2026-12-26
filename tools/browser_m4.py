"""Chromium admin and a separate, unprivileged simulator. Uses temporary loopback only."""

import argparse
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

from tests.test_examples import fixture
from tools.browser_test import server


def run(captures=None):
    with TemporaryDirectory() as root, server(root) as url, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"), headless=True)
        admin = browser.new_page(locale="zh-CN", viewport=dict(width=1280, height=1000))
        sim = browser.new_page(locale="zh-CN", viewport=dict(width=1024, height=850))
        errors = []
        for page in (admin, sim):
            page.set_default_timeout(8000)
            page.on("pageerror", lambda e: errors.append(str(e)))
        req = admin.request
        headers = {"X-RecipeInk": "1"}
        password = {"password": "temporary-browser-test"}
        assert req.post(
            url + "/api/setup",
            data=password,
            headers={**headers, "X-Setup-Token": Path(root, "setup-token").read_text().strip()},
        ).ok
        items = []
        for doc in fixture("party")["docs"]:
            ref = req.post(url + "/api/recipes", data=doc, headers=headers).json()
            items.append(dict(ref, servings=1))

        def shot(name, page=admin, width=1280, height=930, anchor=""):
            page.set_viewport_size(dict(width=width, height=height))
            if anchor:
                page.locator(anchor).evaluate("e=>e.scrollIntoView()")
            else:
                page.evaluate("scrollTo(0,0)")
            page.wait_for_timeout(150)
            if captures:
                captures.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=captures / (name + ".png"))
            assert page.evaluate("document.documentElement.scrollWidth-innerWidth") < 2, name
            print(name, flush=True)

        def submit():
            admin.click("#modal [type=submit]")
            expect(admin.locator("dialog")).to_be_hidden()

        def publish():
            admin.click("#preview")
            expect(admin.locator("#ink")).to_be_visible()
            admin.locator("#ink").evaluate("img=>img.decode()")
            admin.click("#publish")
            expect(admin.locator("#feedback")).to_contain_text("已保存")
            expect(admin.locator("#saved")).not_to_have_attribute("inert", "")

        def pair(code):
            sim.goto(url + "/simulator")
            expect(sim.locator("main")).not_to_have_attribute("aria-busy", "true")
            sim.fill("#code", code)
            sim.click("#pairForm button")
            idle()
            expect(sim.locator("#paper")).to_be_visible()

        def idle():
            expect(sim.locator("main")).not_to_have_attribute("aria-busy", "true", timeout=18000)

        def touch(x):
            rect = sim.locator("#paper").bounding_box()
            sim.mouse.click(
                rect["x"] + rect["width"] * x,
                rect["y"] + rect["height"] * (0.95 if rect["height"] > rect["width"] else 0.92),
            )
            idle()

        def screen():
            return sim.locator("#paper").evaluate("e=>e.toDataURL()")

        try:
            admin.goto(url + "/display?recipe=1")
            admin.click("[data-do=plus]")
            for key in ("2", "3"):
                admin.select_option("#pick", key)
                admin.click("#add")
            admin.click("#newTarget")
            for kind in ("tool", "none"):
                admin.select_option("[name=kind]", kind)
                expect(admin.locator("#modal [type=submit]")).to_be_disabled()
            admin.select_option("[name=kind]", "pull")
            admin.select_option("[name=controls]", "touch")
            admin.check("[name=atomic]")
            admin.fill("[name=pageLimit]", "10")
            admin.fill("#modal [name=name]", "吧台墨水屏")
            shot("m4-config", admin, 390, 844)
            submit()
            admin.set_viewport_size(dict(width=1280, height=1030))
            publish()
            expect(admin.locator("#feedback")).to_contain_text("刷新")
            shot("m4-workbench", admin, 1280, 1100)
            admin.click("#pairCode")
            expect(admin.locator("#issued strong")).to_be_visible()
            pair(admin.inner_text("#issued strong"))
            expect(sim.locator("#progress")).to_contain_text("1 / 5")
            shot("m4-touch", sim, 1024, 870)
            shot("m4-touch-mobile", sim, 390, 844)
            sim.set_viewport_size(dict(width=1024, height=870))
            original = screen()
            first = sim.inner_text("#progress")
            sim.context.set_offline(True)
            touch(0.62)
            expect(sim.locator("#progress")).to_contain_text("2 / 5")
            touch(0.38)
            assert screen() == original
            touch(0.875)
            expect(sim.locator("#result")).to_contain_text("保留")
            assert screen() == original
            sim.context.set_offline(False)
            admin.locator("[data-do=plus]").first.click()
            publish()
            # Interrupt page three of a new batch. Reload only from local storage.
            sim.route("**/api/device/frame?*page=3", lambda route: route.abort(), times=1)
            touch(0.875)
            expect(sim.locator("#result")).to_contain_text("保留")
            assert sim.inner_text("#progress") == first and screen() == original
            sim.reload()
            expect(sim.locator("#paper")).to_be_visible()
            assert screen() == original
            sim.route(
                "**/api/device/frame?*page=3",
                lambda route: route.fulfill(content_type="image/png", body=b"damaged"),
                times=1,
            )
            touch(0.875)
            expect(sim.locator("#result")).to_contain_text("校验失败")
            assert screen() == original
            sim.click("details summary")
            sim.fill("#space", "1")
            sim.click("#force")
            idle()
            expect(sim.locator("#result")).to_contain_text("空间不足")
            assert screen() == original
            sim.fill("#space", "")
            sim.click("details summary")
            touch(0.875)
            expect(sim.locator("#result")).to_be_empty()
            assert screen() != original and sim.inner_text("#progress") != first
            with sim.expect_response("**/api/device/next") as same:
                touch(0.875)
            assert same.value.status == 304
            admin.click("#revokeDevice")
            submit()
            touch(0.875)
            expect(sim.locator("#result")).to_contain_text("失效")
            print(
                "A09 passed: offline turns, interruption, corruption, storage, retry, ETag and revoke",
                flush=True,
            )

            def post(path, body=None):
                res = req.post(url + "/api/" + path, data=body, headers=headers)
                assert res.ok, (path, res.status)
                return res.json()

            for mode, cache, angle in [
                ("short_long", True, 0),
                ("short", False, 0),
                ("none", False, 0),
                ("touch", False, 90),
            ]:
                sim.once("dialog", lambda d: d.accept())
                sim.click("#forget")
                expect(sim.locator("#code")).to_be_visible()
                profile = dict(
                    native_width=800,
                    native_height=480,
                    mount_clockwise=angle,
                    transport="pull",
                    formats=["png_bw"],
                    input=mode,
                    interactive_controls=mode == "touch",
                    wake="autonomous" if mode == "none" else "manual",
                    local_pages=12 if cache else 1,
                    atomic_batch=cache,
                )
                tid = post("devices", dict(name="先导测试", profile=profile))["id"]
                plan = dict(items=items, target_id=tid, pages=["overview", "prep", "details"])
                if mode in ("none", "short"):
                    plan["selected_page"] = 1
                preview = post("display/preview", plan)
                post("display/current", dict(plan, preview_id=preview["preview_id"]))
                pair(post("devices/" + tid + "/pair-code")["code"])
                if mode == "short_long":
                    sim.context.set_offline(True)
                    sim.click("#key", delay=700)
                    idle()
                    expect(sim.locator("#progress")).to_contain_text("2 /")
                    sim.context.set_offline(False)
                    shot("m4-key-mobile", sim, 390, 844)
                    sim.click("#key")
                    idle()
                    expect(sim.locator("#progress")).to_contain_text("2 /")
                elif mode == "touch":
                    shot("m4-portrait", sim, 720, 960)
                    sim.context.set_offline(True)
                    touch(0.62)
                    expect(sim.locator("#result")).to_contain_text("保留")
                    sim.context.set_offline(False)
                    touch(0.62)
                    expect(sim.locator("#progress")).to_contain_text("2 /")
                else:
                    expect(sim.locator("#progress")).to_contain_text("1 / 1")
                    expect(sim.locator("#key")).to_have_text("模拟唤醒" if mode == "none" else "设备按键")
                    sim.click("#key")
                    idle()

            admin.goto(url + "/settings")
            expect(admin.locator("#backup")).to_be_visible()
            with admin.expect_download() as download:
                admin.click("#backup")
            saved = download.value.path()
            assert saved.stat().st_size > 1024
            admin.click("#clearCache")
            submit()
            assert req.get(url + "/api/usage").json()["cache_bytes"] == 0
            expect(admin.locator("#notice")).to_be_empty(timeout=6000)
            shot("m4-backup", admin, 390, 844, "#maintenance")
            admin.set_input_files(
                "#restoreFile", dict(name="bad.zip", mimeType="application/zip", buffer=b"zip")
            )
            expect(admin.locator("#backupStatus")).to_contain_text("原库未更改")
            post("recipes", dict(schema_version=1, name="临时新增"))
            shot("m4-damaged", admin, 390, 844, "#maintenance")
            pack = json.loads(Path("app/web/packs/tea.json").read_text())
            assert req.post(url + "/api/packs", data={"pack": pack}, headers=headers).ok
            admin.set_input_files("#restoreFile", saved)
            expect(admin.locator(".restore-counts")).to_be_visible()
            expect(admin.locator("#restoreOfflineWarning")).to_contain_text("将被清空")
            shot("m4-restore", admin, 390, 844)
            admin.check("dialog [name=confirm]")
            admin.click("dialog [type=submit]")
            admin.wait_for_url("**/login?restored=1")
            assert req.get(url + "/api/recipes").json()["total"] == 3
            assert not req.get(url + "/api/usage").ok
            sim.evaluate("localStorage.setItem('ri-language','en')")
            sim.reload()
            expect(sim.locator("#paper")).to_be_visible()
            shot("m4-english", sim, 320, 760)
            assert not errors, errors
            print("Simulated controls, backup, clear, damaged archive, confirmation and restore passed.")
        except BaseException:
            for page in (sim, admin):
                print(page.locator("body").inner_text()[-450:], flush=True)
            print(errors, flush=True)
            raise
        finally:
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--captures", type=Path)
    run(parser.parse_args().captures)
