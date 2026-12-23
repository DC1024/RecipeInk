# M5 验收复测方法

[项目入口](../README.md) · [本次结果](m5.md) · [需求基线](baseline-v2.0.md) · [复测脚本](../tools/acceptance_m5.py) · [容器内负载](../tools/m5_probe.py) · [汇总脚本](../tools/report_m5.py)

## 直接复核随包数据

在源码目录用 Python 3.12 运行以下命令，只需标准库。第一步对每轮记录独立统计，第二步核对报告内容。

```sh
python -m tools.report_m5 docs/evidence/m5 > report-local.json
python -c "import json; assert json.load(open('report-local.json')) == json.load(open('docs/benchmark-m5.json'))"
```

本次证据包括三次独立启动、30 分钟连续使用、单独的备份压力测试和两条回退路径。JSONL 按事件保存时间戳、每秒采样、逐次耗时和字节数。`t` 为单调时钟秒数，不能换算为用户所在时区。日志不记录会话、密码、阅读地址或设备令牌。

汇总脚本检查镜像、测量代码、固定数据摘要是否一致，校验采样时长、次数、进程标识、重启、退出和回退结果。发生未预期状态时，负载脚本会直接失败，缺少完成记录的日志无法作为成功轮次汇总。原始记录必须与同一版脚本一起保留。

## 另做一次本机隔离测试

需要 Linux Docker、Python 3.12、可访问的本机 Unix 套接字和已载入的 `recipeink:m5`。升级演练还需要本机已有的 `recipeink:m3` 和 `recipeink:m4`。脚本不会连接远程 Docker 上下文。若使用本机其他套接字，可设置 `RI_DOCKER_SOCKET` 为其绝对路径。

1. 先核查 `docker info` 的 cgroup 驱动和实际测量环境。使用支持容器独立计量的 cgroup v2。在实验容器内检查 `cpu.max` 的配额与周期之比是否为 1，`memory.max` 是否为 268435456 字节。实际配额不生效时，保留测量结果并标记待复测。
2. 运行下面的命令。每条命令均创建独立的临时容器，使用只读根文件系统、临时数据卷和临时密钥卷，关闭容器外部网络，不发布端口。用户工作库不会参与。结果文件以独占方式创建，重复测试请换新目录。不要以 Python 优化模式运行，测试用断言会被移除。
3. 无需开启配置服务，也无需真实模型密钥。`quick` 模式只用于校验流程，不能代替 `round`。需要较长时间时可按下列顺序串行运行，确保各轮负载不互相影响。

```sh
mkdir -p dist/m5
python -m tools.acceptance_m5 quick dist/m5/quick.jsonl
python -m tools.acceptance_m5 round dist/m5/round1.jsonl
python -m tools.acceptance_m5 round dist/m5/round2.jsonl
python -m tools.acceptance_m5 round dist/m5/round3.jsonl
python -m tools.acceptance_m5 soak dist/m5/soak.jsonl
python -m tools.acceptance_m5 stress dist/m5/stress.jsonl
python -m tools.upgrade_m5 m3 dist/m5/upgrade-m3.json
python -m tools.upgrade_m5 m4 dist/m5/upgrade-m4.json
python -m tools.report_m5 dist/m5 > dist/m5/report.json
```

[升级演练](../tools/upgrade_m5.py) 从旧镜像启动一个空库，写入两个配方版本、一份私人记录、随机生成的测试模型密钥和一份指向旧版第二页的保存展示。停服后分别复制原库与保护文件。在第一份副本升级到 M5，检查原展示首屏与 PNG，新增一条记录，重启后核对新数据。在第二份副本用旧镜像重新读取，确认回退完整且无新版写入。还会测试 M4 的 ZIP 在 M5 中能否通过恢复预览。运行该脚本不会操作已有容器或卷。

