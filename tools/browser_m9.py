"""Mobile selective preview, batch saving and dictionary entry from the editor."""
import argparse
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

from tests.test_m9 import DOC
from tools.browser_test import server


def run(out):
    with TemporaryDirectory() as home, server(home) as url, sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
        page = browser.new_page(locale="zh-CN", viewport={"width": 390, "height": 844})
        page.set_default_timeout(8500)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        client = page.request
        headers = {"X-RecipeInk": "1", "X-Setup-Token": Path(home, "setup-token").read_text().strip()}
        assert client.post(url + "/api/setup", data={"password": "localize-test"}, headers=headers).ok
        for name in ("Gin and Tonic", "Martini"):
            assert client.post(url + "/api/recipes", data=dict(DOC, name=name), headers=headers).ok
        page.goto(url)
        page.click("#batchLocalize")
        page.uncheck("#chooseAll")
        submit = page.locator("#modal [type=submit]")
        expect(submit).to_be_disabled()
        page.check('[data-group="1"]')
        page.uncheck('[data-choice="1"][value="0"]')
        expect(submit).to_be_enabled()
        assert page.locator("#modal").evaluate("e => e.scrollWidth <= e.clientWidth+1")
        if out:
            out.mkdir(exist_ok=True, parents=True)
            page.screenshot(path=out/"m9-review.png")
        with page.expect_response("**/api/localize/apply") as response:
            submit.click()
        assert response.value.ok
        expect(page.locator("#modal")).not_to_be_visible()
        recipe = url + "/api/recipes/"
        assert client.get(recipe+"1").json()["doc"]["name"] == "Gin and Tonic"
        assert client.get(recipe+"1").json()["version"] == 2
        assert client.get(recipe+"2").json()["version"] == 1
        page.goto(url + "/recipe/1/edit")
        page.click("#ingredientTerm")
        page.select_option('#modal select[name=source]', "Fruit mix")
        page.fill('#modal input[name=target]', "混合果汁")
        submit.click()
        expect(page.locator('[data-field="ingredients.1.name"]')).to_have_value("混合果汁")
        assert client.get(recipe+"1").json()["version"] == 2
        page.click('#editor [type=submit]')
        expect(page.locator("#localize")).to_be_visible()
        assert client.get(recipe+"1").json()["doc"]["ingredients"][1]["name"] == "混合果汁"
        assert not errors, errors
        browser.close()
        print("M9 selective review, batch versions and editor dictionary passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path)
    run(parser.parse_args().out)
