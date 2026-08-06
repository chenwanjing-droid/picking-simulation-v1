#!/usr/bin/env python3
"""
从 xlsx 构建路线数据（不翻转坐标）
用法：
  python build_data.py [xlsx路径] [输出json路径]
默认输入 data/detail.xlsx，输出 data/route.json

Web 模式下由 app.py 调用 build_route(xlsx_path, coords, out_path)，
对 4 个「算法X-组车结果.xlsx」分别构建 route_algo1.json ~ route_algo4.json。
"""

import json
import sys
from pathlib import Path

import openpyxl

import 组车算法  # 复用框规则：box_of / is_full（小框/大框容积常量）


def describe_box(comp):
    """根据车内订单的 (大小框, 框数) 列表生成组框情况描述。

    例：8个小框 / 4个大框 / 2个大框×2 / 1个大框×3 + 1个大框×1 /
        超框（大框×7） / 5个小框（未满车）
    """
    if not comp:
        return ""
    # 超车：大框框数>4（超车单独成车，直接取该订单框数）
    for size, n in comp:
        if size == "大框" and n > 组车算法.OVER_BOX:
            return f"超框（大框×{n}）"
    from collections import Counter
    cnt = Counter(comp)
    parts = []
    # 小框在前；大框按框数降序
    for (size, n), c in sorted(cnt.items(), key=lambda x: (x[0][0] != "小框", -x[0][1])):
        if size == "小框":
            parts.append(f"{c}个小框")
        elif n > 1:
            parts.append(f"{c}个大框×{n}")
        else:
            parts.append(f"{c}个大框")
    desc = " + ".join(parts)
    if not 组车算法.is_full(comp):
        desc += "（未满车）"
    return desc

# ── 配置 ──────────────────────────────────────────
DATA_DIR = Path(__file__).resolve().parent / "data"
DEFAULT_XLSX = DATA_DIR / "detail.xlsx"
COORDS_JSON = DATA_DIR / "coords.json"
ROUTE_JSON = DATA_DIR / "route.json"

# 6 条横向通道（y 坐标，不翻转，左上原点）
AISLES = [
    {"id": 1, "y": 210, "label": "B-01-01-偶 ↔ C-02-01-偶"},
    {"id": 2, "y": 318, "label": "C-02-05-偶 ↔ D-02-01-偶"},
    {"id": 3, "y": 415, "label": "D-03-05-偶 ↔ E-02-01-奇"},
    {"id": 4, "y": 484, "label": "E-02-03-奇 ↔ E-02-04-奇"},
    {"id": 5, "y": 583, "label": "E-04-07-奇 ↔ F-01-01-奇"},
    {"id": 6, "y": 698, "label": "F-03-06-偶 正下方行间隙"},
]


def parse_raw_code(raw: str):
    """
    解析 xlsx 中的 9 位无连字符编码
    例: A10010102 → 区域=A, 通道=10, 节=01, 层=01, 格=02
    """
    if not raw or len(raw) != 9:
        return None
    region = raw[0]
    if region not in "ABCDEFKPQRST":
        return None
    try:
        aisle = int(raw[1:3])
        section = int(raw[3:5])
        layer = int(raw[5:7])
        slot = int(raw[7:9])
    except ValueError:
        return None
    return {"region": region, "aisle": aisle, "section": section, "layer": layer, "slot": slot}


def raw_to_map_code(raw: str):
    """
    将 xlsx 9 位编码映射到地图 4 段编码（奇/偶）
    规则：用第 4 段"层"的奇偶决定取"奇"还是"偶"
    例: A10010102 → A-10-01-奇 (层=01, 奇数)
    """
    parsed = parse_raw_code(raw)
    if parsed is None:
        return None
    region = parsed["region"]
    aisle = parsed["aisle"]
    section = parsed["section"]
    layer = parsed["layer"]
    parity = "奇" if layer % 2 == 1 else "偶"
    return f"{region}-{aisle:02d}-{section:02d}-{parity}"


