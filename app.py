"""
全域订单智能组车 & 拣选 —— Web 后端 API
Flask 服务：导入（底数/底图）、算法执行、导出、路顺展示
"""

import io
import json
import os
import threading
import traceback
import zipfile
from pathlib import Path

import openpyxl
from flask import Flask, jsonify, request, send_file, send_from_directory

import build_data
import extract_coords
import 组车算法

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"

app = Flask(__name__,
            static_folder=str(BASE_DIR / "static"),
            static_url_path="/static")
app.config["MAX_CONTENT_LENGTH"] = 200 * 1024 * 1024  # 上传上限 200MB

# ── 配置 ──────────────────────────────────────────
PT_PER_METER = 13.5833333333333  # 13.5833333333333 pt = 1 米

AISLES = build_data.AISLES  # 默认值，实际从 coords.json 动态读取

# 底数文件必需的 18 列（严格校验，与规范一致）
REQUIRED_DETAIL_COLUMNS = [
    "任务号", "拣货货位", "订单编号", "客户编码", "商品编码", "商品批号",
    "商品数", "商品规格", "长", "宽", "高", "单位体积_mm3", "商品体积",
    "支付时间", "任务生成时间", "拣货时间", "出库时间", "运单号",
]

DETAIL_XLSX = DATA_DIR / "detail.xlsx"
FLOORPLAN_PDF = DATA_DIR / "规划图.pdf"
ROUTE_ORDER_XLSX = DATA_DIR / "route_order.xlsx"
COORDS_JSON = DATA_DIR / "coords.json"
COORDS_XLSX = DATA_DIR / "coords_library.xlsx"
FLOORPLAN_PNG = DATA_DIR / "floorplan.png"

ALGO_RESULT_FILES = {i: DATA_DIR / f"算法{i}-组车结果.xlsx" for i in range(1, 5)}
ROUTE_JSONS = {i: DATA_DIR / f"route_algo{i}.json" for i in range(1, 5)}

EXPORT_FILES = {
    "coords_library": COORDS_XLSX,
    "algo1": ALGO_RESULT_FILES[1],
    "algo2": ALGO_RESULT_FILES[2],
    "algo3": ALGO_RESULT_FILES[3],
    "algo4": ALGO_RESULT_FILES[4],
}

# ── 运行状态（内存）────────────────────────────────
_run_lock = threading.Lock()
_run_state = {"status": "idle", "logs": [], "error": None}  # idle|running|done|error
_summary_cache = {}


def _log(msg):
    _run_state["logs"].append(str(msg))
    print(msg, flush=True)


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


# ── 路径计算（不跨货架）─────────────────────────────
def get_aisles():
    """获取当前通道列表（从 coords.json 动态读取，无则用默认值）"""
    if COORDS_JSON.exists():
        try:
            coords = load_json(COORDS_JSON)
            if coords.get("aisles"):
                return coords["aisles"]
        except Exception:
            pass
    return AISLES


def _codes_from_xlsx(path, aliases):
    """读取 xlsx 某列（按别名优先）的所有货位编码集合；列缺失返回 None。"""
    try:
        wb = openpyxl.load_workbook(str(path), read_only=True)
        ws = wb[wb.sheetnames[0]]
        header = [str(h).strip() if h is not None else "" for h in
                  next(ws.iter_rows(min_row=1, max_row=1, values_only=True))]
        wb.close()
        col = None
        for a in aliases:
            if a in header:
                col = header.index(a)
                break
        if col is None:
            return None
        # 重新打开读数据（read_only 迭代需重新读取）
        wb = openpyxl.load_workbook(str(path), read_only=True)
        ws = wb[wb.sheetnames[0]]
        codes = set()
        for row in ws.iter_rows(min_row=2, values_only=True):
            v = row[col]
            if v is not None:
                codes.add(str(v).strip())
        wb.close()
        return codes
    except Exception:
        return None


