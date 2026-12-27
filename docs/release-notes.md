## RecipeInk 2.1.1 · 内存与恢复

- 容器默认限制 glibc 分配区数量。可用 `MALLOC_ARENA_MAX` 覆盖，设为 `0` 可恢复 glibc 默认策略。
- 在 **设置 → 备份与恢复 → 恢复暂存 → 检查暂存文件** 查看范围，确认后只清理本实例可验证、已过期且没有活动锁的暂存。所有 `before-restore-*.zip` 安全备份保留。旧版未签名目录会跳过。
- 补充恢复、分享和模型调用提示。冰拿铁和官网桌面改用项目自绘图，详见[分发清单](https://github.com/DC1024/RecipeInk/blob/v2.1.1/NOTICE.md)。

### 安装与升级

```sh
docker pull ghcr.io/dc1024/recipeink:2.1.1
```

Compose 用户可设置 `RECIPEINK_IMAGE=ghcr.io/dc1024/recipeink:2.1.1`。离线安装请下载 `RecipeInk-2.1.1.zip`、匹配架构的 `.tar.gz` 与 `SHA256SUMS`。`-cards.zip` 仅包含示例卡。两个容量报告来自正式构建。

从 2.1.0 升级无需改表。升级前导出完整备份，停服后另存数据卷、密钥卷和旧镜像摘要。回退请使用匹配的旧镜像与升级前副本。恢复修订 5 备份会清空词典和离线包。

### 测试边界

在 1 核、256 MiB 限额下，M13 修复候选连续混合负载两小时后静置 180 秒，ARM64 常驻内存比对照降低 33.24%，AMD64 降低 6.70%。部分时延有上升，ARM64 混合周期 P95 从 470.92 增至 480.41 ms，AMD64 半小时冒烟周期 P95 从 203.29 增至 309.37 ms。这是合并前固定候选的结果。连续 24 / 72 小时、真机扫码、家庭网络与实体墨水屏仍未验证。

[安装、校验与回退](https://github.com/DC1024/RecipeInk/blob/v2.1.1/docs/install.md) · [候选实测](https://github.com/DC1024/RecipeInk/blob/v2.1.1/docs/m13-fixes.md) · [中文 Wiki](https://github.com/DC1024/RecipeInk/wiki) · [MIT 许可](https://github.com/DC1024/RecipeInk/blob/v2.1.1/LICENSE)