def build_route(xlsx_path: str = None, coords=None, out_path: str = None, with_box: bool = True):
    """从 xlsx 构建路线数据。

    参数：
      xlsx_path  路线 xlsx（底数或算法X-组车结果.xlsx，需含 任务号/拣货货位/拣货时间 列）
      coords     坐标 dict（含 shelf_codes/grid_codes/start/end）；None 时从 data/coords.json 读取
      out_path   输出 json 路径；None 时仅返回不写文件
      with_box   是否推算组框情况（需 客户编码/商品体积 列；算法1 原始明细传 False）
    """
    if xlsx_path is None:
        xlsx_path = str(DEFAULT_XLSX)

    # 加载坐标库
    if coords is None:
        with open(COORDS_JSON, "r", encoding="utf-8") as f:
            coords = json.load(f)

    # 合并所有编码到一个查找表
    code_map = {}
    for code, pos in coords["shelf_codes"].items():
        code_map[code] = pos
    for code, pos in coords["grid_codes"].items():
        code_map[code] = pos

    start = coords["start"]
    end = coords["end"]

    # 读取 xlsx
    wb = openpyxl.load_workbook(xlsx_path, read_only=True)
    ws = wb[wb.sheetnames[0]]

    # 获取列索引（列名缺失时抛出带中文提示的错误，由前端弹窗展示）
    headers = [cell.value for cell in next(ws.iter_rows(min_row=1, max_row=1))]
    required = ["任务号", "拣货货位", "拣货时间"]
    missing = [h for h in required if h not in headers]
    if missing:
        raise ValueError("路线文件缺少必需列: " + "、".join(missing))
    col_task = headers.index("任务号")
    col_loc = headers.index("拣货货位")
    col_date = headers.index("拣货时间")
    # 支付时间（可选列）：用于车次的最早/最晚支付时间
    col_pay = headers.index("支付时间") if "支付时间" in headers else None
    # 客户编码/商品体积（可选列）：用于推算组框情况
    col_cust = headers.index("客户编码") if with_box and "客户编码" in headers else None
    col_vol = headers.index("商品体积") if with_box and "商品体积" in headers else None

    # 按任务号分组
    trips_data = {}
    for row in ws.iter_rows(min_row=2, values_only=True):
        task_id = str(row[col_task]) if row[col_task] else None
        raw_code = str(row[col_loc]) if row[col_loc] else None
        date = str(row[col_date]) if row[col_date] else ""

        if not task_id or not raw_code:
            continue

        if task_id not in trips_data:
            trips_data[task_id] = {"date": date, "raw_codes": [], "pay_times": [],
                                   "vol_by_cust": {}}
        trips_data[task_id]["raw_codes"].append(raw_code)
        if col_pay is not None and row[col_pay]:
            trips_data[task_id]["pay_times"].append(str(row[col_pay]))
        if col_cust is not None and col_vol is not None:
            cust = str(row[col_cust]) if row[col_cust] else ""
            try:
                vol = float(row[col_vol]) if row[col_vol] is not None else 0.0
            except (ValueError, TypeError):
                vol = 0.0
            if cust:
                d = trips_data[task_id]["vol_by_cust"]
                d[cust] = d.get(cust, 0.0) + vol
    wb.close()

    # 构建每个车次
    trips = []
    for task_id, data in sorted(trips_data.items()):
        stops = []
        missed = []
        seen_codes = set()
        seen_missed = set()

        for raw in data["raw_codes"]:
            map_code = raw_to_map_code(raw)
            if map_code is None:
                # 格式非法：按原始编码去重后记入 missed
                if raw not in seen_missed:
                    seen_missed.add(raw)
                    missed.append(raw)
                continue

            if map_code in seen_codes:
                continue  # 去重
            seen_codes.add(map_code)

            if map_code in code_map:
                pos = code_map[map_code]
                stops.append({
                    "raw": raw,
                    "code": map_code,
                    "x": pos["x"],
                    "y": pos["y"],
                })
            else:
                # 映射不到坐标库：去重后记入 missed，计为 1 个停靠点（不画点）
                missed.append(raw)

        # 保留 xlsx 原始拣货顺序（组车结果已按任务号内货位路顺排序）
        # 后续如果需要最短路径，可启用下面的 greedy_nearest_neighbor()
        # stops = greedy_nearest_neighbor(stops, start, end)

        # 添加序号
        for i, stop in enumerate(stops):
            stop["seq"] = i + 1

        # 支付时间极值（明细行口径）
        pays = sorted(data["pay_times"])

        # 组框情况：按客户编码聚合体积 → 每单 (大小框, 框数) → 组合描述
        box_desc = ""
        if col_cust is not None and col_vol is not None and data["vol_by_cust"]:
            comp = [组车算法.box_of(v) for v in data["vol_by_cust"].values()]
            box_desc = describe_box(comp)

        trips.append({
            "task_id": task_id,
            "date": data["date"],
            "pay_earliest": pays[0] if pays else "",
            "pay_latest": pays[-1] if pays else "",
            "box_desc": box_desc,
            "row_count": len(data["raw_codes"]),
            # 停靠点数 = 可映射停靠点 + 未映射编码（去重后每个计 1）
            "stop_count": len(stops) + len(missed),
            "mapped_count": len(stops),
            "missed": missed,
            "stops": stops,
        })

    # 构建输出
    route = {
        "meta": {
            "aisles": AISLES,
            "coord_system": "左上原点（不翻转，PDF原生y）",
        },
        "start": start,
        "end": end,
        "trips": trips,
    }

    # 写入 JSON
    if out_path:
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(route, f, ensure_ascii=False, indent=2)

    print(f"✅ 路线构建完成: 车次 {len(trips)} 个"
          + (f"，输出: {out_path}" if out_path else ""))

    return route


def greedy_nearest_neighbor(stops, start, end):
    """贪心最近邻排序：从起点出发，每步选最近的未拣货位，最后到终点"""
    if not stops:
        return stops

    remaining = list(stops)
    ordered = []

    current = {"x": start["x"], "y": start["y"]}

    while remaining:
        best_idx = 0
        best_dist = float("inf")
        for i, stop in enumerate(remaining):
            dist = abs(current["x"] - stop["x"]) + abs(current["y"] - stop["y"])
            # 简化距离（曼哈顿），实际路径距离需考虑通道
            # 但排序用曼哈顿近似即可
            if dist < best_dist:
                best_dist = dist
                best_idx = i
        ordered.append(remaining.pop(best_idx))
        current = {"x": ordered[-1]["x"], "y": ordered[-1]["y"]}

    return ordered


if __name__ == "__main__":
    xlsx_path = sys.argv[1] if len(sys.argv) > 1 else None
    out_path = sys.argv[2] if len(sys.argv) > 2 else str(ROUTE_JSON)
    build_route(xlsx_path, out_path=out_path)
