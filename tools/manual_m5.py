"""Build a self-contained, script-free Chinese user guide. Release-only dependency: Pandoc 3."""

import argparse
import base64
import html
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"


def url(file, media):
    return "data:" + media + ";base64," + base64.b64encode(file.read_bytes()).decode()


def section(title, anchor, file):
    body = "\n".join((DOCS / file).read_text().splitlines()[4:])
    body = body.replace("[M4 回退说明](m4.md)", "源码包 docs/m4.md 内的回退说明")
    rendered = subprocess.run(
        ["pandoc", "-f", "gfm", "-t", "html5", "--wrap=none", "--no-highlight"],
        input=body,
        text=True,
        capture_output=True,
        check=True,
    ).stdout
    nav = []

    def heading(match):
        label = match.group(1)
        slug = f"{anchor}-{len(nav) + 1}"
        nav.append(f'<a href="#{slug}">{label}</a>')
        return f'<h2 id="{slug}">{label}</h2>'

    rendered = re.sub(r"<h2[^>]*>(.*?)</h2>", heading, rendered)

    def image(match):
        source, alt = match.groups()
        path = (DOCS / source).resolve()
        assert path.parent == DOCS / "screens"
        return f'<figure><img alt="{alt}" src="{url(path, "image/png")}"><figcaption>{alt}</figcaption></figure>'

    rendered = re.sub(r'<p><img src="(screens/[^"]+)" alt="([^"]*)"\s*/?></p>', image, rendered)
    rendered = rendered.replace("<table>", '<div class="grid"><table>').replace(
        "</table>", "</table></div>"
    )
    return (
        f'<section id="{anchor}"><p class="overline">{title}</p>'
        + rendered
        + '<a class="back" href="#index">目录</a></section>',
        f"<h3>{title}</h3>" + "".join(nav),
    )


def render():
    user, userlinks = section("使用手册", "guide", "guide.md")
    setup, setuplinks = section("安装与维护", "install", "install.md")
    samples = []
    for path in sorted((ROOT / "examples").glob("*.json")):
        name = html.escape(json.loads(path.read_text())["doc"]["name"])
        samples.append(f'<a download="{path.name}" href="{url(path, "application/json")}">↓ {name}</a>')
    header = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:">
    <title>RecipeInk 配方墨水 · 使用手册</title>
    <style>{(ROOT / "tools/manual_m5.css").read_text()}</style><body id="home">
    <header><a class="brand" href="#home">{(ROOT / "app/web/mark.svg").read_text()} RecipeInk</a>
    <span>配方墨水　/　2.0.0-m5</span></header>
    <div class="layout"><aside id="index"><nav>{userlinks}{setuplinks}</nav></aside>
    <main><div class="lead"><span>离线手册　/　M5</span><h1>从一份配方到一组制作卡</h1>
    <p>手填或导入配方，核对每杯和合计用量，再为手边的屏幕选好方向与页序。</p>
    <div class="actions"><a href="#install">安装与升级</a><a href="#guide-4">试做三种饮品</a><a href="#index">目录</a></div></div>
    <details><summary>下载四份练习配方 · JSON</summary><p>点饮品名称保存文件。在配方库点「导入」，每次选择一份。</p>
    <div class="examples">{"".join(samples)}</div></details>"""
    page = header + user + setup + "</main></div></body></html>"
    assert "screens/" not in page and page.count("<figure>") == 8 and len(samples) == 4
    return page


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.parse_args().out.write_text(render())
