# 部署状态（DEPLOY_STATUS）

> 当前线上部署：**https://ab7f25401f28489c6.gz3.agentos-app.net**
> 当前存档版本：**v3.0.0**（2026-08-07）
> 历史版本：v1.0.0（2026-08-06，独立地址 https://a87760a04a0b51d98.sh7.agentos-app.net）、v2.0.0（2026-08-07）

## 当前版本能力
- 导入接口放宽：路顺/底数可选，复用已有；支持切换不同仓库（上传该仓库底图+路顺+底数）
- 算法计算中进度遮罩：全屏封锁 + 不确定流动进度条
- 数据：长春全量 1507 坐标，路顺/底数匹配率 95%

## 重新发布
`node <publish-skill>/scripts/publish.js --dir /workspace/app --language python --port 5000 --start-cmd "PORT=5000 python app.py"`
（注意：发布会拉取云端数据快照到本地；端口需与云端代理对齐，避免旧实例占用 5000 导致新实例起不来。）
