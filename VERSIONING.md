# 多版本存档规范（picking-simulation）

本仓库用于 **picking-simulation** 项目的多版本管理与存档。目标是：每发布一个里程碑版本，都能在 GitHub 上留下可追溯的 Release，并在本地保留一份离线源码归档，实现**多版本并存、互不覆盖**。

> 仓库当前地址：`https://github.com/chenwanjing-droid/picking-simulation-v1`
> 当前状态（2026-08-07 核实）：已有 **3 个 Tag（`v1.0.0`、`v2.0.0`、`v3.0.0`）**，均已建立正式 Release，多版本并存、互不覆盖。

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

## 6. 本沙箱环境注意事项（重要）

本执行环境对 GitHub 的访问有特殊性，实测结论如下：

- **`github.com` 的 git 写入（push）被沙箱透明代理在 write 方向间歇性丢弃**（只读/克隆有时可通、有时被掐），因此 `git push` / `iterate_repo.sh` 在本沙箱不稳定。
- **`api.github.com`（Contents API / Releases API）为直连、可读写**，是稳定的写通道。
- 解决方法：文件提交与建 Release 走 **`scripts/push_via_api.py`**（基于 GitHub Contents/Releases API，已验证可用）；仅做"建 Release / 拉取归档"可用 **`scripts/archive_version.sh`**（Release 部分走 api.github.com，正常）。
- 在**本机 / CI / 已授权 GitHub 连接器的普通 CodeBuddy 会话**中，`iterate_repo.sh` 与 `git push` 才能稳定工作。

> 一句话：本沙箱里"改文件 + 建版本"用 `push_via_api.py`；普通环境用 `iterate_repo.sh` + `git push`。两者目标一致，按所处环境二选一。