def check_match_rate():
    """检查路顺/底数编码与底图坐标库的匹配率，返回告警信息（若过低）。

    返回 dict: {"route": {...}, "detail": {...}, "warning": str|None}
    """
    if not COORDS_JSON.exists():
        return {"route": None, "detail": None, "warning": None}
    coords = load_json(COORDS_JSON)
    floor_codes = set(coords.get("shelf_codes", {}).keys()) | set(coords.get("grid_codes", {}).keys())

    def rate(codes):
        if not codes:
            return None
        matched = sum(1 for c in codes if any(
            k in floor_codes for k in 组车算法.normalize_location_keys(c)))
        return matched, len(codes), matched / len(codes)

    result = {"route": None, "detail": None, "warning": None}
    route_codes = _codes_from_xlsx(ROUTE_ORDER_XLSX, ("货位编码", "货位号", "货位码", "拣货货位"))
    detail_codes = _codes_from_xlsx(DETAIL_XLSX, ("拣货货位", "货位编码", "货位号", "货位码"))
    if route_codes is not None:
        r = rate(route_codes)
        if r:
            result["route"] = {"matched": r[0], "total": r[1], "rate": round(r[2], 3)}
    if detail_codes is not None:
        r = rate(detail_codes)
        if r:
            result["detail"] = {"matched": r[0], "total": r[1], "rate": round(r[2], 3)}

    # 任一匹配率过低（<50%）则告警，提示可能错配不同仓库或底图不完整
    THRESHOLD = 0.5
    low = [k for k in ("route", "detail") if result[k] and result[k]["rate"] < THRESHOLD]
    if low:
        parts = []
        for k in low:
            name = "路顺" if k == "route" else "底数"
            parts.append(f"{name}匹配率 {result[k]['rate']*100:.0f}%（{result[k]['matched']}/{result[k]['total']}）")
        result["warning"] = ("⚠ 货位编码与底图坐标匹配率过低：" + "；".join(parts) +
                             "。可能错配了不同仓库的文件，或底图未完整标注该仓库货位，"
                             "未匹配到的货位将不显示坐标。")
    return result


def compute_polyline(stops, start, end):
    """计算完整折线（含拐点）"""
    aisles = get_aisles()
    points = [{"x": start["x"], "y": start["y"]}]

    def leg(x1, y1, x2, y2):
        if abs(x1 - x2) < 1:
            points.append({"x": x2, "y": y2})
        else:
            best_dist = float("inf")
            best_ya = aisles[0]["y"]
            for aisle in aisles:
                ya = aisle["y"]
                dist = abs(y1 - ya) + abs(x1 - x2) + abs(y2 - ya)
                if dist < best_dist:
                    best_dist = dist
                    best_ya = ya
            points.append({"x": x1, "y": best_ya})
            points.append({"x": x2, "y": best_ya})
            points.append({"x": x2, "y": y2})

    for stop in stops:
        prev = points[-1]
        leg(prev["x"], prev["y"], stop["x"], stop["y"])
    prev = points[-1]
    leg(prev["x"], prev["y"], end["x"], end["y"])
    return points


def compute_total_distance(polyline):
    total = 0
    for i in range(1, len(polyline)):
        dx = abs(polyline[i]["x"] - polyline[i - 1]["x"])
        dy = abs(polyline[i]["y"] - polyline[i - 1]["y"])
        total += dx + dy
    return round(total, 1)


# ── 算法流程 ───────────────────────────────────────
def run_pipeline():
    """完整流程：坐标提取（如无）→ 组车 4 算法 → 4 套路顺数据"""
    global _summary_cache
    try:
        if not DETAIL_XLSX.exists():
            raise ValueError("请先导入底数文件")
        if not COORDS_XLSX.exists() or not COORDS_JSON.exists():
            if not FLOORPLAN_PDF.exists():
                raise ValueError("请先导入底图文件")
            _log("[流程] 从底图提取货位坐标…")
            extract_coords.extract_coords_from_pdf(str(FLOORPLAN_PDF), str(DATA_DIR))

        _log("[流程] 执行组车算法（算法1/2/3/4）…")
        route_xlsx = str(ROUTE_ORDER_XLSX) if ROUTE_ORDER_XLSX.exists() else None
        组车算法.run(str(DETAIL_XLSX), str(COORDS_XLSX), route_xlsx,
                     out_dir=str(DATA_DIR), log=_log)

        coords = load_json(COORDS_JSON)
        for i in range(1, 5):
            _log(f"[流程] 构建算法{i}路顺数据…")
            # 算法1 为未组车的原始明细，不推算组框情况
            build_data.build_route(str(ALGO_RESULT_FILES[i]), coords,
                                   out_path=str(ROUTE_JSONS[i]), with_box=(i != 1))

        _summary_cache = {}
        _run_state["status"] = "done"
        _log("[流程] 全部完成 ✅")
    except Exception as e:
        _run_state["status"] = "error"
        _run_state["error"] = str(e)
        _log("[错误] " + str(e))
        traceback.print_exc()


# ── 页面与静态资源 ─────────────────────────────────
@app.route("/")
def index():
    return send_from_directory(str(BASE_DIR / "static"), "index.html")


@app.route("/data/<path:filename>")
def data_files(filename):
    """底图等运行时生成的资源"""
    return send_from_directory(str(DATA_DIR), filename)


