# RecipeInk 配方墨水 · 2.0.0-m5 发布候选版

一个可以在浏览器中使用的本地饮品配方库。一个 Python 进程，一份 SQLite 数据库。手填、历史和制作卡无需模型密钥、外部配方服务或墨水屏。首启配方库为空。

[使用手册](docs/guide.md) · [安装、升级与回退](docs/install.md) · [M5 验收记录](docs/m5.md) · [当前接口](contracts/openapi.m5.json) · [项目架构](docs/architecture.md) · [需求基线 v2.0](docs/baseline-v2.0.md)

在制作台加入第二款饮品，默认启用「多饮品同屏」。一页最多放四款，优先保留全部配方内容。只能显示一页的目标默认仅选总览。确认预览后点「保存展示」，按屏幕能力刷新或导入图片。

![金汤力、莫吉托和教父在 800×480 网页阅读页同屏显示](docs/screens/together-landscape.png)

[同屏制作台](docs/screens/together-workbench.png) · [竖屏效果](docs/screens/together-portrait.png) · [使用说明](docs/guide.md)

没有墨水屏也可以用浏览器模拟触摸、单键和无键取图。设备需要能运行兼容客户端，当前只完成协议模拟。

![三款饮品共四杯的触摸屏模拟，含五页制作卡](docs/screens/m4-touch.png)

[手机配置](docs/screens/m4-config.png) · [单键操作](docs/screens/m4-key-mobile.png) · [竖屏阅读](docs/screens/m4-portrait.png) · [恢复预览](docs/screens/m4-restore.png) · [检索与收录](docs/m3.md) · [制作与展示](docs/m2.md)

初次体验可选择导入 [教父](examples/01-godfather.json)、[金汤力](examples/02-gin-tonic.json)、[冰拿铁](examples/03-iced-latte.json) 和 [冰手冲](examples/04-iced-pour.json)。前三份按 2、1、1 杯组合即可试做四杯。每次通过「导入」选择一份 JSON。

## 通过 GitHub Container Registry 安装

