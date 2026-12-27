"""Package the versioned source tree, examples and measured evidence. No data or runtime volumes."""

import argparse
import hashlib
import json
import re
import zipfile
from pathlib import Path

from fastapi.openapi.models import OpenAPI
from PIL import Image
from tools.export_contracts import artifacts
from tools.report_m5 import summarize

ROOT = Path(__file__).resolve().parents[1]
ROOT_FILES = (
    ".gitignore",
    ".dockerignore",
    "Dockerfile",
    "README.md",
    "CHANGELOG.md",
    "NOTICE.md",
    "LICENSE",
    ".github/workflows/release.yml",
    ".github/workflows/pages.yml",
    "website/build.py",
    "website/index.html",
    "website/page.css",
    "website/page.js",
    "website/assets/table.svg",
    "website/assets/serif.woff2",
    "website/assets/FONT-LICENSE.txt",
    "compose.yaml",
    "compose.ghcr.yaml",
    ".github/workflows/ci.yml",
    "compose.limits.yaml",
    "requirements.txt",
    "requirements-browser.txt",
    "requirements-dev.txt",
)
PATTERNS = (
    "app/**/*.py",
    "app/db/migrations/*.sql",
    "app/resources/*.json",
    "app/resources/fonts/*.ttc",
    "app/resources/fonts/COPYRIGHT",
    "app/web/*.css",
    "app/web/*.svg",
    "app/web/ink/*.png",
    "app/web/ink/catalog.json",
    "tools/ink/*.svg",
    "app/web/*.js",
    "app/web/packs/*.json",
    "app/web/*.html",
    "contracts/*.json",
    "docs/*.md",
    "docs/runtime-licenses.txt",
    "docs/benchmark-m*.json",
    "docs/screens/*.png",
    "docs/evidence/m5/*.jsonl",
    "docs/evidence/m5/*.json",
    "docs/evidence/m13/*.json",
    "examples/*.json",
    "tests/*.py",
    "tests/fixtures/*.json",
    "tools/*.py",
    "tools/manual_m5.css",
)


def members():
    result = {ROOT / p for p in ROOT_FILES}
    for pattern in PATTERNS:
        result.update(ROOT.glob(pattern))
    for file in sorted(result):
        if not file.is_file() or file.is_symlink() or file.resolve() != file:
            raise ValueError("Unexpected file or symlink " + str(file))
        parts = file.relative_to(ROOT).parts
        if set(parts).intersection({"data", "secrets", "dist", ".venv", "keys", "__pycache__"}):
            raise ValueError("Runtime files cannot enter the package")
    return result


def verify(files):
    for relative, data in artifacts():
        if (ROOT / relative).read_text() != data:
            raise ValueError("Stale contract " + relative)
    for path in files:
        if path.suffix == ".md":
            for target in re.findall(r"\]\(([^)]*)\)", path.read_text()):
                if target.startswith(("https://", "http://")):
                    continue
                dest = (path.parent / target).resolve()
                if dest not in files and not any(dest in member.parents for member in files):
                    raise ValueError(f"Missing archive member linked from {path}: {target}")
        elif path.suffix == ".png":
            with Image.open(path) as img:
                img.verify()
        elif path.name.startswith("openapi") and path.suffix == ".json":
            OpenAPI.model_validate_json(path.read_bytes())
    evidence = ROOT / "docs/evidence/m5"
    if summarize(evidence) != json.loads((ROOT / "docs/benchmark-m5.json").read_text()):
        raise ValueError("Packaged report does not match recorded evidence")


def package(out):
    files = members()
    verify(files)
    with zipfile.ZipFile(out, "x") as archive:
        for path in sorted(files):
            name = "recipeink/" + path.relative_to(ROOT).as_posix()
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(
                info, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9
            )
    with zipfile.ZipFile(out) as archive:
        bad = archive.testzip()
        if bad:
            raise ValueError("ZIP verification failed: " + bad)
    with out.open("rb") as fp:
        print(hashlib.file_digest(fp, "sha256").hexdigest(), out.name)
    print(len(files), "files", out.stat().st_size, "bytes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    package(parser.parse_args().out)