可选的 [Compose 资源限制示例](../compose.limits.yaml) 便于以后在支持独立配额的本机预检配置。默认 [Compose 文件](../compose.yaml) 保留原有行为。检查配置不会启动服务，配置可解析也不能证明实际限额生效。

```sh
docker compose -f compose.yaml -f compose.limits.yaml config --quiet
```

## 采样口径

- **样本**　以复杂茶饮为基础生成 1,000 份，每份保留 3 个版本。另有三种饮品共四杯。冷热查询都使用实际 HTTP 接口。六种方向分别绘制，完整交互后再验证冰手冲、缺项、长中英文名称、超出分页上限。
- **冷启动**　镜像和新容器创建完毕后，从执行容器启动到第一次健康检查成功计时。包括空库初始化、启动检查进程和容器内回环请求，镜像下载、构建和迁移另计。进程启动时间单列。首次绘图和首次关键词查询分开记录。
- **空闲与阅读连接**　查询及六尺寸绘图预热后等待 60 秒，再采样 300 秒。另建立一个网页阅读端 SSE 连接，等待 60 秒再采样 300 秒，结束后发布一次变更，核实能收到更新。为避免人为请求干扰，三轮空闲测量关闭 Docker 定期健康检查。连续使用测试仍保留默认健康检查。
- **资源**　应用进程从 `/proc/1/status` 读取 VmRSS、VmHWM。CPU 为 `/proc/1/stat` 中用户态和内核态时钟增量除以每秒时钟数及实际窗口秒数，按单逻辑核心换算。独立容器计量有效时显示采样窗口内的 cgroup 内存最大值，包含容器内测试客户端。共享 cgroup 时该字段记为 null，公开样本移除了共享主机内存、进程数和宿主标识。
- **交互**　列表、原料关键词「牛奶」、详情各请求 200 次。每组分辨率独立生成 100 张黑白图片，包含数据库读取、布局、编码及回读取图两次本地请求。每次使用新的预览编号，未复用已完成的 PNG。相同预览页读取 200 次。三种饮品的五页组图串行生成 20 次，单独记录生成、导出请求到 ZIP 响应头、接收响应体的时间。ZIP 组装时间包含应用校验和回环 HTTP 开销，未隔离纯压缩时间。实际跨设备传输和物理屏幕刷新未计入。
- **统计**　中位数按样本中位数计算，P95 取第 `ceil(0.95 × n)` 个有序样本。预算按各轮最差值判断，不将三轮合并稀释。首次关键词读取包含冷缓存成本，单独披露。
- **连续使用**　一个管理员和一个阅读端每 15 秒执行一轮，持续 1,800 秒。编辑、检索、预览、页序变化、ZIP 导出、发布、读取更新和清缓存都走实际接口。模型为容器内回环模拟端点。每四轮断开网页事件流并在保存后重连，每五轮有意让预览过期，确认收到 409，旧展示仍可读取，重新预览后保存。结束时检查新版本、剩余历史、总数、完整性和外键。
- **压力**　另加 32 份长配方，反复执行完整备份、损坏包拒绝、恢复预览和正式替换。核对回退副本、当前展示、最后一条长正文。验证超长 JSON、声明超限的 ZIP 和无效步骤序号拒绝。ZIP 的超限测试只发送超限长度声明，未分配 256 MiB 请求体。

## 功能回归和手册

功能测试命令见 [README](../README.md)。依赖按运行、开发和浏览器三组列出。`python -m tools.export_contracts --check` 只校验，不重写契约。浏览器脚本使用本机 Chromium 并启动临时回环服务，旧表单冲突测试会按预期产生 409。

如需从 Markdown 重新生成独立的离线手册，在安装 Pandoc 3 的本机运行 `python -m tools.manual_m5 dist/RecipeInk-M5-guide.html`。手册内嵌八张截图及四份可导入的样例，打开手册无需 Pandoc。应用运行镜像不含浏览器、测试数据、测试脚本或手册生成器。
