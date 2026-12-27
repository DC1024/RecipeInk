# RecipeInk 2.1.1 · 本机安装、升级和回退

[项目说明](../README.md) · [使用手册](guide.md) · [M10 多架构与性能](m10.md) · [M9 批量本地化](m9.md) · [M8 词典与离线包](m8.md) · [M7 多源检索](m7.md) · [M6 本地化](m6.md) · [M5 性能基线](m5.md) · [备份格式和恢复细节](m4.md)

本文用于本机试用或在副本上演练。默认只监听 `127.0.0.1:8100`。外网访问、局域网共享、域名和证书均未配置。本阶段没有在个人服务器启动服务。

## 1. 选择安装方式

| 已有条件 | 推荐方式 | 本地需要保留的内容 |
| --- | --- | --- |
| Linux AMD64 或 ARM64 Docker 环境，离线使用 | 解压源码并载入随附的镜像 | Compose 项目名称、数据卷和密钥卷 |
| 支持目标架构的 Docker 且可以下载基础镜像和依赖 | 从源码构建 | 同上。其他架构尚待验证 |
| 本地开发环境 | Python 3.12 虚拟环境，单个工作进程 | 数据目录和独立的密钥保护目录 |

应用建议预留 1 核共享 CPU、256 MiB 可用内存和 500 MB～1 GB 起始磁盘空间。额外留出备份、镜像切换与恢复临时文件的空间。两种架构在 1 核和 256 MiB 限额下的短测结果见[版本附件](https://github.com/DC1024/RecipeInk/releases/tag/v2.1.1)。不要用空闲内存测量结果作为硬限制。

### 固定公开镜像版本

全新安装可在解压后的项目目录执行以下命令。已有安装请先阅读第 4 节，保留旧镜像摘要与停服副本。需要长期锁定版本时在该项目的本地 `.env` 中保留同一 `RECIPEINK_IMAGE` 值。

```sh
export RECIPEINK_IMAGE=ghcr.io/dc1024/recipeink:2.1.1
docker compose -f compose.ghcr.yaml pull
docker compose -f compose.ghcr.yaml up -d --no-build --wait
docker compose -f compose.ghcr.yaml exec recipeink cat /data/setup-token
```

容器默认 `MALLOC_ARENA_MAX=2`。如需对照，可通过 Compose 覆盖文件为 `recipeink` 服务添加环境变量 `MALLOC_ARENA_MAX: "0"` 并重新创建容器。不同机器时延可能变化，详见[候选内存与时延复测](m13-fixes.md)。

### 1.1 离线 Docker 镜像

从 [v2.1.1 发布页](https://github.com/DC1024/RecipeInk/releases/tag/v2.1.1) 下载 `RecipeInk-2.1.1.zip`、对应处理器架构的镜像包和 `SHA256SUMS` 并放到同一目录。请选择项目打包的 ZIP，目录名为 `recipeink`。在 Linux 上可使用以下命令。已有项目请先阅读第 4 节，解压到新位置，避免覆盖现有目录。

```sh
grep -E '  RecipeInk-2\.1\.1(\.zip|-linux-amd64\.tar\.gz)$' SHA256SUMS > selected.sha256
test "$(wc -l < selected.sha256)" -eq 2 && sha256sum --check selected.sha256 || exit 1
unzip RecipeInk-2.1.1.zip
cd recipeink
docker load -i ../RecipeInk-2.1.1-linux-amd64.tar.gz
docker image inspect recipeink:2.1.1 --format '{{.Id}} {{.Os}}/{{.Architecture}} {{.Size}}'
docker compose config --quiet
docker compose up -d --no-build --pull never
```

上例用于 AMD64。ARM64 设备请将筛选命令和文件名中的 `amd64` 都改为 `arm64`。若校验失败，请核对文件是否完整且属于同一批次。镜像包含 Python、前端、字体和依赖。加载后无需下载依赖即可试用本地流程。

### 1.2 从源码构建

在解压后的 `recipeink` 目录中使用支持 BuildKit 的 Docker 与 Compose。基础镜像按摘要固定，Python 运行依赖按版本固定。首次构建需要网络。

```sh
docker compose config --quiet
docker compose up -d --build
```

### 1.3 从 Python 运行

以下为 Linux 或 macOS 示例。SQLite 需支持 STRICT 表、JSON 函数与外键。请在同一个项目目录启动，以复用默认数据路径。

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -m pip check
python -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8100 --workers 1 --no-access-log --no-proxy-headers
```

默认数据库是 `data/recipeink.db`。环境变量 `RECIPEINK_DATA` 可以指定其他目录。模型密钥保护文件默认是 `data/secrets/model.fernet`，也可以在首次配置模型前用 `RECIPEINK_VAULT_DIR` 指定独立路径。直接运行与 Docker 是两套独立的存储位置。请使用一个工作进程，配对码、预览、恢复确认和阅读事件都在单个进程内管理。

## 2. 初始化和自检

先确认健康检查。Docker 版在项目目录执行以下命令。

```sh
docker compose ps
curl --fail http://127.0.0.1:8100/healthz
docker compose exec recipeink cat /data/setup-token
```

Python 版在另一个终端执行 `cat data/setup-token`。访问 [本机配方库](http://127.0.0.1:8100)，在自己的设备上输入一次性口令并设置 8～256 位管理员密码。请勿将口令、密码、私钥或带凭证的阅读链接发给他人。初始化成功后口令文件会被移除。首次安装默认配方数为零。

1. 在配方库新建一份测试配方，写入名称、原方份数和原料，保存后试一次本地搜索。
2. 进入制作台，添加图片导入目标并生成预览，下载一张 PNG。再选网页阅读目标验证保存和阅读。
3. 在设置里下载完整备份。用「从备份恢复」核对范围，然后取消。只做验证时不勾选替换。
4. Docker 版运行 `docker compose restart` 后检查配方和保存展示仍在。启动失败时先核实端口、项目名、数据路径、卷权限和剩余空间。容器日志可通过 `docker compose logs --tail 80 recipeink` 在本机查看。

## 3. 数据、停服与日常备份

| 位置 | 用途 |
| --- | --- |
| Docker 的 `/data` | 挂载 `recipeink-data` 卷，保存数据库、历史、私人笔记、设备配置、展示和恢复回退包 |
| Docker 的 `/keys` | 挂载 `recipeink-keys` 卷。首次保存模型密钥后生成 `model.fernet` |
| 本机下载目录 | 包含公开 JSON、制作卡 PNG 或 ZIP、管理员完整备份，按敏感程度分开保管 |
| 终端本地存储 | 设备配对和已经取到的图片。服务端无法清除终端副本 |

临时停服用 `docker compose stop`，重新开启用 `docker compose start`。可独立保图的屏幕请先确认已刷新。网页阅读、重新取图和管理界面需要配置服务。避免删除卷，清理预览缓存请使用设置页。

管理员完整 ZIP 含私人记录，文件本身未加密。请将其放在受保护的独立存储位置，密钥保护文件另存。备份只保留现有历史和当时的展示。恢复时用接收端原密码登录。阅读链接和已配对设备需要重新授权。若密钥文件不匹配，模型设置会提示重新输入密钥。

## 4. 升级前先在副本演练

2.1.1 沿用 2.1.0 的 SQLite 修订 6，增加两个管理员暂存清理接口，共 83 项接口。从 2.1.0 升级无需改表。首次打开修订 1 至 5 的库时，会在同目录生成 `recipeink.v原修订号-随机编号.db` 副本，再迁移到修订 6。从修订 5 升级保留已有配方，新表初始为空。已用 M8 的实例保留原有词典和包。M9 生成的原文对照可包含原料名称字段，旧程序回退请恢复匹配备份。请预留足够空间并另行保存升级前的完整备份和密钥保护文件。

**恢复暂存**　备份与恢复页面可检查暂存文件。请先确认仍有原始 ZIP，再勾选并确认清理。仅处理新版生成、已过 10 分钟预览期、无活动锁且归属与内容核验通过的暂存。清理确认在本次会话中 5 分钟有效。旧版目录、链接、未知文件、缺少密钥或无法安全加锁的任务都会跳过。保留 `/keys/restore-ownership.key`，该文件不随备份 ZIP 导出。清理不删除 `before-restore-*.zip`，请另行规划备份空间。

2.1.1 接受格式 1、修订 5 或 6 的完整 ZIP。恢复修订 5 会将词典和离线配方包清空。确认前请核对恢复预览中的数量。回退时使用旧镜像和升级前的数据库、密钥副本，M7 及更早版本无法读取修订 6。

**建议原样保留旧项目与原卷，先用独立副本启动 2.1.1。** 下面的例子适用于旧版 Compose 使用默认的 `recipeink` 服务及 `/data`、`/keys` 挂载点。命令仅供获准操作时使用。先在旧项目核对端口与挂载，确保新版离线镜像已载入。本节所有文件复制均在停服后进行。

1. 记录原项目名称、旧镜像标识、配方数、历史版本数、展示目标和首屏。M4 可先从设置下载并验证完整 ZIP。将原有数据和密钥卷分别备份到独立位置。旧版无完整 ZIP 功能时，需保留整份停服数据和匹配的密钥目录。
2. 在旧项目目录获取容器标识，停服后再复制。原容器应继续存在。先确认输出只有当前目标容器。

```sh
old_id=$(docker compose ps -q recipeink)
docker inspect "$old_id" --format '{{.Image}} {{range .Mounts}}{{.Name}} {{.Destination}} {{end}}'
docker compose stop recipeink
```

3. 在**同一终端**进入另行解压的 2.1.1 项目。为此副本选一个从未使用过的项目名，例子采用 `recipeink-211-trial`。创建容器但先不启动。下面的临时复制进程只读挂载旧卷，目标卷必须为空。若旧安装使用其他路径或绑定挂载，请根据实际挂载调整。

```sh
trial=recipeink-211-trial
docker compose -p "$trial" create --no-build --pull never recipeink
new_id=$(docker compose -p "$trial" ps -a -q recipeink)
docker inspect "$new_id" --format '{{range .Mounts}}{{.Name}} {{.Destination}} {{end}}'
```

核对新旧数据卷名称不同。下面的复制命令适用于旧版与新版均使用同名挂载点的具名卷。新卷通过 Docker 检查结果取名，复制过程不发布端口。

```sh
data_vol=$(docker inspect "$new_id" --format '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Name}}{{end}}{{end}}')
keys_vol=$(docker inspect "$new_id" --format '{{range .Mounts}}{{if eq .Destination "/keys"}}{{.Name}}{{end}}{{end}}')
docker run --rm -i --network none --read-only --cap-drop ALL \
  --security-opt no-new-privileges --volumes-from "$old_id":ro \
  --mount "type=volume,src=$data_vol,dst=/copy-data" \
  --mount "type=volume,src=$keys_vol,dst=/copy-keys" recipeink:2.1.1 python - <<'PY'
from pathlib import Path
from shutil import copytree
pairs = [(Path('/data'), Path('/copy-data')), (Path('/keys'), Path('/copy-keys'))]
if not (pairs[0][0] / 'recipeink.db').is_file() or any(any(dst.iterdir()) for _, dst in pairs):
    raise SystemExit('Check the original database and use empty destination volumes.')
for src, dst in pairs:
    copytree(src, dst, dirs_exist_ok=True, symlinks=True)
PY
```

4. 复制完成后再启动副本。读取健康状态，登录后核对配方数量、历史上限、私人记录、旧版展示首屏、PNG 导出、模型密钥状态和备份预览。重启一次并重复核对。保留项目名和两份持久化卷的对应关系。

```sh
docker compose -p "$trial" start recipeink
docker compose -p "$trial" ps
curl --fail http://127.0.0.1:8100/healthz
```

5. 若需退回，先在新版项目执行 `docker compose -p "$trial" stop recipeink`。回到旧项目目录执行 `docker compose start recipeink`，核对旧版健康状态和原有内容。旧库只包含复制前的数据，新版新增内容仍保留在副本。回退前可另存新增的公开配方并下载完整备份。切勿把两个不同时间点的数据库、WAL 或 SHM 文件混用。

如果已经在旧卷上完成迁移，需要先停服并保全当前目录。将匹配旧版本的迁移前数据库副本另存到空目录，命名为 `recipeink.db`，匹配原版镜像和原密钥保护文件后再启动。详见 [M4 回退说明](m4.md)。

## 5. 常见问题

- **重新启动后出现空库**　先核对项目名称和卷。新项目名通常会创建新卷。找到旧卷前请避免在空库做恢复或清理。
- **手机无法访问电脑上的地址**　回环地址只指向当前设备。默认安装供本机试用。若需跨设备使用，另行规划受控网络访问与 HTTPS。
- **没有初始化口令**　已初始化过的库应使用原管理员密码。显式提供了 `RECIPEINK_SETUP_TOKEN` 的实例应使用预先设置的值。
- **无法恢复 ZIP**　先确认选中的是完整备份。核对格式与大小、存储空间及数据卷写权限。在其他页面写入后需要重新上传确认。容器根文件系统可保持只读，`/data` 必须允许应用用户 10001 写入。
- **找不到密钥**　检查密钥卷和实际保护文件。不要将 API Key 拼入连接地址，不要为排查而公开配置或数据库。
