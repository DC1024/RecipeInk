"""Build just the public landing page, without copying any application data."""
from html.parser import HTMLParser
from pathlib import Path
import re
import shutil
import sys

SITE = Path(__file__).resolve().parent
ROOT = SITE.parent
SCREENS = ("library", "m7-search", "m8-settings", "m9-review", "ink-latte", "ink-workbench", "together-workbench", "together-landscape", "together-portrait")
FILES = {
    "index.html": SITE / "index.html",
    "page.css": SITE / "page.css",
    "page.js": SITE / "page.js",
    "assets/mark.svg": ROOT / "app/web/mark.svg",
    "assets/latte.webp": ROOT / "app/web/ink/latte.webp",
    **{f"assets/{name}.png": ROOT / f"docs/screens/{name}.png" for name in SCREENS},
    **{f"assets/{name}": SITE / "assets" / name
       for name in ("table.webp", "serif.woff2", "FONT-LICENSE.txt")},
}


class References(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = set()
        self.urls = set()

    def handle_starttag(self, tag, attrs):
        for key, value in attrs:
            if key == "id":
                if value in self.ids:
                    raise ValueError(f"Duplicate ID {value}")
                self.ids.add(value)
            if key in ("src", "href"):
                self.urls.add(value)


def build(out):
    if out.exists() and any(out.iterdir()):
        raise ValueError("Choose an empty output directory")
    html = FILES["index.html"].read_text(encoding="utf-8")
    refs = References()
    refs.feed(html)
    refs.urls.update(re.findall(r'url\("([^"]+)"\)', FILES["page.css"].read_text()))
    for url in refs.urls:
        if url.startswith("https://") or url in FILES:
            continue
        if url.startswith("#") and url[1:] in refs.ids:
            continue
        raise ValueError(f"Broken or non-relative URL {url}")
    commands = html.split('<code id="commands">', 1)[1].split("</code>", 1)[0]
    if commands not in (ROOT / "README.md").read_text(encoding="utf-8"):
        raise ValueError("Keep the Docker example in sync with README.md")
    for path, source in FILES.items():
        if source.is_symlink() or not source.is_file() or not source.resolve().is_relative_to(ROOT):
            raise ValueError(f"Unexpected input {source}")
        dst = out / path
        dst.parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(source, dst)
    print(f"{len(FILES)} static files, {sum(p.stat().st_size for p in FILES.values())} bytes")


if __name__ == "__main__":
    build(Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "dist/site")
