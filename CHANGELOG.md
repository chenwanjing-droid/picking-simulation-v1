# 版本清单（CHANGELOG）

> 唯一事实来源：每个版本一行。新增版本请按时间倒序追加。

| 版本 | Tag | 日期 | 一句话说明 | 线上部署 | 源码位置 |
|------|-----|------|------------|---------|----------|
| **v1.0.0** | `v1.0.0` | 2026-08-06 | 首个存档版本：完整前后端交互 + 数字孪生视觉风格 | ✅ 已独立部署 | `/workspace/v1-app/` |

## 详情

### v1.0.0 — 2026-08-06
- **commit**：`1c0d46c101931430872c4d260aae26e615795045`
- **Tag 说明**：首个存档版本：完整前后端交互 + 数字孪生视觉风格
- **发布说明草稿**：[`releases/v1.0.0.md`](releases/v1.0.0.md)
- **线上部署（独立 URL，与版本2互不干扰）**：**https://a87760a04a0b51d98.sh7.agentos-app.net**
  - 源码还原自 GitHub `v1.0.0` 存档，置于 `/workspace/v1-app/`（Flask 后端 `app.py` + 前端 `static/index.html` + 算法模块）
  - 数据（已齐，开箱即用）：`detail.xlsx`（商品明细底数，59840 行，由你上传的 `测试路顺文件.xlsx` 接入）、`规划图.pdf`、`长春货位路顺.xlsx` 均在 `v1-app/data/`；坐标库与 4 套算法路顺数据已预生成
  - 算法结果：算法1 = 985 车次，算法2/3/4 各 = 1011 车次；合计覆盖 4878 单 100%、小框车 385 / 大框车 626、均区 ≈5.1～5.15
- **获取方式（GitHub 存档）**：
  - zip：`https://github.com/chenwanjing-droid/picking-simulation-v1/archive/refs/tags/v1.0.0.zip`
  - tar.gz：`https://github.com/chenwanjing-droid/picking-simulation-v1/archive/refs/tags/v1.0.0.tar.gz`
  - 克隆指定版本：`git clone --branch v1.0.0 https://github.com/chenwanjing-droid/picking-simulation-v1.git`

---
*格式约定：版本号 = Git Tag 名；Release 列✅表示已建正式 Release，⬜表示待建；本地归档列✅表示已下载到 `archives/<版本>/`。*