# ── 状态 / 导入 / 执行 ─────────────────────────────
@app.route("/api/status")
def api_status():
    return jsonify({
        "has_detail": DETAIL_XLSX.exists(),
        "has_floorplan": FLOORPLAN_PDF.exists(),
        "has_route": ROUTE_ORDER_XLSX.exists(),
        "has_coords": COORDS_JSON.exists(),
        "algo_ready": {str(i): ROUTE_JSONS[i].exists() for i in range(1, 5)},
        "run": {"status": _run_state["status"], "error": _run_state["error"],
                "logs": _run_state["logs"][-50:]},
    })


@app.route("/api/upload/detail", methods=["POST"])
def api_upload_detail():
    """导入底数文件：不校验文件名，严格校验 18 个字段"""
    f = request.files.get("file")
    if f is None or not f.filename:
        return jsonify({"ok": False, "error": "未接收到文件"}), 400

    tmp = DATA_DIR / "detail_upload_tmp.xlsx"
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    f.save(str(tmp))

    try:
        wb = openpyxl.load_workbook(str(tmp), read_only=True)
        ws = wb[wb.sheetnames[0]]
        header_row = next(ws.iter_rows(min_row=1, max_row=1, values_only=True))
        wb.close()
        headers = [str(h).strip() if h is not None else "" for h in header_row]
    except Exception:
        tmp.unlink(missing_ok=True)
        return jsonify({"ok": False, "error": "文件无法解析，请上传有效的 .xlsx Excel 文件"}), 400

    missing = [c for c in REQUIRED_DETAIL_COLUMNS if c not in headers]
    if missing:
        tmp.unlink(missing_ok=True)
        return jsonify({
            "ok": False,
            "error": "底数文件字段错误，缺少以下必需列：",
            "missing": missing,
            "required": REQUIRED_DETAIL_COLUMNS,
        }), 400

    os.replace(str(tmp), str(DETAIL_XLSX))
    return jsonify({"ok": True, "columns": len(headers)})


@app.route("/api/upload/floorplan", methods=["POST"])
def api_upload_floorplan():
    """导入底图（PDF）。路顺/底数若已存在可只传底图重提取坐标（复用已有）；
    也可底图+路顺+底数三件套一起导入（校验更严格，确保一致）。"""
    f = request.files.get("file")
    if f is None or not f.filename:
        return jsonify({"ok": False, "error": "未接收到底图文件"}), 400

    f_route = request.files.get("route")
    f_detail = request.files.get("detail")
    have_route = f_route is not None and bool(f_route.filename)
    have_detail = f_detail is not None and bool(f_detail.filename)

    # 若未提供路顺/底数，则要求云端已有对应文件（复用，避免错配不同仓库）
    if not have_route and not ROUTE_ORDER_XLSX.exists():
        return jsonify({"ok": False,
                        "error": "尚未导入货位路顺文件，请在导入底图时一并上传路顺文件"}), 400
    if not have_detail and not DETAIL_XLSX.exists():
        return jsonify({"ok": False,
                        "error": "尚未导入底数文件，请在导入底图时一并上传底数文件"}), 400

    DATA_DIR.mkdir(parents=True, exist_ok=True)

    tmp_route = None
    if have_route:
        # ── 校验路顺文件 ──
        tmp_route = DATA_DIR / "route_upload_tmp.xlsx"
        f_route.save(str(tmp_route))
        try:
            wb = openpyxl.load_workbook(str(tmp_route), read_only=True)
            ws = wb[wb.sheetnames[0]]
            header_row = next(ws.iter_rows(min_row=1, max_row=1, values_only=True))
            wb.close()
            headers = [str(h).strip() if h is not None else "" for h in header_row]
            route_col = None
            for alias in ("货位编码", "货位号", "货位码", "拣货货位"):
                if alias in headers:
                    route_col = alias
                    break
            if route_col is None:
                tmp_route.unlink(missing_ok=True)
                return jsonify({
                    "ok": False,
                    "error": "路顺文件缺少必需列：货位编码",
                    "missing": ["货位编码"],
                }), 400
        except Exception:
            tmp_route.unlink(missing_ok=True)
            return jsonify({"ok": False, "error": "路顺文件无法解析，请上传有效的 .xlsx Excel 文件"}), 400

    tmp_detail = None
    if have_detail:
        # ── 校验底数文件 ──
        tmp_detail = DATA_DIR / "detail_upload_tmp.xlsx"
        f_detail.save(str(tmp_detail))
        try:
            wb = openpyxl.load_workbook(str(tmp_detail), read_only=True)
            ws = wb[wb.sheetnames[0]]
            header_row = next(ws.iter_rows(min_row=1, max_row=1, values_only=True))
            wb.close()
            detail_headers = [str(h).strip() if h is not None else "" for h in header_row]
        except Exception:
            if tmp_route:
                tmp_route.unlink(missing_ok=True)
            tmp_detail.unlink(missing_ok=True)
            return jsonify({"ok": False, "error": "底数文件无法解析，请上传有效的 .xlsx Excel 文件"}), 400

        missing_detail = [c for c in REQUIRED_DETAIL_COLUMNS if c not in detail_headers]
        if missing_detail:
            if tmp_route:
                tmp_route.unlink(missing_ok=True)
            tmp_detail.unlink(missing_ok=True)
            return jsonify({
                "ok": False,
                "error": "底数文件字段错误，缺少以下必需列：",
                "missing": missing_detail,
                "required": REQUIRED_DETAIL_COLUMNS,
            }), 400

    # ── 校验通过，按需保存（仅替换提供的文件；未提供的复用已有）──
    if tmp_route is not None:
        os.replace(str(tmp_route), str(ROUTE_ORDER_XLSX))
    if tmp_detail is not None:
        os.replace(str(tmp_detail), str(DETAIL_XLSX))

    # 保存底图并重提取坐标
    f.save(str(FLOORPLAN_PDF))
    try:
        coords = extract_coords.extract_coords_from_pdf(str(FLOORPLAN_PDF), str(DATA_DIR))
    except Exception as e:
        return jsonify({"ok": False, "error": f"底图解析失败：{e}"}), 400

    # 校验路顺/底数与底图坐标的匹配率，过低则告警（防错配不同仓库）
    match_info = check_match_rate()

    return jsonify({
        "ok": True,
        "total_count": coords["meta"]["total_count"],
        "match": match_info,
        "reused_route": not have_route,
        "reused_detail": not have_detail,
    })


