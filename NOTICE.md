# RecipeInk 2.1.1 分发清单

| 内容 | 来源和范围 | 随附文件 |
| --- | --- | --- |
| 项目程序、原创界面与自绘插画 | DC1024 和 RecipeInk 贡献者，项目 MIT 许可 | [LICENSE](LICENSE) |
| 制卡与阅读端的六款内置插画 | [项目矢量源](tools/ink/)，按[维护步骤](docs/illustrations.md)导出到 [PNG 目录](app/web/ink/) | 随源码提供 SVG，应用提供 PNG |
| 官网场景 | [桌面 SVG](website/assets/table.svg) 由项目代码绘制，叠加应用实际生成的[单色制作卡](docs/screens/ink-latte.png) | 网站及源码 |
| 应用字体 | Noto Sans CJK，按字体包所附许可分发 | [字体声明](app/resources/fonts/COPYRIGHT) |
| 网站字体 | Noto Serif CJK SC Bold 子集，SIL OFL 1.1 | [网站字体许可](website/assets/FONT-LICENSE.txt) |
| Python 运行依赖 | [锁定的 21 项依赖](requirements.txt)，各自的许可和声明 | [运行依赖许可](docs/runtime-licenses.txt) |

2.1.1 的冰拿铁图和官网桌面均用独立编写的矢量图形替代。旧版 `latte.webp` 和 `table.webp` 再分发权属未确认，项目的 MIT 声明不覆盖这两份旧素材。新版不含这两个文件，相关制作卡、编辑页、制作台和竖屏截图已用新版应用重新生成。旧版核验记录仅供追溯。

容器中项目许可、此清单与运行依赖许可位于 `/usr/share/doc/recipeink/`，应用字体声明位于 `/srv/recipeink/app/resources/fonts/COPYRIGHT`。基础镜像和系统组件保留各自的声明。网站素材与开发用 SVG 源文件不进入运行镜像。

用户上传、导入的配方与图片，以及外部检索服务提供的内容，按其各自授权处理。公开分享前请核对来源和使用权限。
