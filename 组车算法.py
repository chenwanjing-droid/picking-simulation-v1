# -*- coding: utf-8 -*-
"""
全域订单智能组车 —— 数据处理 + 算法1(原商品明细+任务号车次号) + 算法2/3/4(波次制贪心组车)

输入 : 测试路顺文件.xlsx  （商品明细数据，59840 行）
      coords_library.xlsx  （货位坐标库，编码/类型/x/y）
输出 :
  订单明细数据.csv      —— Part1：聚合订单明细，含大小框/框数/货位编码坐标，按支付时间最晚升序
  算法1-组车结果.xlsx    —— 算法1：原商品明细 + 车次号(按任务号顺序)
  算法2-组车结果.xlsx    —— 算法2：波次制组车（基准=支付时间最晚最早，邻近=区域相对距离）
  算法3-组车结果.xlsx    —— 算法3：波次制组车（基准=支付时间最晚最早，邻近=货位坐标欧式距离）
  算法4-组车结果.xlsx    —— 算法4：波次制·加权平衡（基准=支付时间最晚最早，邻近=欧式距离+λ×优先级偏离）

满车标准：6 种固定组合，大小框互不换算
  1) 8 个「小框×1」订单
  2) 4 个「大框×1」订单
  3) 2 个「大框×2」订单
  4) 1 个「大框×3」+ 1 个「大框×1」
  5) 1 个「大框×2」+ 2 个「大框×1」
  6) 1 个「大框×4」订单
  特殊：大框订单框数>4（5/6/7/10）超出任何组合上限 → 可单独下发为一车（超车）

波次（跨天）：每一天的 0:00–8:00 为独立"深夜波次"；8:00 起每 15 分钟一个"日间波次"。
  波次按时间先后处理；当前波次组不完的剩余订单结转下一波次（跨天照常结转）。
  每个自然日的"最末波次"允许把凑不满的订单作为不满车下发。

算法2/3/4 共用波次、满车、末波、超车等框架，仅"基准/邻近"选取方式不同：
  算法2 邻近：区域相对距离（基于区域距离矩阵）
  算法3 邻近：货位坐标欧式距离（两两全组合求和）
  算法4 邻近：欧式距离 + λ×优先级偏离
"""

import csv
import os
import math
import re
from collections import defaultdict, Counter
from datetime import datetime

import openpyxl

# ----------------------------------------------------------------------------
# 0. 配置（算法2/3/4 专用仓库参数）
# ----------------------------------------------------------------------------
SMALL_BOX_VOL = 17025750.0   # 小框容积 mm³
LARGE_BOX_VOL = 44541000.0   # 大框容积 mm³

# 满车组合：(大小框, 框数) 列表；大小框之间无任何换算关系
SMALL_FULL_COUNT = 8         # 组合1：8 个「小框×1」
LARGE_TARGETS = [            # 组合2~6：全部为大框
    [("大框", 1)] * 4,                          # 4 个「大框×1」
    [("大框", 2)] * 2,                          # 2 个「大框×2」
    [("大框", 3), ("大框", 1)],                 # 1 个「大框×3」+ 1 个「大框×1」
    [("大框", 2), ("大框", 1), ("大框", 1)],    # 1 个「大框×2」+ 2 个「大框×1」
    [("大框", 4)],                              # 1 个「大框×4」
]
OVER_BOX = 4                 # 大框框数 > 该值（5/6/7/10）→ 超车单独下发

AREA_PRIORITY = {"A": 1, "B": 2, "C": 3, "D": 4, "E": 5, "F": 6}
DEFAULT_PRIORITY = 999
DEFAULT_DIST = 999

DIST_MATRIX = {
    "A": {"A": 0, "B": 5, "C": 5, "D": 10, "E": 15, "F": 20},
    "B": {"A": 5, "B": 0, "C": 0, "D": 5, "E": 10, "F": 15},
    "C": {"A": 5, "B": 0, "C": 0, "D": 5, "E": 10, "F": 15},
    "D": {"A": 10, "B": 5, "C": 5, "D": 0, "E": 5, "F": 10},
    "E": {"A": 15, "B": 10, "C": 10, "D": 5, "E": 0, "F": 5},
    "F": {"A": 20, "B": 15, "C": 15, "D": 10, "E": 5, "F": 0},
}

LAMBDA = 2.0  # 保留（算法4历史版本使用，当前版本未使用）


# ----------------------------------------------------------------------------
# 满车组合判定
# ----------------------------------------------------------------------------
def comp_key(comp):
    return tuple(sorted(comp))


