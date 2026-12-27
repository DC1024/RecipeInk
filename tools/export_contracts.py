"""Regenerate standalone JSON Schemas and OpenAPI from typed contracts."""
import argparse
import json
from pathlib import Path

from app.api.spec import openapi

from app.api.models import SearchResult, Share
from app.api.routes import catalogue, m1_catalogue, m2_catalogue, m3_catalogue, m4_catalogue, m6_catalogue, m8_catalogue, m9_catalogue
from app.display.snapshot import Snapshot
from app.domain.catalog import Catalog
from app.domain.display import Confirm, DeviceProfile, Manifest, NextFrame, PlanRequest, Preview
from app.domain.offline import Glossary, Pack
from app.domain.recipe import Recipe

ROOT = Path(__file__).resolve().parents[1]
DRAFT = "https://json-schema.org/draft/2020-12/schema"
STANDALONE = {
    "recipe": Recipe, "catalog": Catalog, "device-profile": DeviceProfile,
    "display-plan": PlanRequest, "display-confirm": Confirm, "display-preview": Preview,
    "display-snapshot": Snapshot, "next-frame": NextFrame, "manifest": Manifest,
    "candidates": SearchResult, "share": Share, "dictionary": Glossary, "pack": Pack,
}
def artifacts():
    def dump(value):
        return json.dumps(value, ensure_ascii=False, indent=2) + "\n"
    for name, model in STANDALONE.items():
        filename = name + ".v1.schema.json"
        yield "contracts/" + filename, dump({"$schema": DRAFT,
            "$id": "urn:recipeink:" + name + ":v1", **model.model_json_schema()})
    yield "contracts/openapi.json", dump(openapi())
    yield "contracts/openapi.m1.json", dump(openapi(m1_catalogue()))
    yield "contracts/openapi.m2.json", dump(openapi(m2_catalogue()))
    yield "contracts/openapi.m3.json", dump(openapi(m3_catalogue()))
    yield "contracts/openapi.m4.json", dump(openapi(m4_catalogue()))
    yield "contracts/openapi.m5.json", dump(openapi(m4_catalogue(), release="M5"))
    yield "contracts/openapi.m6.json", dump(openapi(m6_catalogue()))
    yield "contracts/openapi.m7.json", dump(openapi(m6_catalogue(), release="M7"))
    yield "contracts/openapi.m8.json", dump(openapi(m8_catalogue(), release="M8"))
    yield "contracts/openapi.m9.json", dump(openapi(m9_catalogue(), release="M9"))
    yield "contracts/openapi.m10.json", dump(openapi(m9_catalogue(), release="M10"))
    yield "contracts/openapi.m11.json", dump(openapi(m9_catalogue(), release="M11"))
    yield "contracts/openapi.m13.json", dump(openapi(catalogue(), release="M13"))
    lines = ["# RecipeInk 全阶段接口索引", "",
             "由 `python -m tools.export_contracts` 生成。权限、确认流程与状态码见[设计说明](architecture.md)。",
             "这里列出全部规划接口，已实现的操作按首次开放阶段标注，M5 沿用 M4 接口。本地化见 [M6 记录](m6.md)，多源检索见 [M7 记录](m7.md)，词典与离线包见 [M8 记录](m8.md)，批量本地化见 [M9 记录](m9.md)。", "",
             "| 操作 | 路径 | 权限 | 请求体 | 成功结果 |", "| --- | --- | --- | --- | --- |"]
    active = {op.name for op in m1_catalogue()}
    stage2 = {op.name for op in m2_catalogue()}
    stage3 = {op.name for op in m3_catalogue()}
    stage8 = {op.name for op in m8_catalogue()} - {op.name for op in m6_catalogue()}
    for op in catalogue():
        body = getattr(op.body, "__name__", op.body or "—")
        result = getattr(op.result, "__name__", op.result or "204")
        lines.append(f"| {'M1 · ' if op.name in active else 'M2 · ' if op.name in stage2 else 'M3 · ' if op.name in stage3 else 'M6 · ' if op.name == 'localize' else 'M8 · ' if op.name in stage8 else 'M9 · ' if op.name in {'batchPreview', 'batchApply'} else 'M13 · ' if op.name in {'previewCleanup', 'applyCleanup'} else 'M4 · '}{op.title} | `{op.method} {op.path}` | {op.access} | {body} | {result} |")
    yield "docs/api.md", "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    changed = []
    for path, data in artifacts():
        file = ROOT / path
        if args.check:
            if not file.exists() or file.read_text() != data:
                changed.append(path)
        else:
            file.write_text(data)
    if changed:
        raise SystemExit("Contract drift: " + ", ".join(changed))
    print(f"{len(STANDALONE)} JSON Schemas, {len(catalogue())} operations, OpenAPI 3.1")


if __name__ == "__main__":
    main()
