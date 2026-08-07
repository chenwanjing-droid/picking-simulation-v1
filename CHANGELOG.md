# 版本清单（CHANGELOG）

> 唯一事实来源：每个版本一行。新增版本请按时间倒序追加。

| 版本 | Tag | 日期 | 一句话说明 | 线上部署 | 源码位置 |
|------|-----|------|------------|---------|----------|
| **v3.0.0** | `v3.0.0` | 2026-08-07 | 导入接口放宽（路顺/底数可选、复用已有）+ 进度遮罩 + 修正长春1507数据集（匹配率95%） | ✅ 已独立部署 | `/workspace/app/` |
| **v2.0.0** | `v2.0.0` | 2026-08-07 | 坐标偏移修正+通道自动提取+编码归一化+匹配率预警；长春全量数据 | ✅ 已独立部署 | `/workspace/app/` |
| **v1.0.0** | `v1.0.0` | 2026-08-06 | 首个存档版本：完整前后端交互 + 数字孪生视觉风格 | ✅ 已独立部署 | `/workspace/v1-app/` |

## 详情

### v3.0.0 — 2026-08-07
- **Tag 说明**：导入接口放宽（路顺/底数可选、复用已有）+ 算法计算中进度遮罩 + 修正长春1507数据集（匹配率95%）
- **发布说明草稿**：[`releases/v3.0.0.md`](releases/v3.0.0.md)
- **线上部署（独立 URL）**：**https://ab7f25401f28489c6.gz3.agentos-app.net**
  - 源码还原自 GitHub `v3.0.0` 存档，置于 `/workspace/app/`
  - 数据：长春全量、已对齐（coords.json 1507 货位/网格编码；detail.xlsx 8,451 行 / 18 列；route_order.xlsx 长春货位路顺 21,978 行；与底图匹配率 95%）。坐标库与 4 套算法路顺数据由页面一键重跑生成
  - 关键变更：
    1. **导入接口放宽**：`/api/upload/floorplan` 路顺/底数改为可选——云端已有时只传底图即可重提取坐标并复用已有路顺/底数；要更换仍可三件套一起传。支持切换不同仓库（上传该仓库底图+路顺+底数）
    2. **算法计算中进度遮罩**：上传/计算时界面中央弹出遮罩（放大黄色流程日志 + 不确定流动进度条 + "计算中，请勿操作"），全屏封锁鼠标点击，避免误以为算完/算错
    3. **修正长春1507数据集**：此前云端误用混有武汉等仓库的路顺/底数（匹配率仅24%），导致1947单无坐标；v3.0.0 数据对齐为长春全集（匹配率95%）
- **获取方式（GitHub 存档）**：
  - zip：`https://github.com/chenwanjing-droid/picking-simulation-v1/archive/refs/tags/v3.0.0.zip`
  - tar.gz：`https://github.com/chenwanjing-droid/picking-simulation-v1/archive/refs/tags/v3.0.0.tar.gz`

### v2.0.0 — 2026-08-07
- **Tag 说明**：坐标偏移修正 + 通道自动提取 + 编码归一化 + 匹配率预警；接入长春全量数据
- **发布说明草稿**：[`releases/v2.0.0.md`](releases/v2.0.0.md)
- **线上部署（独立 URL）**：**https://ab7f25401f28489c6.gz3.agentos-app.net**
  - 源码还原自 GitHub `v2.0.0` 存档，置于 `/workspace/app/`
  - 数据：长春全量（coords.json 1507 货位/网格编码；detail.xlsx 70,539 行 / 18 列，运行时"导入底数"上传，仓库不随附 56MB 大文件）；坐标库与 4 套算法路顺数据由页面一键重跑生成
  - 关键修复：底图坐标已是显示空间（无需翻转/二次旋转）；横向通道由坐标自动提取、数量随仓库变化；路顺与底图编码归一化桥接；底图货位与路顺命中率 <50% 前端告警
- **获取方式（GitHub 存档）**：
  - zip：`https://github.com/chenwanjing-droid/picking-simulation-v1/archive/refs/tags/v2.0.0.zip`
  - tar.gz：`https://github.com/chenwanjing-droid/picking-simulation-v1/archive/refs/tags/v2.0.0.tar.gz`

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
