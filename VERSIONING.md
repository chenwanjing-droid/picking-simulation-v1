# 多版本存档规范（picking-simulation）

本仓库用于 **picking-simulation** 项目的多版本管理与存档。目标是：每发布一个里程碑版本，都能在 GitHub 上留下可追溯的 Release，并在本地保留一份离线源码归档，实现**多版本并存、互不覆盖**。

> 仓库当前地址：`https://github.com/chenwanjing-droid/picking-simulation-v1`
> 当前状态（2026-08-06 核实）：已有 **1 个 Tag（`v1.0.0`）**，但**尚未建立正式 Release**。

---

## 1. 版本号规则

采用 [语义化版本](https://semver.org/lang/zh-CN/) `vMAJOR.MINOR.PATCH`：

| 位 | 含义 | 示例触发 |
|----|------|----------|
| MAJOR | 不兼容的重大重构 / 架构升级 | v1 → v2（对应仓库名里的 -v2） |
| MINOR | 向后兼容的新功能 | v1.0 → v1.1 |
| PATCH | 向后兼容的缺陷修复 | v1.0.0 → v1.0.1 |

约定：每个正式版本都必须有对应的 **Git Tag**（如 `v1.0.0`），Tag 名称即版本号。

## 2. 发布流程（每个新版本）

1. **封版**：在 `main` 上完成功能，确保可运行。
2. **打 Tag**：`git tag -a vX.Y.Z -m "一句话说明"` 并 `git push origin vX.Y.Z`。
3. **写发布说明**：在 `releases/vX.Y.Z.md` 起草说明（功能、技术栈、获取方式、已知范围）。
4. **建 Release + 归档**：运行 `scripts/archive_version.sh release vX.Y.Z` 自动创建 GitHub Release；运行 `archive vX.Y.Z` 把源码下载到 `archives/vX.Y.Z/`。
5. **登记**：在 `CHANGELOG.md` 表格中追加一行。

## 3. 目录约定

```
.
├── VERSIONING.md        # 本规范
├── CHANGELOG.md         # 版本清单（唯一事实来源）
├── releases/            # 各版本发布说明草稿（v1.0.0.md ...）
├── scripts/
│   └── archive_version.sh  # 一键建 Release / 下载归档
└── archives/            # 本地离线源码归档（按版本分目录）
    └── v1.0.0/
        ├── v1.0.0.zip
        └── v1.0.0.tar.gz
```

## 4. 两种存档通道（互为备份）

| 通道 | 作用 | 优点 | 说明 |
|------|------|------|------|
| **GitHub Release** | 线上发布，自动生成 zip/tar.gz 归档 | 可检索、可下载、带说明 | 首选，需 GitHub 写权限 |
| **本地 `archives/`** | 离线快照每个版本源码 | 不依赖网络、长期可查 | 用脚本 `archive` 子命令拉取 |

> 建议两者都做：线上 Release 便于协作分发，本地 `archives/` 防止仓库变动或网络不可达时丢失历史版本。

## 5. 首次初始化仓库框架（本地迭代文件）

仓库首个版本 `v1.0.0` 已存在 Tag，但其 README 误指向版本2部署地址、且尚未建正式 Release。一键补齐：

```bash
export GITHUB_TOKEN=ghu_xxx        # source <github-connector>/scripts/get_token.sh github
./scripts/iterate_repo.sh          # 克隆→拷框架→修 README 地址→提交推送→建 v1.0.0 Release
```

脚本会：拷贝本规范与 `CHANGELOG.md` / `releases/` / `scripts/`，将 README 中
`ab7f…gz3`（版本2）地址修正为 `a877…sh7`（版本1独立地址），追加多版本存档说明段，
推送 `main`，并为 `v1.0.0` 创建 Release（GitHub 自动生成独立源码快照 zip/tar.gz）。

## 6. 关于沙箱限制（重要）

当前执行环境**无法直连 GitHub API / git 推送**（网络被沙箱网关阻断，仅 WebFetch 可读）。
因此写操作脚本需在 **GitHub 连接器已授权** 的 CodeBuddy 会话中运行，或在本机 / CI 等
可直连 GitHub 的环境运行。脚本已做到"准备好即跑"，无需额外改动。