SMALL_FULL_KEY = comp_key([("小框", 1)] * SMALL_FULL_COUNT)
LARGE_TARGET_KEYS = {comp_key(t) for t in LARGE_TARGETS}


def is_full(comp):
    """comp = 当前车内 (大小框, 框数) 列表。是否恰好符合某满车组合。"""
    if not comp:
        return False
    k = comp_key(comp)
    if all(s == "小框" for s, _ in comp):
        return k == SMALL_FULL_KEY
    return k in LARGE_TARGET_KEYS


def can_grow(comp):
    """当前组合是否仍能继续凑成某满车（即它是某目标的子多重集）。"""
    if not comp:
        return True
    if all(s == "小框" for s, _ in comp):
        return len(comp) < SMALL_FULL_COUNT
    cur = Counter(comp)
    for t in LARGE_TARGET_KEYS:
        tc = Counter(t)
        if all(cur[x] <= tc[x] for x in cur):
            return True
    return False


def is_oversized(order):
    """大框订单框数>4（5/6/7/10），超出任何满车组合上限 → 超车单独下发。"""
    return order["大小框"] == "大框" and order["框数"] > OVER_BOX


# ----------------------------------------------------------------------------
# 距离 / 区域 / 坐标工具
# ----------------------------------------------------------------------------
def dist(src, dst):
    if src == dst:
        return 0
    row = DIST_MATRIX.get(src, {})
    if dst in row:
        return row[dst]
    return DEFAULT_DIST


def area_of(location):
    if location is None:
        return None
    s = str(location).strip()
    if not s:
        return None
    return s[0].upper()


def priority_of(area):
    return AREA_PRIORITY.get(area, DEFAULT_PRIORITY)


def box_of(volume):
    """返回 (大小框, 框数)。体积超过1个小框则只能用大框。"""
    if volume <= SMALL_BOX_VOL:
        return "小框", 1
    return "大框", math.ceil(volume / LARGE_BOX_VOL)


# ----------------------------------------------------------------------------
# 货位坐标库（coords_library.xlsx）
# ----------------------------------------------------------------------------
def load_coords_library(path):
    """加载坐标库，返回 {编码: (x, y)} 字典。"""
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb[wb.sheetnames[0]]
    rows = ws.iter_rows(values_only=True)
    header = list(next(rows))
    coords = {}
    for r in rows:
        rec = dict(zip(header, r))
        code = rec.get("编码")
        x = rec.get("x")
        y = rec.get("y")
        if code and x is not None and y is not None:
            coords[code] = (float(x), float(y))
    return coords


def loc_to_coords_key(loc):
    """拣货货位 → coords_library 编码的映射（奇偶4段，兼容旧调用）。

    货位编码规则：区域-通道-节-层-格（如 A01010106 → A 01 01 01 06）
    coords 编码规则：区域-通道-节-层奇偶（如 A-01-01-奇）
    奇偶取自层号（第4段）：层号奇数→奇，偶数→偶。
    """
    s = str(loc).strip()
    if len(s) < 9:
        return None
    area = s[0]
    rest = s[1:]
    tongdao = rest[0:2]   # 通道
    jie = rest[2:4]       # 节
    ceng = rest[4:6]      # 层
    try:
        ceng_int = int(ceng)
        parity = "奇" if ceng_int % 2 == 1 else "偶"
    except (ValueError, TypeError):
        return None
    return f"{area}-{tongdao}-{jie}-{parity}"


def normalize_location_keys(loc):
    """返回货位编码在坐标库中可能的所有候选键（按优先级尝试）。

    支持两套互相对应的写法：
      - 路顺/底数写法（无短横、含层格）：B14020406 = 区域(1)+通道(2)+节(2)+层(2)+格(2)
      - 底图标注写法（带短横、层用奇偶）：A-01-01-偶
    例：B14020406 -> ['B14020406', 'B-14-02-04-06', 'B-14-02-偶']
    这样无论路顺/底数用哪种写法，都能对齐到同一底图坐标。
    """
    s = str(loc).strip()
    if not s:
        return []
    # 已是底图格式（带短横）：直接作为精确候选
    if "-" in s:
        return [s]
    # 无短横：必须是 字母 + 8 位数字
    m = re.match(r"^([A-Z])(\d{2})(\d{2})(\d{2})(\d{2})$", s)
    if not m:
        return [s]  # 无法识别，原样返回（可能精确命中）
    region, corr, sect, layer, slot = m.groups()
    parity = "奇" if int(layer) % 2 == 1 else "偶"
    return [
        s,                                       # 原样（坐标库若有无短横版）
        f"{region}-{corr}-{sect}-{layer}-{slot}",  # 精确5段
        f"{region}-{corr}-{sect}-{parity}",        # 奇偶4段
    ]


