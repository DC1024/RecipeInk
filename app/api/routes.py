"""Shared operation definitions across milestones."""
from dataclasses import dataclass

from app.api import models as m
from app.domain import offline as o
from app.domain.catalog import Slot
from app.domain.display import Confirm, Manifest, NextFrame, PlanRequest, Preview, Publication
from app.domain.recipe import Recipe, RecipeRef, RecipeVersion


@dataclass(frozen=True)
class Operation:
    method: str
    path: str
    name: str
    title: str
    access: str
    body: type | str | None = None
    result: type | str | None = None
    query: tuple[str, ...] = ()
    created: bool = False


def catalogue() -> list[Operation]:
    ops = []

    def add(method, path, name, title, *, access="admin", body=None, out=None,
            query=(), created=False):
        ops.append(Operation(method, path, name, title, access, body, out, query, created))

    r = "/api/recipes"
    one = r + "/{id}"
    versions = one + "/versions"
    c = "/api/collections"
    s = "/api/settings"
    d = "/api/display"
    targets = "/api/devices"
    device = "/api/device"
    screen = "/api/screen/{token}"
    pagination = ("offset", "limit")

    add("GET", "/healthz", "health", "服务就绪检查", access="public", out=m.Health)
    add("POST", "/api/setup", "setup", "受限首次初始化", access="bootstrap", body=m.Login,
        out=m.Identity, created=True)
    add("POST", "/api/login", "login", "管理员登录", access="public", body=m.Login, out=m.Identity)
    add("POST", "/api/logout", "logout", "注销当前会话")
    add("GET", "/api/me", "identity", "读取自身身份", access="optional", out=m.Identity)
    add("PUT", s + "/password", "changePassword", "改密并使旧会话失效", body=m.PasswordChange)
    add("GET", r, "listRecipes", "列出公开配方", access="optional", out=m.Listing[m.RecipeSummary],
        query=(*pagination, "q", "category", "tag", "origin", "favorite"))
    add("GET", one, "getRecipe", "读取当前公开正文", access="public", out=RecipeVersion)
    add("POST", r, "createRecipe", "手动新建", body=Recipe, out=RecipeRef, created=True)
    add("PUT", one, "editRecipe", "检查版本后编辑", body=m.Edit, out=RecipeRef)
    add("GET", one + "/delete-impact", "deleteImpact", "预览删除影响", out=m.DeleteImpact)
    add("DELETE", one, "deleteRecipe", "确认删除整份配方", query=("preview_id!", "expected_version!"))
    add("GET", one + "/preferences", "getPreferences", "读取个人记录", out=m.Preferences)
    add("PUT", one + "/preferences", "setPreferences", "替换个人记录", body=m.Preferences)
    add("POST", one + "/copy", "copyRecipe", "指定版本另存为新配方", body=m.Copy, out=RecipeRef, created=True)
    add("GET", versions, "listHistory", "查看保留版本", out=m.Listing[m.HistoryEntry], query=pagination)
    add("GET", versions + "/{n}", "historyDetail", "读取历史正文", out=RecipeVersion)
    add("POST", versions + "/{n}/restore", "restoreRecipe", "恢复为新版本", body=m.Expected, out=RecipeRef)
    add("GET", s + "/history", "getLimit", "读取历史上限", out=m.HistoryLimit)
    add("PUT", s + "/history", "setLimit", "降低上限需先预览", body=m.SetHistoryLimit)
    add("POST", "/api/history/preview", "cleanupPreview", "预览裁剪范围", body=m.Cleanup, out=m.CleanupImpact)
    add("POST", "/api/history/cleanup", "cleanupOnce", "一次性清理旧版", body=m.CleanupConfirm)
    add("GET", "/api/slots", "listSlots", "查询参数词典", out=m.Listing[Slot], access="public", query=pagination)
    add("GET", "/api/tags", "tags", "读取标签与推荐规则", out=m.TagMap, access="public")
    add("POST", "/api/slots", "addSlot", "新增全局参数定义", body=Slot, out=Slot, created=True)
    add("PUT", "/api/ingredient-aliases", "setAlias", "确认单个原料别名", body=m.Alias)
    dictionary = s + "/dictionary"
    packs = "/api/packs"
    pack = packs + "/{pack_id}"
    add("GET", dictionary, "readDictionary", "读取自定义词典", out=o.DictionaryState)
    add("PUT", dictionary, "setDictionary", "保存自定义词典", body=o.DictionaryState, out=o.DictionaryState)
    add("POST", dictionary + "/preview", "mergeDictionary", "预览合并词典", body=o.Glossary, out=o.MergePreview)
    add("GET", packs, "listPacks", "列出离线配方包", out=o.PackList)
    add("POST", packs + "/build", "buildPack", "用已收录配方制作配方包", body=o.BuildPack, out=o.Pack)
    add("POST", packs + "/preview", "previewPack", "预览离线配方包", body=o.Pack, out=o.PackPreview)
    add("POST", packs, "installPack", "安装或升级配方包", body=o.Install)
    add("GET", pack, "getPack", "导出离线配方包", out=o.Pack)
    add("PUT", pack, "togglePack", "启用或停用配方包", body=o.Toggle)
    add("DELETE", pack, "removePack", "卸载配方包", body=o.Remove)
    add("POST", "/api/localize/preview", "batchPreview", "预览当前配方本地化", body=m.BatchLocalize, out=m.BatchReview)
    add("POST", "/api/localize/apply", "batchApply", "按选项保存本地化版本", body=m.ApplyLocalize)
    add("POST", "/api/localize", "localize", "预览配方本地化", body=m.LocalizeRequest, out=m.Localized)
    add("POST", "/api/search", "search", "查找临时候选", body=m.Search, out=m.SearchResult)
    add("POST", r + "/capture", "capture", "幂等收录编辑后的候选", body=m.Capture, out=RecipeRef, created=True)
    add("GET", c, "listCollections", "列出常用组合", out=m.Listing[m.SavedCollection], query=pagination)
    add("POST", c, "createCollection", "保存常用组合", body=m.Collection, out=m.SavedCollection, created=True)
    add("GET", c + "/{id}", "getCollection", "读取组合", out=m.SavedCollection)
    add("PUT", c + "/{id}", "editCollection", "替换组合及排序", body=m.EditCollection, out=m.SavedCollection)
    add("DELETE", c + "/{id}", "deleteCollection", "删除组合", query=("expected_revision!",))
    add("POST", d + "/preview", "preview", "生成预览与溢出提示", body=PlanRequest, out=Preview)
    add("GET", d + "/preview/{preview_id}/frame", "previewFrame", "读取草稿预览图", query=("page!",), out="image/png")
    add("POST", d + "/current", "publish", "确认并切换本次展示", body=Confirm, out=Publication, created=True)
    add("POST", d + "/export", "exportPages", "导出正读或设备图", body=m.Export, out="image/png application/zip")
    add("GET", d + "/saved/{target_id}", "savedDisplay", "查看已保存的展示", out=m.SavedDisplay)
    add("POST", d + "/saved/export", "savedExport", "重新下载已保存的展示", body=m.SavedExport, out="image/png application/zip")
    add("POST", d + "/random", "randomPreview", "随机选择并预览", body=m.RandomRequest, out=m.RandomResult)
    add("POST", d + "/mode", "carousel", "设置网页本机轮播间隔", body=m.Mode)
    add("GET", "/screen/{token}", "reader", "打开阅读页面", access="screen", out="text/html")
    add("GET", screen, "readScreen", "读取已分配批次", access="screen", out=m.Screen)
    add("GET", screen + "/events", "screenEvents", "订阅批次变更", access="screen", out="text/event-stream")
    add("GET", targets, "listTargets", "读取已登记目标", out=m.Listing[m.SavedTarget], query=pagination)
    add("POST", targets, "createTarget", "登记目标能力", body=m.Target, out=m.SavedTarget, created=True)
    add("PUT", targets + "/{id}", "editTarget", "修改设备配置或方向", body=m.UpdateTarget, out=m.SavedTarget)
    add("DELETE", targets + "/{id}", "deleteTarget", "解除目标与授权", query=("expected_revision!",))
    add("GET", targets + "/{id}/test-card", "testCard", "下载方向测试卡", out="image/png")
    add("POST", targets + "/{id}/screen-token", "screenGrant", "签发专用阅读地址令牌", out=m.ScreenGrant)
    add("POST", targets + "/{id}/pair-code", "pairCode", "签发短期配对码", out=m.PairCode)
    add("POST", targets + "/{id}/revoke", "revoke", "撤销目标授权", body=m.Revoke)
    add("POST", device + "/pair", "pair", "一次性配对", access="pair", body=m.Pair, out=m.Grant)
    add("GET", device + "/next", "nextFrame", "检查当前批次", access="device", out=NextFrame)
    add("GET", device + "/manifest", "manifest", "按批次读取完整清单", access="device", query=("batch!",), out=Manifest)
    add("GET", device + "/frame", "frame", "按批次与页码取图", access="device", query=("batch!", "page!"), out="image/png")
    add("GET", s + "/llm", "readModel", "读取脱敏连接配置", out=m.ModelRead)
    add("PUT", s + "/llm", "setModel", "保存模型配置", body=m.ModelWrite)
    add("POST", s + "/llm/test", "testModel", "测试已保存连接", out=m.ModelTest)
    add("GET", s + "/llm/models", "modelNames", "查询端点模型列表", out=m.Models)
    add("GET", one + "/export", "exportRecipe", "导出当前公开配方", access="public", out=m.Share)
    add("GET", versions + "/{n}/export", "exportVersion", "导出指定历史版", out=m.Share)
    add("POST", r + "/import", "importRecipe", "导入为新配方", body=m.Share, out=RecipeRef, created=True)
    add("GET", "/api/usage", "usage", "统计配方和存储量", out=m.Usage)
    add("POST", "/api/backup", "backup", "导出完整备份", out="application/zip")
    add("POST", "/api/restore/preview", "verifyBackup", "验证恢复包和影响范围", body="application/zip", out=m.RestorePlan)
    add("POST", "/api/restore", "restore", "确认替换已验证的库", body=m.Restore)
    add("POST", "/api/cache/clear", "clearCache", "只清理可重建的图片缓存", out=m.Usage)
    add("POST", "/api/restore/cleanup/preview", "previewCleanup", "清点可清理的过期恢复暂存", out=m.CleanupPlan)
    add("POST", "/api/restore/cleanup", "applyCleanup", "确认清理已核对的恢复暂存",
        body=m.ConfirmCleanup, out=m.CleanupResult)
    return ops


