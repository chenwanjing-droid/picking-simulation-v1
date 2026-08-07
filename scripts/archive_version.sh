#!/usr/bin/env bash
#
# archive_version.sh — picking-simulation 多版本存档脚本
#
# 子命令：
#   list                 列出仓库所有 Tag（即已有版本）
#   release <ver> [notes.md]   为指定 Tag 创建 GitHub Release（自动读取说明文件）
#   archive <ver>        把指定版本的源码 zip/tar.gz 下载到 archives/<ver>/
#   all <ver> [notes]    先建 Release，再拉取本地归档（一条龙）
#
# 前置：
#   1) GitHub 连接器已在 CodeBuddy 授权（设置 → 连接器 → GitHub），
#      使沙箱对 github.com / api.github.com 的流量可经网关放行；
#      或在本机/CI 等可直连 GitHub 的环境运行。
#   2) 设置环境变量 GITHUB_TOKEN（需对仓库有写权限）。
#      可用：source <github-connector>/scripts/get_token.sh github
#
# 用法示例：
#   export GITHUB_TOKEN=ghu_xxx
#   ./archive_version.sh list
#   ./archive_version.sh release v1.0.0 releases/v1.0.0.md
#   ./archive_version.sh archive v1.0.0
#   ./archive_version.sh all v1.0.0 releases/v1.0.0.md
#
set -euo pipefail

REPO="chenwanjing-droid/picking-simulation-v1"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ARCHIVE_DIR="$ROOT/archives"
API="https://api.github.com/repos/$REPO"

# ---- 鉴权辅助（按需调用）----
require_token() {
  if [[ -z "${GITHUB_TOKEN:-}" ]]; then
    echo "❌ 请先设置环境变量 GITHUB_TOKEN（需仓库写权限）" >&2
    echo "   例如：source <github-connector>/scripts/get_token.sh github" >&2
    exit 1
  fi
  auth_header=(-H "Authorization: Bearer $GITHUB_TOKEN")
}
api() { curl -fsS "${auth_header[@]}" "$@"; }

# ---- 子命令 ----

cmd_list() {
  require_token
  echo "📋 $REPO 的版本（Tags）："
  api "$API/tags?per_page=100" \
    | python3 -c '
import sys, json
try:
    data = json.load(sys.stdin)
except Exception:
    print("  (无法解析，可能无网络或 token 无效)"); sys.exit(0)
if not data:
    print("  暂无 Tag")
for t in data:
    print("  -", t["name"])
'
}

cmd_release() {
  require_token
  local ver="$1"
  local notes_file="${2:-$ROOT/releases/$ver.md}"
  local body
  if [[ ! -f "$notes_file" ]]; then
    echo "⚠️  未找到说明文件 $notes_file，将使用默认说明。" >&2
    body="自动发布的 $ver 版本。"
  else
    body="$(cat "$notes_file")"
  fi
  echo "🚀 为 $ver 创建 GitHub Release ..."
  # 用临时文件承载 body，避免单引号/特殊字符破坏 json 构造
  local payload_file
  payload_file="$(mktemp)"
  python3 - "$ver" "$body" "$payload_file" <<'PY'
import json, sys
ver, body, out = sys.argv[1], sys.argv[2], sys.argv[3]
payload = {
    "tag_name": ver,
    "name": ver,
    "body": body,
    "draft": False,
    "prerelease": False,
}
with open(out, "w", encoding="utf-8") as f:
    json.dump(payload, f, ensure_ascii=False)
PY
  local resp
  resp="$(api -X POST -H "Content-Type: application/json" --data-binary "@$payload_file" "$API/releases")"
  rm -f "$payload_file"
  if echo "$resp" | grep -q '"html_url"'; then
    echo "✅ Release 已创建："
    echo "$resp" | python3 -c 'import sys,json; d=json.load(sys.stdin); print("  ", d.get("html_url"))'
  else
    echo "❌ 创建失败，响应如下：" >&2
    echo "$resp" | head -20 >&2
    exit 1
  fi
}

cmd_archive() {
  require_token
  local ver="$1"
  local dest="$ARCHIVE_DIR/$ver"
  mkdir -p "$dest"
  echo "📦 下载 $ver 源码归档到 $dest ..."
  curl -fsSL -o "$dest/$ver.zip"    "https://github.com/$REPO/archive/refs/tags/$ver.zip"
  curl -fsSL -o "$dest/$ver.tar.gz" "https://github.com/$REPO/archive/refs/tags/$ver.tar.gz"
  echo "✅ 已完成："
  ls -lh "$dest"
}

cmd_all() {
  cmd_release "$@"
  cmd_archive "${1:-}"
}

usage() {
  grep '^#' "$0" | grep -v '^#!' | sed 's/^# \{0,1\}//'
}

# ---- 入口 ----
case "${1:-help}" in
  list)    shift; cmd_list "$@" ;;
  release) shift; cmd_release "$@" ;;
  archive) shift; cmd_archive "$@" ;;
  all)     shift; cmd_all "$@" ;;
  help|-h|--help) usage ;;
  *) echo "未知命令：$1"; usage; exit 1 ;;
esac