def get_loc_coords(loc, coords_lib):
    """返回单个货位的 (x, y) 坐标；映射失败返回 None。

    会按 normalize_location_keys 产生的候选键依次尝试，
    兼容路顺/底数（无短横）与底图（带短横+奇偶）两种货位编码写法。
    """
    for key in normalize_location_keys(loc):
        if key in coords_lib:
            return coords_lib[key]
    return None


# ----------------------------------------------------------------------------
# 货位路顺（长春货位路顺.xlsx）
# ----------------------------------------------------------------------------
def load_route_order(path):
    """加载货位路顺文件，按文件原始行顺序建立货位编码→序号的映射。

    返回 {货位编码: 序号}，序号从 0 开始，值越小越优先。
    未在路顺文件中的货位编码不在此映射中（排序时排到最后）。
    列名容错：支持"货位编码"/"货位号"/"货位码"/"拣货货位"等别名。
    """
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb[wb.sheetnames[0]]
    rows = ws.iter_rows(values_only=True)
    header = [str(h).strip() if h is not None else "" for h in next(rows)]
    # 列名容错匹配
    loc_idx = None
    for alias in ("货位编码", "货位号", "货位码", "拣货货位"):
        if alias in header:
            loc_idx = header.index(alias)
            break
    if loc_idx is None:
        raise ValueError("路顺文件缺少必需列：货位编码（或别名：货位号、货位码、拣货货位）")
    order = {}
    for seq, r in enumerate(rows):
        code = r[loc_idx]
        if code is not None:
            code = str(code).strip()
            if code and code not in order:  # 首次出现的位置为准
                order[code] = seq
    return order


def euclidean_distance(coords_a, coords_b):
    """两订单间货位坐标的欧式距离（两两全组合求和）。

    订单 A 有 n 个货位坐标，订单 B 有 m 个货位坐标：
    distance = Σ_{i∈A} Σ_{j∈B} sqrt((xi-xj)² + (yi-yj)²)
    """
    total = 0.0
    for (xa, ya) in coords_a:
        for (xb, yb) in coords_b:
            dx = xa - xb
            dy = ya - yb
            total += math.sqrt(dx * dx + dy * dy)
    return total


# ----------------------------------------------------------------------------
# 1. 读取商品明细
# ----------------------------------------------------------------------------
def load_product_details(path):
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    # 优先 Sheet1；用户上传文件 sheet 名可能不同，兜底取第一个 sheet
    ws = wb["Sheet1"] if "Sheet1" in wb.sheetnames else wb[wb.sheetnames[0]]
    rows = ws.iter_rows(values_only=True)
    header = list(next(rows))
    data = [dict(zip(header, r)) for r in rows]
    return header, data