M1_OPERATIONS = frozenset("""
    health setup login logout identity changePassword
    listRecipes getRecipe createRecipe editRecipe deleteImpact deleteRecipe
    getPreferences setPreferences copyRecipe listHistory historyDetail restoreRecipe
    getLimit setLimit cleanupPreview cleanupOnce listSlots tags addSlot setAlias
    exportRecipe exportVersion importRecipe usage
""".split())


def m1_catalogue():
    return [op for op in catalogue() if op.name in M1_OPERATIONS]


M2_OPERATIONS = M1_OPERATIONS | frozenset("""
    listCollections createCollection getCollection editCollection deleteCollection
    preview previewFrame publish exportPages savedDisplay savedExport randomPreview carousel
    reader readScreen screenEvents listTargets createTarget editTarget deleteTarget testCard screenGrant revoke
""".split())


def m2_catalogue():
    return [op for op in catalogue() if op.name in M2_OPERATIONS]


M3_OPERATIONS = M2_OPERATIONS | frozenset("""
    search capture readModel setModel testModel modelNames
""".split())


def m3_catalogue():
    return [op for op in catalogue() if op.name in M3_OPERATIONS]

M4_OPERATIONS = M3_OPERATIONS | frozenset("""
    pairCode pair nextFrame manifest frame backup verifyBackup restore clearCache
""".split())


def m4_catalogue():
    return [op for op in catalogue() if op.name in M4_OPERATIONS]


M6_OPERATIONS = M4_OPERATIONS | {"localize"}


def m6_catalogue():
    return [op for op in catalogue() if op.name in M6_OPERATIONS]


M8_OPERATIONS = M6_OPERATIONS | frozenset("""
    readDictionary setDictionary mergeDictionary listPacks buildPack previewPack
    installPack getPack togglePack removePack
""".split())


def m8_catalogue():
    return [op for op in catalogue() if op.name in M8_OPERATIONS]


M9_OPERATIONS = M8_OPERATIONS | {"batchPreview", "batchApply"}


def m9_catalogue():
    return [op for op in catalogue() if op.name in M9_OPERATIONS]


M13_OPERATIONS = M9_OPERATIONS | {"previewCleanup", "applyCleanup"}
