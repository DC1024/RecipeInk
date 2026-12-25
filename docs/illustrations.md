# 饮品插画的保存与渲染

## 数据与兼容性

配方的 `illustration` 为可选字段。缺省或 `null` 按中英文名称、冰饮标签和类别自动选择，无匹配时留白。`none` 明确关闭。指定 `latte`、`coffee`、`tea`、`cocktail`、`tall` 或 `rocks` 可固定款式。内置款式只在配方中保存标识，匹配表在 `app/web/ink/catalog.json`。

自定义图片用 `{"gray4":"…"}` 表示。浏览器将图片按比例缩放并居中置于 256×256 白底，按行每个像素保存 4 位灰度，每字节高位在前。标准 Base64 之后长度固定为 43,692 个字符。原片、文件名、EXIF 和任意外部地址都不属于这个字段。服务端校验长度和编码，只对内置素材调用文件解码器。用户图片没有独立静态地址。

配方、历史版本、分享包、数据库备份和展示副本延用已有的存取路径，每个含自定义图的版本都占用一份缩略图空间。配图随公开配方一起可见。检索服务不会把模型返回的插画写进候选配方。展示设置 `show_illustrations` 默认为 `true`，可随常用组合保存。旧版文档无需改表，已发布的旧展示保留原内容。旧程序不能识别新增字段，回退前应备好升级前的数据副本。

## 渲染

[制作卡渲染器](../app/render/cards.py) 在文字排完后检查可用区域。横屏短配方在原料和用量之间加点线，竖屏将插画放在上方。多饮品总览在各自区域内单独判断，不为插画增加页数、降低字号或省略原料。备料、摘要和内容需要分页的单杯不配图。设备控制区、旋转和边距仍按目标设置计算。

[插画模块](../app/render/ink.py) 在目标尺寸执行 Floyd–Steinberg 抖动，写入一位黑白画布。网页阅读器只接收与已确认页面一致的黑白缩略图，按实际视口决定是否隐藏。主图和制作台示例来自 `examples/03-iced-latte.json`，使用 800×480、每杯、仅总览。

## 维护与验证

冰拿铁沿用官网插画。其余五款的矢量源文件在 `tools/ink/`。调整矢量源后，用 Inkscape 在开发环境重新生成 480×480 白底 PNG。应用容器无需安装 Inkscape。

```sh
for svg in tools/ink/*.svg; do
  inkscape "$svg" --export-background=white --export-background-opacity=1 \
    --export-filename="app/web/ink/$(basename "$svg" .svg).png"
done
python -m tools.export_contracts --check
python -m unittest tests.test_ink
python -m tools.browser_ink --captures dist/ink
```

浏览器回归测试使用临时数据库、独立阅读会话和本地 Chromium。截图输出到指定目录。部署官网时仅复制审核过的示例图，不连接配方服务。