# ----------------------------------------------------------------------------
# 2. 聚合为订单明细（联合主键: 任务号 + 客户编码）
# ----------------------------------------------------------------------------
def aggregate_orders(data, coords_lib=None):
    groups = defaultdict(list)
    for r in data:
        groups[(r["任务号"], r["客户编码"])].append(r)

    orders = []
    for (task_no, cust_code), lines in groups.items():
        loc_set, seen = [], set()
        for r in lines:
            loc = r["拣货货位"]
            if loc is None:
                continue
            loc = str(loc).strip()
            if loc and loc not in seen:
                seen.add(loc)
                loc_set.append(loc)

        areas, aseen = [], set()
        for loc in loc_set:
            a = area_of(loc)
            if a and a not in aseen:
                aseen.add(a)
                areas.append(a)

        areas_sorted = sorted(areas, key=lambda a: priority_of(a))
        loc_sorted = sorted(loc_set, key=lambda l: (priority_of(area_of(l)), l))

        # 货位编码坐标：每个货位查坐标，用顿号隔开
        if coords_lib:
            coord_parts = []
            for loc in loc_sorted:
                c = get_loc_coords(loc, coords_lib)
                if c:
                    coord_parts.append(f"({c[0]},{c[1]})")
                else:
                    coord_parts.append("")
            loc_coords_str = "、".join(coord_parts)
        else:
            loc_coords_str = ""

        # 订单内所有货位坐标列表（用于算法3/4欧式距离计算）
        _coords = []
        if coords_lib:
            for loc in loc_sorted:
                c = get_loc_coords(loc, coords_lib)
                if c:
                    _coords.append(c)

        qty_sum = sum(int(r["商品数"]) for r in lines if r.get("商品数") is not None)
        vol_sum = sum(float(r["商品体积"]) for r in lines if r.get("商品体积") is not None)
        pay_times = sorted({str(r["支付时间"]) for r in lines if r.get("支付时间") is not None})
        size, cnt = box_of(vol_sum)

        # 品批列表：商品编码&商品批号 组合，去重后用顿号隔开
        pinpi_set = set()
        for r in lines:
            code = r.get("商品编码")
            batch = r.get("商品批号")
            if code is not None and batch is not None:
                pinpi_set.add(f"{code}&{batch}")
        pinpi_list = sorted(pinpi_set)

        orders.append({
            "任务号": task_no,
            "客户编码": cust_code,
            "订单标识": f"{task_no}_{cust_code}",
            "货位区域": "、".join(areas_sorted),
            "货位编码": "、".join(loc_sorted),
            "货位编码坐标": loc_coords_str,
            "区域数量": len(areas_sorted),
            "优先级总和": sum(priority_of(a) for a in areas_sorted),
            "商品数合计": qty_sum,
            "商品体积合计": round(vol_sum, 2),
            "明细行数": len(lines),
            "品批列表": "、".join(pinpi_list),
            "商品编码列表": "、".join(sorted({str(r["商品编码"]) for r in lines if r.get("商品编码") is not None})),
            "订单编号列表": "、".join(sorted({str(r["订单编号"]) for r in lines if r.get("订单编号") is not None})),
            "运单号列表": "、".join(sorted({str(r["运单号"]) for r in lines if r.get("运单号") is not None})),
            "商品批号列表": "、".join(sorted({str(r["商品批号"]) for r in lines if r.get("商品批号") is not None})),
            "支付时间最早": pay_times[0] if pay_times else "",
            "支付时间最晚": pay_times[-1] if pay_times else "",
            "大小框": size,
            "框数": cnt,
            "_areas": areas_sorted,
            "_coords": _coords,  # 内部用：货位坐标列表
            "_pinpi": pinpi_set,  # 内部用：品批集合（用于算法4品批匹配）
        })

    # 按 支付时间最晚 升序 输出
    orders.sort(key=lambda o: o["支付时间最晚"])
    return orders


# ----------------------------------------------------------------------------
# 3. 波次工具（算法2/3/4）
# ----------------------------------------------------------------------------
def wave_label(pay_latest):
    """跨天：每一天的 0:00–8:00 为独立深夜波次；8:00 起每 15 分钟一个日间波次。"""
    dt = datetime.strptime(pay_latest, "%Y-%m-%d %H:%M:%S")
    date = dt.strftime("%Y-%m-%d")
    h = dt.hour
    if 0 <= h < 8:
        return f"W_{date}_深夜(0-8)"
    minutes_from_8 = (h - 8) * 60 + dt.minute
    slot = minutes_from_8 // 15
    return f"W_{date}_DAY_{slot:03d}"


def relative_distance(task_areas, base_areas):
    """算法2：基于区域距离矩阵的相对距离。"""
    total = 0
    for e in task_areas:
        best = min(dist(b, e) for b in base_areas)
        if best == DEFAULT_DIST:
            return DEFAULT_DIST
        total += best
    return total


