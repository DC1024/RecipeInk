# GitHub Actions 与 GHCR

[工作流](../.github/workflows/ci.yml) · [运行记录](https://github.com/DC1024/RecipeInk/actions/workflows/ci.yml) · [容器包](https://github.com/users/DC1024/packages/container/package/recipeink) · [GHCR Compose](../compose.ghcr.yaml)

## 发布规则

| 事件 | 质量检查 | 交付 |
| --- | --- | --- |
| 向 main 提交合并请求 | 接口、单元和集成测试、浏览器流程、源码打包、镜像构建和隔离测试 | 仅生成 Actions 产物，没有 GHCR 写入权限 |
| 推送到 main，或手动运行 main | 同上 | 全部通过后发布 `latest` 和 `sha-完整提交哈希` |
| 推送版本标签，例如 `v2.1.1` | [发布工作流](../.github/workflows/release.yml) 核对接口版本、同一提交已通过的 main 流水线、双架构摘要与归档 | 复用已验证的构建发布 `2.1.1` 和 GitHub Release，不移动 latest |

Linux AMD64 和 ARM64 使用各自的原生运行器构建。每个架构执行镜像体积检查、隔离回归和限额测试。发布任务核对归档和镜像 ID，推送并按远端摘要拉回比对。两端都通过后才生成统一镜像索引。发布前再次核对主分支头，避免旧运行覆盖最新镜像。仓库不会连接个人服务器或执行线上升级。

运行页面中的 `recipeink-source` 包含源码 ZIP 和示例图。`recipeink-linux-amd64` 和 `recipeink-linux-arm64` 分别包含对应平台的压缩镜像、`SHA256SUMS` 与 [容量报告](m10.md)，保留 14 天。解压该产物后可用 `sha256sum -c SHA256SUMS` 验证，再用 `docker load -i RecipeInk-2.1.1-linux-amd64.tar.gz` 导入本地标签 `recipeink:2.1.1`。

## 使用容器包

在本地从仓库根目录运行，使用 [GHCR 配置](../compose.ghcr.yaml)。服务只监听本机 8100 端口。第一次启动使用空库，旧版升级请先备份，详见 [安装、升级与回退](install.md)。

```sh
docker compose -f compose.ghcr.yaml pull
docker compose -f compose.ghcr.yaml up -d --no-build
docker compose -f compose.ghcr.yaml exec recipeink cat /data/setup-token
```

需要复现特定版本时，请将 `RECIPEINK_IMAGE` 设为运行摘要所示的完整 `ghcr.io/dc1024/recipeink@sha256:…` 引用。切换镜像前核对数据卷和数据库兼容性。回退应用版本不自动撤销数据库写入。

## 维护说明

M12 的 PR 安装演练继续固定在历史基线 2.1.0，M13 取证流程也锁定历史构建。新发布从 `contracts/openapi.m13.json` 和 `app.__version__` 核对当前版本。发布后两个只读作业从 Release 重新下载对应平台的文件，按发布作业给出的清单摘要核验文件，再分别运行离线和在线安装、重启及隔离 HTTPS 测试。发布成功和安装复验结果独立记录。

版本发布须在同一提交的 main 推送流程通过后、产物过期前进行。发布人核对接口版本和版本说明后推送形如 `v2.1.1` 的标签。流水线检查来源、归档和两个原生镜像 ID，已有版本索引不一致时终止。Release 附件含源码和示例卡片 ZIP、两份 Docker 归档、两份容量报告及总校验表。

- CI 默认只有仓库读取权限。仅发布任务拥有 `packages: write`，标签工作流还需要 `actions: read` 下载构建产物和 `contents: write` 创建 Release。统一通过自动提供的 `GITHUB_TOKEN` 认证。无需在仓库中存放个人令牌、管理员口令、模型密钥或服务器信息。
- 首次发布后要核对容器包本身的可见性。若仍为私有，可由所有者在 Package settings 的 Danger Zone 里选择 Change visibility，确认改成 Public。公开操作不可逆。参见 [GitHub 容器包权限说明](https://docs.github.com/en/packages/learn-github-packages/configuring-a-packages-access-control-and-visibility)。
- 若测试失败，可在 Actions 页面查看相应任务。修复后推送新提交。工作流手动运行可用于重试。版本标签应对应已审查的提交，请勿重用历史版本号。
- 性能长测和旧版本回退需要隔离环境及旧镜像。日常 CI 执行快速容器检查和模拟读写，正式验收另见 [复测步骤](reproduce.md)。