@app.route("/api/upload/route", methods=["POST"])
def api_upload_route():
    """独立导入货位路顺文件（xlsx），不限定文件名，校验货位编码列"""
    f = request.files.get("file")
    if f is None or not f.filename:
        return jsonify({"ok": False, "error": "未接收到文件"}), 400

    tmp = DATA_DIR / "route_upload_tmp.xlsx"
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    f.save(str(tmp))

    try:
        wb = openpyxl.load_workbook(str(tmp), read_only=True)
        ws = wb[wb.sheetnames[0]]
        header_row = next(ws.iter_rows(min_row=1, max_row=1, values_only=True))
        wb.close()
        headers = [str(h).strip() if h is not None else "" for h in header_row]
    except Exception:
        tmp.unlink(missing_ok=True)
        return jsonify({"ok": False, "error": "文件无法解析，请上传有效的 .xlsx Excel 文件"}), 400

    # 尝试匹配"货位编码"及其别名
    route_col = None
    for alias in ("货位编码", "货位号", "货位码", "拣货货位"):
        if alias in headers:
            route_col = alias
            break
    if route_col is None:
        tmp.unlink(missing_ok=True)
        return jsonify({
            "ok": False,
            "error": "路顺文件缺少必需列：货位编码",
            "missing": ["货位编码"],
        }), 400

    os.replace(str(tmp), str(ROUTE_ORDER_XLSX))
    return jsonify({"ok": True, "matched_col": route_col, "columns": len(headers)})


@app.route("/api/run", methods=["POST"])
def api_run():
    """触发算法流程（后台线程）"""
    with _run_lock:
        if _run_state["status"] == "running":
            return jsonify({"ok": False, "error": "算法正在运行中，请稍后"}), 409
        _run_state["status"] = "running"
        _run_state["error"] = None
        _run_state["logs"] = []
        t = threading.Thread(target=run_pipeline, daemon=True)
        t.start()
    return jsonify({"ok": True})


# ── 导出 ──────────────────────────────────────────
@app.route("/api/export/list")
def api_export_list():
    files = []
    for key, path in EXPORT_FILES.items():
        files.append({
            "key": key,
            "name": path.name,
            "ready": path.exists(),
            "size": path.stat().st_size if path.exists() else 0,
        })
    return jsonify({"files": files})