# ----------------------------------------------------------------------------
# 4. 波次制贪心组车（算法2/3/4 共用框架，仅"基准/邻近"选取方式不同）
# ----------------------------------------------------------------------------
def run_wave_grouping(orders, prefix, base_sort_key, neighbor_sort_key, calc_distance):
    """通用波次制组车：
    - base_sort_key(o): 选基准单的排序键（取 min）
    - neighbor_sort_key(o): 邻近单排序键（o 含 _reldist / _eucdist / _score）
    - calc_distance(o, base): 计算邻近单与基准单的距离函数
    波次划分（跨天、每日独立）、跨波次结转、满车判定（6 组合）、
    每日最末波次不满车下发、超大框单独成车，均共用。
    """
    # 波次分组
    waves = defaultdict(list)
    wdate_of = {}
    for o in orders:
        wl = wave_label(o["支付时间最晚"])
        waves[wl].append(o)
        wdate_of[wl] = o["支付时间最晚"][:10]

    wave_min = {w: min(o["支付时间最晚"] for o in waves[w]) for w in waves}
    wave_order = sorted(waves, key=lambda w: wave_min[w])

    # 每个自然日的最末波次（允许不满车下发）
    date_waves = defaultdict(list)
    for w in wave_order:
        date_waves[wdate_of[w]].append(w)
    lastwave_of_date = {d: max(ws, key=lambda w: wave_min[w]) for d, ws in date_waves.items()}
    is_last = {w: (w == lastwave_of_date[wdate_of[w]]) for w in waves}

    carry = []
    cars = []
    counter = 0
    for w in wave_order:
        pool = carry + waves[w]
        allow_partial = is_last[w]
        while pool:
            base = min(pool, key=base_sort_key)
            # 超车：大框框数>4 单独下发为一车（任意波次）
            if is_oversized(base):
                counter += 1
                cars.append((f"{prefix}-{counter:04d}", [base]))
                bid = base["订单标识"]
                pool = [o for o in pool if o["订单标识"] != bid]
                continue

            btype = base["大小框"]
            comp = [(btype, base["框数"])]
            chosen = [base]
            others = [o for o in pool
                      if o["订单标识"] != base["订单标识"] and o["大小框"] == btype]
            scored = []
            for o in others:
                o2 = dict(o)
                # 计算距离（由 calc_distance 决定具体方式）
                d = calc_distance(o, base)
                o2["_reldist"] = d
                o2["_eucdist"] = d
                o2["_score"] = d + LAMBDA * abs(o["优先级总和"] - base["优先级总和"])
                scored.append(o2)
            scored.sort(key=neighbor_sort_key)

            for o in scored:
                cand = comp + [(o["大小框"], o["框数"])]
                if is_full(cand) or can_grow(cand):
                    chosen.append(o)
                    comp.append((o["大小框"], o["框数"]))
                if is_full(comp):
                    break

            if is_full(comp):
                counter += 1
                cars.append((f"{prefix}-{counter:04d}", chosen))
                ids = {c["订单标识"] for c in chosen}
                pool = [o for o in pool if o["订单标识"] not in ids]
            elif allow_partial:
                counter += 1
                cars.append((f"{prefix}-{counter:04d}", chosen))
                ids = {c["订单标识"] for c in chosen}
                pool = [o for o in pool if o["订单标识"] not in ids]
            else:
                break
        carry = pool
    return cars


# 算法2：基准按 支付时间最晚 最早；邻近按 区域相对距离→区域数量→支付时间最晚
def algo2(orders):
    return run_wave_grouping(
        orders, "算法2",
        base_sort_key=lambda o: (o["支付时间最晚"], o["优先级总和"], o["任务号"], o["客户编码"]),
        neighbor_sort_key=lambda o: (o["_reldist"], o["区域数量"], o["支付时间最晚"], o["任务号"], o["客户编码"]),
        calc_distance=lambda o, base: relative_distance(o["_areas"], base["_areas"]),
    )


# 算法3：基准按 支付时间最晚 最早（与算法2一致）；邻近按 货位坐标欧式距离→区域数量→支付时间最晚
def algo3(orders):
    return run_wave_grouping(
        orders, "算法3",
        base_sort_key=lambda o: (o["支付时间最晚"], o["优先级总和"], o["任务号"], o["客户编码"]),
        neighbor_sort_key=lambda o: (o["_eucdist"], o["区域数量"], o["支付时间最晚"], o["任务号"], o["客户编码"]),
        calc_distance=lambda o, base: euclidean_distance(o["_coords"], base["_coords"]) if o["_coords"] and base["_coords"] else DEFAULT_DIST,
    )


# 算法4：基准按 支付时间最晚 最早；邻近按 两轮扫描（品批优先+距离兜底）
ALGO4_CANDIDATE_LIMIT = 15  # 前15个候选