[持续集成与镜像发布](docs/cicd.md) · [GitHub Actions](https://github.com/DC1024/RecipeInk/actions/workflows/ci.yml) · [GHCR 容器包](https://github.com/users/DC1024/packages/container/package/recipeink)

在 Linux AMD64 环境用 [compose.ghcr.yaml](compose.ghcr.yaml) 可直接拉取通过测试的镜像。已有数据时请先看 [安装与回退步骤](docs/install.md)。

```sh
docker compose -f compose.ghcr.yaml pull
docker compose -f compose.ghcr.yaml up -d --no-build
docker compose -f compose.ghcr.yaml exec recipeink cat /data/setup-token
```

首次访问 [本机配方库](http://127.0.0.1:8100)，输入初始化口令后设置管理员密码。使用此配置时请保留命令中的 `-f compose.ghcr.yaml`。

## 从离线镜像或源码启动

下面的命令用于全新本机安装。已有数据时请先看 [安装与回退步骤](docs/install.md)。在解压后的项目目录执行。Compose 默认只监听本机回环地址，具名卷保存正式数据。以下两种启动方法任选其一。

**已有离线镜像**　适用于 Linux AMD64 容器环境。假设压缩镜像位于项目目录上一级。

```sh
docker load -i ../RecipeInk-M5-linux-amd64.tar.gz
docker compose up -d --no-build --pull never
```

**从源码构建**　需要访问基础镜像和 Python 依赖。

```sh
docker compose up -d --build
```

首次打开 [本机配方库](http://127.0.0.1:8100) 时，按下面的命令在自己的终端查看一次性初始化口令。不要将它发给他人。填写口令并设置至少 8 位的管理员密码。成功后口令文件自动移除。也可以选择访客只读浏览。

```sh
docker compose exec recipeink cat /data/setup-token
```

可用 `docker compose stop` 停止，`docker compose start` 再开启。请保留两个卷。`recipeink-data` 挂载至 `/data`，保存配方、历史与私人记录。`recipeink-keys` 挂载至 `/keys`，保存解密模型凭证所需的保护文件。丢失保护文件后需要重新输入 API Key。请分开妥善保管两者，公开 JSON 仅用于分享配方。

## 用 Python 直接运行

推荐 Python 3.12，SQLite 需支持 STRICT 与 JSON 函数。以下为 Linux 和 macOS 示例。

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8100 --workers 1 --no-access-log --no-proxy-headers
```

首次启动在另一终端从项目目录运行 `cat data/setup-token`。访问地址同上。默认数据库文件是 `data/recipeink.db`。可通过 RECIPEINK_DATA 更改数据目录。首次保存密钥时会生成 `data/secrets/model.fernet`，可通过 `RECIPEINK_VAULT_DIR` 指定独立保护目录。Docker 和直接运行的默认数据位置相互独立。

本地试用默认只支持当前电脑访问。手机屏幕适配已通过浏览器模拟测试。没有开启局域网监听或公网访问。网络和部署改动另行决定。

## 从一份配方开始

1. 在「新建配方」只填名称即可保存。选择品类和标签后会推荐相关参数。原料可以只填名称。小数、范围和「适量」保留原文。
2. 选择「手冲」后，在步骤里填写起点、时长、分段量或累计量。数值冲突会提示核对，原始输入仍可保存。
3. 「个人记录」中的收藏、评分、私人笔记只对管理员可见。自定义参数与制作备注属于公开正文。请勿在公开字段放置私密信息。
4. 默认保留最近 3 版，含当前版。可在「设置」更改。清理只留最新与修改长期上限分开操作。遇到别处先保存的情况，可保留输入另存为独立配方。
5. 在详情页导出单份 JSON，再通过首页导入即可新建 V1。重名不会覆盖原配方。访客仅能导出当前公开版，管理员还可导出历史版。

## 通过检索收录配方

1. 在「联网检索」输入「教父」。识别为鸡尾酒并允许联网时会优先查 TheCocktailDB。未识别的饮品可手动指定品类。公开服务的使用范围见 [M3 说明](docs/m3.md)。
2. 可在「设置 → 检索模型」保存一套兼容端点。填写基础地址和必要的密钥，先保存即可获取模型列表，选定或手填模型名后再次保存，再点「测试连接」。模型的联网能力需要单独确认。
3. 取消「允许联网检索」会停用公开检索和模型浏览工具。已配置的远程模型仍可能收到本次输入。只想留在本机时，可使用手填或自行配置本地端点。
4. 最多比较三份候选。相关缺项在编辑区可补充，制作卡自动隐藏空项。收录后可以选择去制作。需要更新屏幕时，仍须保存展示并按目标方式刷新或重新导入。

## 生成制作卡

1. 从详情点「去制作」或进入「制作台」。添加饮品，设杯数、版本和主杯。若原方未写份数，先回编辑页确认产出，避免按错误倍数备料。
2. 选择每杯或合计。勾选总览、备料、详情并用箭头调整顺序。保存常用组合可复用选择，重新打开时跟随最新配方。
3. 点「添加目标」，选择网页阅读、图片导入或设备取图。按原生宽高与摆放方向生成预览。选择「方向测试卡」可以先检查设备图方向。
4. 逐页查看，必要时设首屏或只保留一页。点「保存展示」冻结当前内容。PNG 下载当前页，ZIP 下载全部页。导出草稿也不会改变阅读页。
5. 网页目标可以生成阅读二维码，持有链接的人能看到这个目标今后的更新。重新生成会撤销旧链接。默认回环地址仅供同一台电脑打开，跨设备扫码需要双方都能访问的地址。静态图请按设备说明导入。

## 体验设备取图

1. 在「制作台 → 添加目标」选择「设备取图」。先试 800×480、触摸，勾选支持整组校验、保存和切换，为样例的五页留足空间。仅支持短按或无按键时，请在手机上选好要显示的一页。
2. 预览并点「保存展示」。生成配对码，打开[本机模拟器](http://127.0.0.1:8100/simulator)，在五分钟内输入六位配对码。以后再保存展示时，在模拟器里点画面上的「刷新」或按对应按键。
3. 确认新图已出现后，已缓存整组的模拟器可以保持页面打开，断网试翻页。重新打开页面或取新图需要服务运行。浏览器需要支持 IndexedDB、Web Crypto，并通过本机回环地址或 HTTPS 访问。详见 [能力对照和取图协议](docs/m4.md)。

## 备份和升级

「设置 → 备份与恢复」可以下载完整 ZIP、预览替换范围和清理预览缓存。ZIP 包含私人笔记，请妥善保存，并另行备份密钥保护文件。恢复会保留本机管理员密码，结束所有会话，撤销原阅读链接和设备凭证。确认替换前请查看 [恢复与回退说明](docs/m4.md)。

M5 沿用 M4 数据库修订 5 和 68 项操作。M1～M3 的旧库会先在同目录生成迁移前副本，再升级到修订 5。升级时先停旧服务并备份，建议用独立的库和密钥目录副本验证。回退须使用旧程序和对应时点的库。

## 验证

```sh
python -m pip install -r requirements-dev.txt
python -m tools.export_contracts --check
python -m unittest discover -v
python -m tools.benchmark_m1
python -m tools.benchmark_m2
python -m tools.benchmark_m3
python -m tools.benchmark_m4
python -m tools.sample_cards recipeink-cards.zip
```

可选浏览器测试使用 Playwright 和本机 Chromium。若系统没有 Chromium，可在安装浏览器测试依赖后运行 `python -m playwright install chromium`。脚本只使用临时数据库与回环地址。

```sh
python -m pip install -r requirements-browser.txt
python -m tools.browser_test --captures dist/screens
python -m tools.browser_m2 --captures dist/screens
python -m tools.browser_m3 --captures dist/screens
python -m tools.browser_m4 --captures dist/screens
```

复核本次测量可执行以下命令。输出只从源码包中自带的原始记录重算。如何用本地隔离容器采集新一轮数据见 [复测说明](docs/reproduce.md)。

```sh
python -m tools.report_m5 docs/evidence/m5
```

[验收与限制](docs/m5.md) · [测量汇总](docs/benchmark-m5.json) · [运行依赖许可](docs/runtime-licenses.txt) · [字体许可](app/resources/fonts/COPYRIGHT)

M5 已完成本地功能回归、设备协议模拟和升级回退演练。当前测试环境未提供独立的 1 核、256 MiB 容器配额。目标机性能、实体墨水屏、厂商写入工具和真实检索服务均待验证。没有向用户服务器部署。
