## RecipeInk 2.1.0

在手机上查找中文配方、换算用量、校对原料，再把几杯饮品一起放上墨水屏。已有配方不会在升级时自动改写。

- **中文与公制**　支持分数、常用原料名和可选的盎司换算标准。配方库每页可校对 12 份，逐项勾选后保存新版，遵守原有历史保留上限。
- **离线可用**　56 份内置配方，另附 3 个可选示例包共 12 份。支持自定义词典、配方包导入导出、别名和英文拼写容错。公开目录与模型可按需使用。
- **设备与性能**　Linux AMD64 和 ARM64 共享一个镜像标签。可在附件中分别查看两种架构在 1 核、256 MiB 限额下的容量短测。设备协议按 48 种组合自动验证，具体面板仍需真机测试。

## 安装与升级

```sh
docker pull ghcr.io/dc1024/recipeink:2.1.0
```

使用 Compose 可将 `RECIPEINK_IMAGE` 固定为上面的完整镜像名。离线部署请用 `RecipeInk-2.1.0.zip`、匹配架构的 `.tar.gz` 和 `SHA256SUMS`。`-cards.zip` 只含示例卡片。

升级前保存完整备份、旧镜像摘要与独立密钥卷。数据库修订为 6，低版本首次启动将迁移。降级时恢复与旧程序匹配的备份。TheCocktailDB 改为可选，需要自行提供有效密钥，缺少密钥时会跳过该来源。内置、离线包与其他社区目录不依赖此密钥。

[中文 Wiki](https://github.com/DC1024/RecipeInk/wiki) · [升级与回退](https://github.com/DC1024/RecipeInk/wiki/更新与回退) · [离线安装](https://github.com/DC1024/RecipeInk/blob/v2.1.0/docs/install.md) · [搜索源配置](https://github.com/DC1024/RecipeInk/wiki/搜索与收录) · [MIT 许可](https://github.com/DC1024/RecipeInk/blob/v2.1.0/LICENSE)