def algo4(orders):
    """算法4：波次制·品批优先组车。

    选邻近单逻辑（两轮扫描）：
    1. 计算所有同类型候选订单与基准单的欧式距离，升序排序
    2. 取前15个候选
    3. 第一轮：从第1个到第15个，若候选与已选订单有重复品批，且容量允许，则纳入
    4. 第二轮：从第1个到第15个，把第一轮跳过的按距离近的纳入，直到满车
    """
    # 波次分组（与 run_wave_grouping 一致）
    waves = defaultdict(list)
    wdate_of = {}
    for o in orders:
        wl = wave_label(o["支付时间最晚"])
        waves[wl].append(o)
        wdate_of[wl] = o["支付时间最晚"][:10]

    wave_min = {w: min(o["支付时间最晚"] for o in waves[w]) for w in waves}
    wave_order = sorted(waves, key=lambda w: wave_min[w])

    date_waves = defaultdict(list)
    for w in wave_order:
        date_waves[wdate_of[w]].append(w)
    lastwave_of_date = {d: max(ws, key=lambda w: wave_min[w]) for d, ws in date_waves.items()}
    is_last = {w: (w == lastwave_of_date[wdate_of[w]]) for w in waves}

    base_sort_key = lambda o: (o["支付时间最晚"], o["优先级总和"], o["任务号"], o["客户编码"])

    carry = []
    cars = []
    counter = 0
    for w in wave_order:
        pool = carry + waves[w]
        allow_partial = is_last[w]
        while pool:
            base = min(pool, key=base_sort_key)
            # 超车：大框框数>4 单独下发为一车
            if is_oversized(base):
                counter += 1
                cars.append((f"算法4-{counter:04d}", [base]))
                bid = base["订单标识"]
                pool = [o for o in pool if o["订单标识"] != bid]
                continue

            btype = base["大小框"]
            comp = [(btype, base["框数"])]
            chosen = [base]
            # 已选订单的品批集合（用于品批匹配）
            chosen_pinpi = set(base["_pinpi"])

            others = [o for o in pool
                      if o["订单标识"] != base["订单标识"] and o["大小框"] == btype]
            # 计算欧式距离
            scored = []
            for o in others:
                d = euclidean_distance(o["_coords"], base["_coords"]) if o["_coords"] and base["_coords"] else DEFAULT_DIST
                scored.append((o, d))
            # 按欧式距离升序排序
            scored.sort(key=lambda x: (x[1], x[0]["区域数量"], x[0]["支付时间最晚"], x[0]["任务号"], x[0]["客户编码"]))

            # 取前15个候选
            candidates = scored[:ALGO4_CANDIDATE_LIMIT]

            # 已纳入的候选索引
            used_indices = set()

            # 第一轮：品批优先——从第1个到第15个，有重复品批的纳入
            for idx, (o, d) in enumerate(candidates):
                if is_full(comp):
                    break
                # 检查候选与已选订单是否有重复品批
                if o["_pinpi"] & chosen_pinpi:  # 有交集
                    cand = comp + [(o["大小框"], o["框数"])]
                    if is_full(cand) or can_grow(cand):
                        chosen.append(o)
                        comp.append((o["大小框"], o["框数"]))
                        chosen_pinpi |= o["_pinpi"]
                        used_indices.add(idx)

            # 第二轮：距离兜底——从第1个到第15个，把第一轮跳过的按距离近的纳入
            for idx, (o, d) in enumerate(candidates):
                if is_full(comp):
                    break
                if idx in used_indices:
                    continue
                cand = comp + [(o["大小框"], o["框数"])]
                if is_full(cand) or can_grow(cand):
                    chosen.append(o)
                    comp.append((o["大小框"], o["框数"]))
                    chosen_pinpi |= o["_pinpi"]
                    used_indices.add(idx)

            if is_full(comp):
                counter += 1
                cars.append((f"算法4-{counter:04d}", chosen))
                ids = {c["订单标识"] for c in chosen}
                pool = [o for o in pool if o["订单标识"] not in ids]
            elif allow_partial:
                counter += 1
                cars.append((f"算法4-{counter:04d}", chosen))
                ids = {c["订单标识"] for c in chosen}
                pool = [o for o in pool if o["订单标识"] not in ids]
            else:
                break
        carry = pool
    return cars


# ----------------------------------------------------------------------------
# 5. 输出
# ----------------------------------------------------------------------------
def write_orders_csv(orders, path):
    cols = ["任务号", "客户编码", "订单标识", "货位区域", "货位编码", "货位编码坐标", "区域数量",
            "优先级总和", "大小框", "框数", "商品数合计", "商品体积合计", "明细行数",
            "品批列表", "商品编码列表", "订单编号列表", "运单号列表", "商品批号列表",
            "支付时间最早", "支付时间最晚"]
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for o in orders:
            w.writerow(o)


def compute_algo1_carno(orders):
    """算法1 车次号：按任务号升序，每个任务号一个车次号。"""
    tasks = sorted(set(o["任务号"] for o in orders))
    task_to_car = {t: f"算法1-{i + 1:04d}" for i, t in enumerate(tasks)}
    car_of = {}
    for o in orders:
        car_of[(o["任务号"], o["客户编码"])] = task_to_car[o["任务号"]]
    return car_of, len(tasks)


def write_algo1_xlsx(src_xlsx, path, route_order):
    """算法1：原始商品明细数据，按任务号分组后组内按货位路顺排序。"""
    wb = openpyxl.load_workbook(src_xlsx, data_only=True)
    ws = wb["Sheet1"] if "Sheet1" in wb.sheetnames else wb[wb.sheetnames[0]]
    rows_gen = ws.iter_rows(values_only=True)
    header = list(next(rows_gen))

    # 拣货货位列索引
    loc_idx = header.index("拣货货位")
    # 任务号列索引
    task_idx = header.index("任务号")

    # 按任务号分组
    groups = defaultdict(list)
    for r in rows_gen:
        rec = dict(zip(header, r))
        task_no = rec.get("任务号")
        groups[task_no].append(list(r))

    # 组内按货位路顺排序
    max_route = len(route_order) + 1
    for task_no in groups:
        groups[task_no].sort(key=lambda row: route_order.get(str(row[loc_idx]).strip(), max_route) if row[loc_idx] is not None else max_route)

    # 写出
    out_wb = openpyxl.Workbook()
    out_ws = out_wb.active
    out_ws.title = "Sheet1"
    out_ws.append(header)
    kept = 0
    for task_no in sorted(groups.keys(), key=str):
        for row in groups[task_no]:
            out_ws.append(row)
            kept += 1
    out_wb.save(path)
    return kept


