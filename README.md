# RecipeInk · 配方墨水

**[📖 中文 Wiki · 完整使用手册](https://github.com/DC1024/RecipeInk/wiki)**　｜　[产品网站](https://dc1024.github.io/RecipeInk/)　｜　[快速开始](https://github.com/DC1024/RecipeInk/wiki/快速开始)　｜　[GHCR 镜像](https://github.com/DC1024/RecipeInk/pkgs/container/recipeink)

[v2.1.1 发布与离线下载](https://github.com/DC1024/RecipeInk/releases/tag/v2.1.1)　｜　[升级与回退](https://github.com/DC1024/RecipeInk/wiki/更新与回退)　｜　[变更记录](CHANGELOG.md)　｜　[MIT 许可](LICENSE) · [素材与依赖声明](NOTICE.md)

RecipeInk 是一款轻量、自托管的饮品配方库。在手机或电脑上记录咖啡、茶饮和鸡尾酒的做法，选好杯数后，把原料、用量和步骤放到同一张制作卡上。

- **2.1.1 稳定性更新**　优化容器内存占用。管理员可预览并清理过期恢复暂存，所有安全备份都会保留。详见[复测报告](docs/m13-fixes.md)。
- **配方留在本地**　SQLite 保存配方、历史版本和私人记录。手动录入、本地搜索和制卡都无需模型密钥。
- **[多源检索](https://github.com/DC1024/RecipeInk/wiki/搜索与收录)**　自动优先匹配中文公制配方，可按来源比较鸡尾酒、咖啡和茶饮。56 份内置配方无需联网或模型密钥。
- **[配方本地化](https://github.com/DC1024/RecipeInk/wiki/配方本地化)**　检索时将常见原料译成中文，识别分数并换算公制。旧配方可按页预览、逐项勾选后保存新版。
- **[自定义词典与离线包](https://github.com/DC1024/RecipeInk/wiki/词典与离线配方包)**　按自己的习惯翻译原料，安装或制作可分享的配方包。随附咖啡、茶饮和鸡尾酒示例共 12 份。
- **多饮品同屏**　添加第二款饮品后默认同屏，每页最多四款。可按杯数汇总备料，未填的参数自动隐藏。
- **饮品插画**　按名称或类别匹配六款内置插画，也可以上传照片。文字优先，放不下时自动隐藏。
- **多种屏幕**　支持横竖屏网页阅读、黑白 PNG 导出和兼容客户端取图。实体墨水屏需按型号验证，可先用浏览器模拟。

## 功能截图

| 三款饮品同屏 · 800×480 | 冰拿铁插画 · 800×480 |
| --- | --- |
| [![金汤力、莫吉托和教父的单页总览](docs/screens/ink-together.png)](docs/screens/ink-together.png) | [![示例冰拿铁的黑白制作卡](docs/screens/ink-latte.png)](docs/screens/ink-latte.png) |

[配方库](docs/screens/library.png) · [多源检索](docs/screens/m7-search.png) · [本地化预览](docs/screens/m6-localize.png) · [词典与离线包](docs/screens/m8-settings.png) · [批量校对](docs/screens/m9-review.png) · [制作台](docs/screens/together-workbench.png) · [竖屏效果](docs/screens/together-portrait.png) · [竖屏插画](docs/screens/ink-portrait.png) · [触摸屏模拟](docs/screens/m4-touch.png) · [单键操作](docs/screens/m4-key-mobile.png)

## Docker 快速部署

适用于已安装 Git、Docker 和 Compose 的 Linux AMD64 或 ARM64 环境。首次安装可直接使用公开镜像。旧版升级前请先[备份并核对回退方式](https://github.com/DC1024/RecipeInk/wiki/更新与回退)。2.1.1 沿用 2.1.0 的数据库结构。更早版本请先阅读[升级说明](docs/install.md)。

```sh
git clone https://github.com/DC1024/RecipeInk.git
cd RecipeInk
docker compose -f compose.ghcr.yaml pull
docker compose -f compose.ghcr.yaml up -d --no-build --wait
docker compose -f compose.ghcr.yaml exec recipeink cat /data/setup-token
```

在运行 Docker 的电脑上打开 [http://127.0.0.1:8100](http://127.0.0.1:8100)，输入最后一条命令显示的一次性口令，设置管理员密码。初始配方库为空，可以导入 [示例配方](examples/)。

**[进入 Wiki](https://github.com/DC1024/RecipeInk/wiki)**　·　[多饮品同屏](https://github.com/DC1024/RecipeInk/wiki/多饮品同屏)　·　[屏幕与方向](https://github.com/DC1024/RecipeInk/wiki/屏幕与方向)　·　[备份与恢复](https://github.com/DC1024/RecipeInk/wiki/备份与恢复)　·　[更新与回退](https://github.com/DC1024/RecipeInk/wiki/更新与回退)　·　[开发指南](https://github.com/DC1024/RecipeInk/wiki/开发指南)
