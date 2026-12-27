"""OpenAPI document for a chosen set of catalogue operations."""
import re

from pydantic import TypeAdapter
from pydantic.json_schema import models_json_schema

from app import __version__
from app.api.models import Error
from app.api.routes import catalogue
from app.domain.recipe import Key, Positive, Ref

SECURITY = {
    "admin": [{"session": []}], "optional": [{}, {"session": []}],
    "device": [{"device": []}], "bootstrap": [{"bootstrap": []}],
    # OpenAPI cannot express credentials embedded in a path or a JSON request body.
    "screen": [], "pair": [], "public": [],
}
ERRORS = {
    "401": "未登录或无效凭证", "403": "未授权", "404": "目标不存在", "409": "版本、预览或引用冲突",
    "410": "批次或临时对象过期", "422": "参数或结构不合法", "429": "请求过于频繁",
    "503": "资源暂不可用，可重试", "504": "外部服务超时",
}


def parameter(name, loc, path):
    required = name.endswith("!") or loc == "path"
    key = name.rstrip("!")
    if key == "id" and path.startswith("/api/devices/"):
        schema = TypeAdapter(Ref).json_schema()
    elif key in {"page", "expected_version", "expected_revision", "n", "id"}:
        schema = TypeAdapter(Positive).json_schema()
    elif key in {"preview_id", "batch", "token", "target_id"}:
        schema = TypeAdapter(Ref).json_schema()
    elif key in {"category", "tag", "pack_id"}:
        schema = TypeAdapter(Key).json_schema()
    else:
        schema = {
            "q": {"type": "string", "maxLength": 200},
            "offset": {"type": "integer", "minimum": 0, "default": 0},
            "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 25},
            "favorite": {"type": "boolean"},
            "origin": {"type": "string", "enum": ["manual", "llm", "public_api", "import", "builtin", "pack"]},
            "If-None-Match": {"type": "string"},
        }[key]
    data = {"name": key, "in": loc, "required": required, "schema": schema}
    if key == "favorite":
        data["description"] = "仅管理员可用，匿名显式指定时返回 403"
    if key == "token":
        data["description"] = "必需的目标阅读凭证，仅授权该目标，日志中脱敏"
    return data


def openapi(ops=None, *, release=None):
    complete = ops is None
    if complete:
        ops = catalogue()
    stages = (("applyCleanup", "M13"), ("batchApply", "M9"), ("listPacks", "M8"), ("localize", "M6"), ("backup", "M4"), ("search", "M3"), ("publish", "M2"))
    names = {op.name for op in ops}
    milestone = release or ("M13" if complete else None) or next((stage for name, stage in stages if name in names), "M1")
    version = "2.1.0" if milestone in {"M6", "M7", "M8", "M9", "M10", "M11"} else "2.0.0"
    if milestone == "M13":
        version = __version__
    models = dict.fromkeys([Error] + [m for op in ops for m in [op.body, op.result]
                                      if isinstance(m, type)])
    refs, defs = models_json_schema([(m, "validation") for m in models],
                                   ref_template="#/components/schemas/{model}")

    def content(model):
        if isinstance(model, str):
            return {mime: {"schema": {"type": "string"} if mime.startswith("text/") else {}}
                    for mime in model.split()}
        return {"application/json": {"schema": refs[(model, "validation")]}}

    paths = {}
    for op in ops:
        params = [parameter(k, "path", op.path) for k in re.findall(r"{(\w+)}", op.path)]
        params += [parameter(k, "query", op.path) for k in op.query]
        if op.method != "GET":
            params.append({"name": "X-RecipeInk", "in": "header", "required": False,
                           "schema": {"type": "string", "const": "1"},
                           "description": "无同源 Origin 请求头时必填。跨源写操作均被拒绝。"})
        success = {"description": op.title}
        if op.result:
            success["content"] = content(op.result)
        code = "201" if op.created else "200" if op.result else "204"
        responses = {code: success}
        if op.name == "nextFrame":
            params.append(parameter("If-None-Match", "header", op.path))
            etag = {"ETag": {"required": True, "schema": {"type": "string"}}}
            success["headers"] = etag
            responses.update({"204": {"description": "没有已保存的内容"},
                              "304": {"description": "批次与选页未变", "headers": etag}})
        if op.name in ("readScreen", "savedDisplay"):
            responses["204"] = {"description": "没有已保存的内容"}
        if op.name == "health":
            responses["503"] = {"description": "尚未就绪", "content": content(op.result)}
        else:
            errors = {"422", "503"}
            if op.access != "public" or op.name == "login":
                errors.update({"401", "403"})
            if "{" in op.path or op.method != "GET":
                errors.add("404")
            if op.method != "GET" or op.name == "previewFrame":
                errors.update({"409","403"})
            if op.access in ("screen", "device") or op.name in (
                    "capture", "publish", "previewFrame", "exportPages", "restore", "cleanupOnce"):
                errors.add("410")
            if op.name in ("setup", "login", "changePassword", "pair", "search", "testModel", "modelNames"):
                errors.add("429")
            if op.name in ("search", "testModel", "modelNames"):
                errors.add("504")
            for status in sorted(errors):
                responses[status] = {"$ref": "#/components/responses/E" + status}
        item = {"operationId": op.name, "summary": op.title, "x-access": op.access,
                "security": SECURITY[op.access], "parameters": params, "responses": responses}
        if op.body:
            item["requestBody"] = {"required": True, "content": content(op.body)}
        if op.access == "screen":
            item["description"] = "路径中的专用阅读令牌必须有效且与目标匹配。"
        if op.access == "pair":
            item["description"] = "校验请求体内的短期配对码并原子作废，限制失败次数。"
        paths.setdefault(op.path, {})[op.method.lower()] = item
    components = {
        "schemas": defs["$defs"],
        "securitySchemes": {
            "session": {"type": "apiKey", "in": "cookie", "name": "ri_session"},
            "device": {"type": "apiKey", "in": "header", "name": "X-Device-Token"},
            "bootstrap": {"type": "apiKey", "in": "header", "name": "X-Setup-Token"},
        },
        "responses": {"E" + k: {"description": desc, "content": content(Error)}
                      for k, desc in ERRORS.items()},
    }
    return {"openapi": "3.1.0", "info": {"title": "RecipeInk · 接口设计" if complete else f"RecipeInk {milestone}", "version": version + ("-design" if complete else "" if milestone in {"M11", "M13"} else "-" + milestone.lower())},
            "paths": paths, "components": components}