def write_algo_result_xlsx(src_xlsx, cars, path, route_order):
    """以原商品明细为基底，删除原「任务号」列，将车次号改名为「任务号」放第一列。
    按任务号（车次号）分组后组内按货位路顺排序。

    最终字段顺序：任务号、拣货货位、订单编号、客户编码、商品编码、商品批号、
    商品数、商品规格、长、宽、高、单位体积_mm3、商品体积、支付时间、
    任务生成时间、拣货时间、出库时间、运单号
    """
    car_of = {}
    for label, chosen in cars:
        for c in chosen:
            car_of[(c["任务号"], c["客户编码"])] = label
    dispatched = set(car_of)

    wb = openpyxl.load_workbook(src_xlsx, data_only=True)
    ws = wb["Sheet1"] if "Sheet1" in wb.sheetnames else wb[wb.sheetnames[0]]
    rows_gen = ws.iter_rows(values_only=True)
    header = list(next(rows_gen))

    # 原始列中「任务号」和「拣货货位」的索引
    task_idx = header.index("任务号")
    loc_idx = header.index("拣货货位")
    # 新列顺序：删除原「任务号」，在首位插入「任务号」（车次号）
    new_header = ["任务号"] + [h for h in header if h != "任务号"]

    # 收集所有行，标记车次号
    all_rows = []
    for r in rows_gen:
        rec = dict(zip(header, r))
        key = (rec.get("任务号"), rec.get("客户编码"))
        label = car_of.get(key)
        if label is None:
            continue
        # 构建新行：车次号作为第一列，其余列去掉原「任务号」
        new_row = [label] + [v for i, v in enumerate(r) if i != task_idx]
        all_rows.append(new_row)

    # 按任务号（车次号）分组
    groups = defaultdict(list)
    for row in all_rows:
        groups[row[0]].append(row)  # row[0] = 车次号（任务号）

    # 组内按货位路顺排序
    # 新行中拣货货位在第1列（原task_idx=0被删除，loc_idx位置不变除非loc_idx<task_idx）
    # 新行结构：[车次号] + [原列中除任务号外的列]
    # 原loc_idx位置在新行中：如果loc_idx < task_idx，则仍是loc_idx；否则是loc_idx（因为task_idx被删了但loc_idx在后面）
    # 实际上：新行 = [车次号] + [原col0, ..., 原col(task_idx-1), 原col(task_idx+1), ...]
    # 所以新行中拣货货位的索引 = loc_idx + (1 if loc_idx < task_idx else 0) ... 不对
    # 更简单：新行 = [车次号, 拣货货位, 订单编号, ...] — 拣货货位在header中的位置
    new_loc_idx = new_header.index("拣货货位")

    max_route = len(route_order) + 1
    for car_label in groups:
        groups[car_label].sort(key=lambda row: route_order.get(str(row[new_loc_idx]).strip(), max_route) if row[new_loc_idx] is not None else max_route)

    # 写出：按车次号排序
    out_wb = openpyxl.Workbook()
    out_ws = out_wb.active
    out_ws.title = "Sheet1"
    out_ws.append(new_header)
    kept = 0
    for car_label in sorted(groups.keys()):
        for row in groups[car_label]:
            out_ws.append(row)
            kept += 1
    out_wb.save(path)
    return kept, len(dispatched)


def summarize_cars(cars, orders):
    """对一组车次做统计。"""
    total_orders = len(orders)
    n_cars = len(cars)
    n_full = sum(1 for _, ch in cars if not is_oversized(ch[0]) and is_full([(o["大小框"], o["框数"]) for o in ch]))
    n_partial = sum(1 for _, ch in cars if not is_full([(o["大小框"], o["框数"]) for o in ch]) and not is_oversized(ch[0]))
    n_over = sum(1 for _, ch in cars if is_oversized(ch[0]))
    covered = sum(len(ch) for _, ch in cars)
    small_cars = sum(1 for _, ch in cars if all(o["大小框"] == "小框" for o in ch))
    large_cars = sum(1 for _, ch in cars if all(o["大小框"] == "大框" for o in ch))
    area_sum = 0
    for _, ch in cars:
        seen = set()
        for o in ch:
            for a in o["_areas"]:
                if a not in seen:
                    seen.add(a)
        area_sum += len(seen)
    return {
        "cars": n_cars, "covered": covered, "total_orders": total_orders,
        "coverage": covered / total_orders if total_orders else 0,
        "full": n_full, "partial": n_partial, "over": n_over,
        "small_cars": small_cars, "large_cars": large_cars,
        "avg_areas": area_sum / n_cars if n_cars else 0,
    }