@app.route("/api/export")
def api_export():
    """按 key 导出 1~N 个文件；单个直接下载，多个打包 zip"""
    keys = [k for k in request.args.get("files", "").split(",") if k]
    keys = [k for k in keys if k in EXPORT_FILES and EXPORT_FILES[k].exists()]
    if not keys:
        return jsonify({"ok": False, "error": "没有可导出的文件（请先执行算法）"}), 400

    if len(keys) == 1:
        path = EXPORT_FILES[keys[0]]
        return send_file(str(path), as_attachment=True, download_name=path.name)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for k in keys:
            path = EXPORT_FILES[k]
            zf.write(str(path), arcname=path.name)
    buf.seek(0)
    return send_file(buf, as_attachment=True, download_name="组车结果导出.zip",
                     mimetype="application/zip")


# ── 路顺数据 ───────────────────────────────────────
def build_summary(algo: int):
    """构建某算法的路顺汇总（带缓存），距离同时给 pt 和米"""
    if algo in _summary_cache:
        return _summary_cache[algo]

    route = load_json(ROUTE_JSONS[algo])
    start = route["start"]
    end = route["end"]

    trips_summary = []
    total_stops = 0
    total_distance = 0.0
    all_regions = set()
    all_missed = []

    for trip in route["trips"]:
        stops = trip["stops"]
        polyline = compute_polyline(stops, start, end)
        dist = compute_total_distance(polyline)

        regions = set()
        for stop in stops:
            code = stop["code"]
            if "-" in code:
                region = code.split("-")[0]
                if region in "ABCDEF":
                    regions.add(region)

        trips_summary.append({
            "task_id": trip["task_id"],
            "date": trip["date"],
            "pay_earliest": trip.get("pay_earliest", ""),
            "pay_latest": trip.get("pay_latest", ""),
            "box_desc": trip.get("box_desc", ""),
            "row_count": trip["row_count"],
            "stop_count": trip["stop_count"],
            "mapped_count": trip.get("mapped_count", trip["stop_count"]),
            "stops": stops,
            "polyline": polyline,
            "total": dist,
            "total_m": round(dist / PT_PER_METER, 1),
            "regions": sorted(regions),
            "missed": trip["missed"],
        })

        total_stops += trip["stop_count"]
        total_distance += dist
        all_regions.update(regions)
        all_missed.extend(trip["missed"])

    summary = {
        "conclusion": {
            "trip_count": len(route["trips"]),
            "total_rows": sum(t["row_count"] for t in route["trips"]),
            "total_stops": total_stops,
            "total_distance": round(total_distance, 1),
            "total_distance_m": round(total_distance / PT_PER_METER, 1),
            "regions": sorted(all_regions),
            "missed_count": len(all_missed),
            "missed": all_missed,
        },
        "start": start,
        "end": end,
        "trips": trips_summary,
    }
    _summary_cache[algo] = summary
    return summary


@app.route("/api/summary")
def api_summary():
    """某算法的路顺汇总；?algo=1..4，缺省 1"""
    try:
        algo = int(request.args.get("algo", "1"))
    except ValueError:
        algo = 1
    if algo not in ROUTE_JSONS or not ROUTE_JSONS[algo].exists():
        return jsonify({"ok": False, "error": f"算法{algo}路顺数据尚未生成，请先执行算法"}), 404
    return jsonify(build_summary(algo))


@app.route("/api/coords")
def api_coords():
    """全部货位坐标和起终点"""
    if not COORDS_JSON.exists():
        return jsonify({"ok": False, "error": "坐标库尚未生成，请先导入底图"}), 404
    return jsonify(load_json(COORDS_JSON))


@app.route("/api/aisles")
def api_aisles():
    """横向通道 y 值和编号（从 coords.json 动态读取）"""
    return jsonify(get_aisles())


@app.route("/api/path", methods=["POST"])
def api_path():
    """传入任意编码，服务器返回不跨货架路径"""
    data = request.get_json()
    codes = data.get("codes", [])

    coords = load_json(COORDS_JSON)
    code_map = {}
    for code, pos in coords["shelf_codes"].items():
        code_map[code] = pos
    for code, pos in coords["grid_codes"].items():
        code_map[code] = pos

    start = coords["start"]
    end = coords["end"]

    stops = []
    missed = []
    for code in codes:
        # 用归一化候选键匹配，兼容路顺/底数（无短横）与底图（带短横+奇偶）写法
        matched = None
        for cand in 组车算法.normalize_location_keys(code):
            if cand in code_map:
                matched = cand
                break
        if matched:
            stops.append({"code": matched, **code_map[matched]})
        else:
            missed.append(code)

    polyline = compute_polyline(stops, start, end)
    dist = compute_total_distance(polyline)

    return jsonify({
        "stops": stops,
        "polyline": polyline,
        "total": dist,
        "total_m": round(dist / PT_PER_METER, 1),
        "missed": missed,
    })


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
