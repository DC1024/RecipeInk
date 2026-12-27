# RecipeInk 全阶段接口索引

由 `python -m tools.export_contracts` 生成。权限、确认流程与状态码见[设计说明](architecture.md)。
这里列出全部规划接口，已实现的操作按首次开放阶段标注，M5 沿用 M4 接口。本地化见 [M6 记录](m6.md)，多源检索见 [M7 记录](m7.md)，词典与离线包见 [M8 记录](m8.md)，批量本地化见 [M9 记录](m9.md)。

| 操作 | 路径 | 权限 | 请求体 | 成功结果 |
| --- | --- | --- | --- | --- |
| M1 · 服务就绪检查 | `GET /healthz` | public | — | Health |
| M1 · 受限首次初始化 | `POST /api/setup` | bootstrap | Login | Identity |
| M1 · 管理员登录 | `POST /api/login` | public | Login | Identity |
| M1 · 注销当前会话 | `POST /api/logout` | admin | — | 204 |
| M1 · 读取自身身份 | `GET /api/me` | optional | — | Identity |
| M1 · 改密并使旧会话失效 | `PUT /api/settings/password` | admin | PasswordChange | 204 |
| M1 · 列出公开配方 | `GET /api/recipes` | optional | — | Listing[RecipeSummary] |
| M1 · 读取当前公开正文 | `GET /api/recipes/{id}` | public | — | RecipeVersion |
| M1 · 手动新建 | `POST /api/recipes` | admin | Recipe | RecipeRef |
| M1 · 检查版本后编辑 | `PUT /api/recipes/{id}` | admin | Edit | RecipeRef |
| M1 · 预览删除影响 | `GET /api/recipes/{id}/delete-impact` | admin | — | DeleteImpact |
| M1 · 确认删除整份配方 | `DELETE /api/recipes/{id}` | admin | — | 204 |
| M1 · 读取个人记录 | `GET /api/recipes/{id}/preferences` | admin | — | Preferences |
| M1 · 替换个人记录 | `PUT /api/recipes/{id}/preferences` | admin | Preferences | 204 |
| M1 · 指定版本另存为新配方 | `POST /api/recipes/{id}/copy` | admin | Copy | RecipeRef |
| M1 · 查看保留版本 | `GET /api/recipes/{id}/versions` | admin | — | Listing[HistoryEntry] |
| M1 · 读取历史正文 | `GET /api/recipes/{id}/versions/{n}` | admin | — | RecipeVersion |
| M1 · 恢复为新版本 | `POST /api/recipes/{id}/versions/{n}/restore` | admin | Expected | RecipeRef |
| M1 · 读取历史上限 | `GET /api/settings/history` | admin | — | HistoryLimit |
| M1 · 降低上限需先预览 | `PUT /api/settings/history` | admin | SetHistoryLimit | 204 |
| M1 · 预览裁剪范围 | `POST /api/history/preview` | admin | Cleanup | CleanupImpact |
| M1 · 一次性清理旧版 | `POST /api/history/cleanup` | admin | CleanupConfirm | 204 |
| M1 · 查询参数词典 | `GET /api/slots` | public | — | Listing[Slot] |
| M1 · 读取标签与推荐规则 | `GET /api/tags` | public | — | TagMap |
| M1 · 新增全局参数定义 | `POST /api/slots` | admin | Slot | Slot |
| M1 · 确认单个原料别名 | `PUT /api/ingredient-aliases` | admin | Alias | 204 |
| M8 · 读取自定义词典 | `GET /api/settings/dictionary` | admin | — | DictionaryState |
| M8 · 保存自定义词典 | `PUT /api/settings/dictionary` | admin | DictionaryState | DictionaryState |
| M8 · 预览合并词典 | `POST /api/settings/dictionary/preview` | admin | Glossary | MergePreview |
| M8 · 列出离线配方包 | `GET /api/packs` | admin | — | PackList |
| M8 · 用已收录配方制作配方包 | `POST /api/packs/build` | admin | BuildPack | Pack |
| M8 · 预览离线配方包 | `POST /api/packs/preview` | admin | Pack | PackPreview |
| M8 · 安装或升级配方包 | `POST /api/packs` | admin | Install | 204 |
| M8 · 导出离线配方包 | `GET /api/packs/{pack_id}` | admin | — | Pack |
| M8 · 启用或停用配方包 | `PUT /api/packs/{pack_id}` | admin | Toggle | 204 |
| M8 · 卸载配方包 | `DELETE /api/packs/{pack_id}` | admin | Remove | 204 |
| M9 · 预览当前配方本地化 | `POST /api/localize/preview` | admin | BatchLocalize | BatchReview |
| M9 · 按选项保存本地化版本 | `POST /api/localize/apply` | admin | ApplyLocalize | 204 |
| M6 · 预览配方本地化 | `POST /api/localize` | admin | LocalizeRequest | Localized |
| M3 · 查找临时候选 | `POST /api/search` | admin | Search | SearchResult |
| M3 · 幂等收录编辑后的候选 | `POST /api/recipes/capture` | admin | Capture | RecipeRef |
| M2 · 列出常用组合 | `GET /api/collections` | admin | — | Listing[SavedCollection] |
| M2 · 保存常用组合 | `POST /api/collections` | admin | Collection | SavedCollection |
| M2 · 读取组合 | `GET /api/collections/{id}` | admin | — | SavedCollection |
| M2 · 替换组合及排序 | `PUT /api/collections/{id}` | admin | EditCollection | SavedCollection |
| M2 · 删除组合 | `DELETE /api/collections/{id}` | admin | — | 204 |
| M2 · 生成预览与溢出提示 | `POST /api/display/preview` | admin | PlanRequest | Preview |
| M2 · 读取草稿预览图 | `GET /api/display/preview/{preview_id}/frame` | admin | — | image/png |
| M2 · 确认并切换本次展示 | `POST /api/display/current` | admin | Confirm | Publication |
| M2 · 导出正读或设备图 | `POST /api/display/export` | admin | Export | image/png application/zip |
| M2 · 查看已保存的展示 | `GET /api/display/saved/{target_id}` | admin | — | SavedDisplay |
| M2 · 重新下载已保存的展示 | `POST /api/display/saved/export` | admin | SavedExport | image/png application/zip |
| M2 · 随机选择并预览 | `POST /api/display/random` | admin | RandomRequest | RandomResult |
| M2 · 设置网页本机轮播间隔 | `POST /api/display/mode` | admin | Mode | 204 |
| M2 · 打开阅读页面 | `GET /screen/{token}` | screen | — | text/html |
| M2 · 读取已分配批次 | `GET /api/screen/{token}` | screen | — | Screen |
| M2 · 订阅批次变更 | `GET /api/screen/{token}/events` | screen | — | text/event-stream |
| M2 · 读取已登记目标 | `GET /api/devices` | admin | — | Listing[SavedTarget] |
| M2 · 登记目标能力 | `POST /api/devices` | admin | Target | SavedTarget |
| M2 · 修改设备配置或方向 | `PUT /api/devices/{id}` | admin | UpdateTarget | SavedTarget |
| M2 · 解除目标与授权 | `DELETE /api/devices/{id}` | admin | — | 204 |
| M2 · 下载方向测试卡 | `GET /api/devices/{id}/test-card` | admin | — | image/png |
| M2 · 签发专用阅读地址令牌 | `POST /api/devices/{id}/screen-token` | admin | — | ScreenGrant |
| M4 · 签发短期配对码 | `POST /api/devices/{id}/pair-code` | admin | — | PairCode |
| M2 · 撤销目标授权 | `POST /api/devices/{id}/revoke` | admin | Revoke | 204 |
| M4 · 一次性配对 | `POST /api/device/pair` | pair | Pair | Grant |
| M4 · 检查当前批次 | `GET /api/device/next` | device | — | NextFrame |
| M4 · 按批次读取完整清单 | `GET /api/device/manifest` | device | — | Manifest |
| M4 · 按批次与页码取图 | `GET /api/device/frame` | device | — | image/png |
| M3 · 读取脱敏连接配置 | `GET /api/settings/llm` | admin | — | ModelRead |
| M3 · 保存模型配置 | `PUT /api/settings/llm` | admin | ModelWrite | 204 |
| M3 · 测试已保存连接 | `POST /api/settings/llm/test` | admin | — | ModelTest |
| M3 · 查询端点模型列表 | `GET /api/settings/llm/models` | admin | — | Models |
| M1 · 导出当前公开配方 | `GET /api/recipes/{id}/export` | public | — | Share |
| M1 · 导出指定历史版 | `GET /api/recipes/{id}/versions/{n}/export` | admin | — | Share |
| M1 · 导入为新配方 | `POST /api/recipes/import` | admin | Share | RecipeRef |
| M1 · 统计配方和存储量 | `GET /api/usage` | admin | — | Usage |
| M4 · 导出完整备份 | `POST /api/backup` | admin | — | application/zip |
| M4 · 验证恢复包和影响范围 | `POST /api/restore/preview` | admin | application/zip | RestorePlan |
| M4 · 确认替换已验证的库 | `POST /api/restore` | admin | Restore | 204 |
| M4 · 只清理可重建的图片缓存 | `POST /api/cache/clear` | admin | — | Usage |
| M13 · 清点可清理的过期恢复暂存 | `POST /api/restore/cleanup/preview` | admin | — | CleanupPlan |
| M13 · 确认清理已核对的恢复暂存 | `POST /api/restore/cleanup` | admin | ConfirmCleanup | CleanupResult |