# ----------------------------------------------------------------------------
# 6. 主流程
# ----------------------------------------------------------------------------
def run(detail_xlsx, coords_xlsx, route_xlsx=None, out_dir=None, log=print):
    """Web 可调用主流程：数据处理 + 算法1/2/3/4 组车。

    参数：
      detail_xlsx  商品明细底数文件路径（文件名不限，字段须符合规范 18 列）
      coords_xlsx  货位坐标库 coords_library.xlsx 路径
      route_xlsx   货位路顺文件路径（可选；None 时组内保持原始行顺序）
      out_dir      输出目录（默认脚本同级目录）
      log          日志回调（默认 print）
    返回：stats dict（算法2/3/4 各车次统计）
    """
    here = os.path.dirname(os.path.abspath(__file__))
    out = out_dir or here
    inp = detail_xlsx

    # 加载坐标库
    coords_lib = load_coords_library(coords_xlsx)
    log(f"[坐标库] 加载 {os.path.basename(coords_xlsx)}，编码数 = {len(coords_lib)}")

    # 加载货位路顺（可选）
    if route_xlsx and os.path.exists(route_xlsx):
        route_order = load_route_order(route_xlsx)
        log(f"[路顺] 加载 {os.path.basename(route_xlsx)}，货位数 = {len(route_order)}")
    else:
        route_order = {}
        log("[路顺] 未提供货位路顺文件，组车结果组内保持原始行顺序")

    _, data = load_product_details(inp)
    log(f"[读取] 商品明细行数 = {len(data)}")
    orders = aggregate_orders(data, coords_lib)
    write_orders_csv(orders, os.path.join(out, "订单明细数据.csv"))

    from collections import Counter as _C
    log(f"[聚合] 订单明细记录数 = {len(orders)}（按支付时间最晚升序，含大小框/框数/货位编码坐标）")
    log("  大小框分布: " + str(dict(_C(o["大小框"] for o in orders))))
    # 坐标映射统计
    no_coords = sum(1 for o in orders if not o["_coords"])
    log(f"  无坐标订单数(所有货位均映射失败): {no_coords}")

    # 算法1：原始商品明细数据，按任务号分组后组内按货位路顺排序
    write_algo1_xlsx(inp, os.path.join(out, "算法1-组车结果.xlsx"), route_order)
    log("[算法1] 原始商品明细数据（按任务号内货位路顺排序）")

    # 算法2/3/4
    algos = {"算法2": algo2, "算法3": algo3, "算法4": algo4}
    stats = {}
    for name, fn in algos.items():
        cars = fn(orders)
        s = summarize_cars(cars, orders)
        stats[name] = s
        kept, _ = write_algo_result_xlsx(inp, cars, os.path.join(out, f"{name}-组车结果.xlsx"), route_order)
        log(f"[{name}] 车次={s['cars']}（满车{s['full']}/不满车{s['partial']}/超车{s['over']}）"
            f" 覆盖={s['covered']}/{s['total_orders']}（{s['coverage']*100:.1f}%）"
            f" 小框车{s['small_cars']}/大框车{s['large_cars']} 均区={s['avg_areas']:.2f}"
            f" 下发行={kept}")

    log("\n[对比] 算法2/3/4 汇总:")
    for name in algos:
        s = stats[name]
        log(f"  {name}: 车次={s['cars']} 覆盖={s['covered']}({s['coverage']*100:.1f}%) "
            f"满车={s['full']} 不满车={s['partial']} 超车={s['over']} 均区={s['avg_areas']:.2f}")

    return stats


def main():
    """CLI 入口：默认读取脚本同级 data/ 目录下的输入文件"""
    here = os.path.dirname(os.path.abspath(__file__))
    data_dir = os.path.join(here, "data")
    inp = os.path.join(data_dir, "detail.xlsx")
    coords_path = os.path.join(data_dir, "coords_library.xlsx")
    route_path = os.path.join(data_dir, "长春货位路顺.xlsx")
    if not os.path.exists(route_path):
        route_path = None
    run(inp, coords_path, route_path, out_dir=data_dir)


if __name__ == "__main__":
    main()
