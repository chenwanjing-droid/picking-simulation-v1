#!/usr/bin/env python3
"""
从 PDF 规划图提取所有货位坐标（不翻转，直接用 PDF 原生 y）
用法：
  python extract_coords.py [pdf路径] [输出目录]   # 从 PDF 提取 → coords.json + coords_library.xlsx + floorplan.png
  python extract_coords.py export-xlsx            # 从 coords.json → coords_library.xlsx
  python extract_coords.py import-xlsx            # 从 coords_library.xlsx → coords.json

Web 模式下由 app.py 调用 extract_coords_from_pdf(pdf_path, out_dir)，
输出目录默认为本文件同级 data/。
"""

import json
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

# ── 配置 ──────────────────────────────────────────
DATA_DIR = Path(__file__).resolve().parent / "data"
PDF_PATH = DATA_DIR / "规划图.pdf"
COORDS_JSON = DATA_DIR / "coords.json"
COORDS_XLSX = DATA_DIR / "coords_library.xlsx"
FLOORPLAN_PNG = DATA_DIR / "floorplan.png"

# 页面尺寸（自动从 PDF 元数据获取，以下为默认值）
PAGE_WIDTH = 1190.55
PAGE_HEIGHT = 841.89

# 底图渲染 DPI（200 DPI → 3308×2339 像素）
FLOORPLAN_DPI = 200

# 起终点关键词（包含匹配：PDF 中可能是"单证中心"而非"单证区"，"复核区1020㎡"而非"复核区"）
START_KEYWORD = "单证"
END_KEYWORD = "复核区"


def parse_bbox_xml(xml_path: str):
    """从 pdftotext -bbox 的 XML 输出中提取所有 word 及其坐标"""
    tree = ET.parse(xml_path)
    root = tree.getroot()

    words = []
    for elem in root.iter():
        tag = elem.tag.split("}")[-1] if "}" in elem.tag else elem.tag
        if tag == "word":
            text = elem.text.strip() if elem.text else ""
            if not text:
                continue
            xMin = float(elem.get("xMin", 0))
            yMin = float(elem.get("yMin", 0))
            xMax = float(elem.get("xMax", 0))
            yMax = float(elem.get("yMax", 0))
            words.append({
                "text": text,
                "xMin": xMin, "yMin": yMin,
                "xMax": xMax, "yMax": yMax,
            })
    return words


def classify_code(text: str):
    """
    判断文本是否是货位编码，返回类型：
    - "shelf": 4段奇/偶，如 A-01-01-奇
    - "grid":  5段，如 K-01-01-01-09
    - "start": 包含"单证"
    - "end":   包含"复核区"
    - None:    不是货位编码
    """
    if START_KEYWORD in text:
        return "start"
    if END_KEYWORD in text:
        return "end"

    parts = text.split("-")
    if len(parts) == 4 and parts[-1] in ("奇", "偶") and parts[0][0].isalpha() and parts[0][0].isupper():
        return "shelf"
    if len(parts) == 5 and parts[0][0].isalpha() and parts[0][0].isupper():
        try:
            int(parts[1]); int(parts[2]); int(parts[3]); int(parts[4])
            return "grid"
        except ValueError:
            pass
    return None


def detect_page_size(pdf_path: str):
    """从 PDF 元数据自动获取页面尺寸和旋转角度。

    返回 (page_width, page_height, rotation)——旋转后实际显示尺寸。
    """
    result = subprocess.run(["pdfinfo", pdf_path], capture_output=True, text=True)
    width, height, rotation = 0.0, 0.0, 0
    for line in result.stdout.splitlines():
        if line.startswith("Page size:"):
            # 格式: "Page size:       1417.32 x 2004.09 pts"
            parts = line.split(":")[1].strip()
            # "1417.32 x 2004.09 pts (rotated)" 或 "1417.32 x 2004.09 pts"
            m = __import__("re").match(r"([\d.]+)\s*x\s*([\d.]+)", parts)
            if m:
                width = float(m.group(1))
                height = float(m.group(2))
        elif line.startswith("Page rot:"):
            rotation = int(line.split(":")[1].strip())
    # 旋转 90° 或 270° 时宽高互换
    if rotation in (90, 270):
        width, height = height, width
    return width, height, rotation


def detect_aisles(shelf_codes: dict, gap_threshold: float = 30.0):
    """从货位编码的 y 坐标自动提取横向通道位置。

    按 y 坐标聚类编码行，行间间隔即为通道位置。
    返回 [{"id": 1, "y": 932.3, "label": "通道1"}, ...]
    """
    if not shelf_codes:
        return []
    y_positions = sorted(set(pos["y"] for pos in shelf_codes.values()))
    if len(y_positions) < 2:
        return []

    # 聚类：间隔 > gap_threshold 算新行
    clusters = [[y_positions[0]]]
    for y in y_positions[1:]:
        if y - clusters[-1][-1] > gap_threshold:
            clusters.append([y])
        else:
            clusters[-1].append(y)

    # 行间间隔中点即为通道 y 值
    aisles = []
    for i in range(1, len(clusters)):
        y_top = max(clusters[i - 1])
        y_bot = min(clusters[i])
        y_mid = round((y_top + y_bot) / 2, 1)
        aisles.append({"id": i, "y": y_mid, "label": f"通道{i}"})
    return aisles


def render_floorplan(pdf_path: str, out_dir: Path):
    """用 pdftoppm 把 PDF 渲染为 floorplan.png 底图（单页）"""
    prefix = str(out_dir / "floorplan")
    subprocess.run(["pdftoppm", "-r", str(FLOORPLAN_DPI), "-png", "-singlefile",
                    pdf_path, prefix], check=True)
    return out_dir / "floorplan.png"


def extract_coords_from_pdf(pdf_path: str = None, out_dir: str = None):
    """从 PDF 提取坐标，生成 coords.json + coords_library.xlsx + floorplan.png"""
    if pdf_path is None:
        pdf_path = str(PDF_PATH)
    out = Path(out_dir) if out_dir else DATA_DIR
    out.mkdir(parents=True, exist_ok=True)

    coords_json = out / "coords.json"
    bbox_path = str(out / "bbox_output.xml")

    # 先用 pdftotext 生成 bbox XML
    subprocess.run(["pdftotext", "-bbox", pdf_path, bbox_path], check=True)

    words = parse_bbox_xml(bbox_path)

    # 自动检测页面尺寸和旋转（用于设置 SVG viewBox，与底图渲染尺寸一致）
    # 注意：pdftotext -bbox 返回的坐标已是「旋转后（显示）空间」，
    # 与 pdftoppm 渲染出的底图完全一致，因此坐标无需再做旋转变换，直接使用即可。
    page_w, page_h, page_rot = detect_page_size(pdf_path)

    # 按类型分类
    shelf_codes = {}   # code -> {x, y}  (去重，取第一个)
    grid_codes = {}    # code -> {x, y}
    start_coord = None
    end_coord = None

    for w in words:
        code_type = classify_code(w["text"])
        if code_type is None:
            continue

        # 直接使用 pdftotext 坐标（已是旋转后显示空间，与底图对齐）
        x = (w["xMin"] + w["xMax"]) / 2
        y = (w["yMin"] + w["yMax"]) / 2

        if code_type == "start":
            start_coord = {"code": w["text"], "x": round(x, 2), "y": round(y, 2)}
        elif code_type == "end":
            end_coord = {"code": w["text"], "x": round(x, 2), "y": round(y, 2)}
        elif code_type == "shelf":
            if w["text"] not in shelf_codes:
                shelf_codes[w["text"]] = {"x": round(x, 2), "y": round(y, 2)}
        elif code_type == "grid":
            if w["text"] not in grid_codes:
                grid_codes[w["text"]] = {"x": round(x, 2), "y": round(y, 2)}

    if start_coord is None or end_coord is None:
        raise ValueError(f"底图中未找到起点「{START_KEYWORD}」或终点「{END_KEYWORD}」相关文字，"
                         "请确认上传的是正确的仓库规划图 PDF")

    # 自动提取横向通道（基于货位 y 坐标聚类）
    aisles = detect_aisles(shelf_codes)

    # 构建输出
    coords = {
        "meta": {
            "page_width": page_w,
            "page_height": page_h,
            "page_rotation": page_rot,
            "shelf_count": len(shelf_codes),
            "grid_count": len(grid_codes),
            "total_count": len(shelf_codes) + len(grid_codes),
            "coord_system": "左上原点（旋转后坐标，与底图对齐）",
        },
        "aisles": aisles,
        "start": start_coord,
        "end": end_coord,
        "shelf_codes": {k: v for k, v in sorted(shelf_codes.items())},
        "grid_codes": {k: v for k, v in sorted(grid_codes.items())},
    }

    with open(coords_json, "w", encoding="utf-8") as f:
        json.dump(coords, f, ensure_ascii=False, indent=2)

    # 同步导出 coords_library.xlsx + 渲染底图
    export_xlsx(out)
    render_floorplan(pdf_path, out)

    print(f"✅ 坐标提取完成:")
    print(f"   页面旋转: {page_rot}°, 旋转后尺寸: {page_w}×{page_h}")
    print(f"   4段奇/偶编码: {len(shelf_codes)} 个")
    print(f"   5段编码: {len(grid_codes)} 个")
    print(f"   合计: {len(shelf_codes) + len(grid_codes)} 个")
    print(f"   起点: {start_coord}")
    print(f"   终点: {end_coord}")
    print(f"   输出: {coords_json}")

    return coords


def export_xlsx(out_dir=None):
    """从 coords.json 导出 coords_library.xlsx"""
    import openpyxl

    out = Path(out_dir) if out_dir else DATA_DIR
    coords_json = out / "coords.json"
    coords_xlsx = out / "coords_library.xlsx"

    with open(coords_json, "r", encoding="utf-8") as f:
        coords = json.load(f)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "货位坐标"

    # 表头
    headers = ["编码", "类型", "x", "y"]
    ws.append(headers)

    # 起终点
    for item in [coords["start"], coords["end"]]:
        code_type = "start" if START_KEYWORD in item["code"] else "end"
        ws.append([item["code"], code_type, item["x"], item["y"]])

    # 4段编码
    for code, pos in sorted(coords["shelf_codes"].items()):
        ws.append([code, "shelf", pos["x"], pos["y"]])

    # 5段编码
    for code, pos in sorted(coords["grid_codes"].items()):
        ws.append([code, "grid", pos["x"], pos["y"]])

    wb.save(coords_xlsx)
    print(f"✅ 导出 Excel: {coords_xlsx}")


def import_xlsx(out_dir=None):
    """从 coords_library.xlsx 导入 coords.json"""
    import openpyxl

    out = Path(out_dir) if out_dir else DATA_DIR
    coords_xlsx = out / "coords_library.xlsx"
    coords_json = out / "coords.json"

    wb = openpyxl.load_workbook(coords_xlsx)
    ws = wb.active

    shelf_codes = {}
    grid_codes = {}
    start_coord = None
    end_coord = None

    for row in ws.iter_rows(min_row=2, values_only=True):
        code, code_type, x, y = row
        if code_type == "start":
            start_coord = {"code": code, "x": float(x), "y": float(y)}
        elif code_type == "end":
            end_coord = {"code": code, "x": float(x), "y": float(y)}
        elif code_type == "shelf":
            shelf_codes[code] = {"x": float(x), "y": float(y)}
        elif code_type == "grid":
            grid_codes[code] = {"x": float(x), "y": float(y)}

    # 保留已有 coords.json 的页面尺寸/旋转信息（若存在），避免硬编码导致不同仓库错位
    meta = {
        "page_width": PAGE_WIDTH,
        "page_height": PAGE_HEIGHT,
        "page_rotation": 0,
        "shelf_count": len(shelf_codes),
        "grid_count": len(grid_codes),
        "total_count": len(shelf_codes) + len(grid_codes),
        "coord_system": "左上原点（旋转后坐标，与底图对齐）",
    }
    if coords_json.exists():
        try:
            old = json.loads(coords_json.read_text(encoding="utf-8"))
            if old.get("meta"):
                meta.update({k: old["meta"][k] for k in
                             ("page_width", "page_height", "page_rotation")
                             if k in old["meta"]})
        except Exception:
            pass

    coords = {
        "meta": meta,
        "start": start_coord,
        "end": end_coord,
        "shelf_codes": {k: v for k, v in sorted(shelf_codes.items())},
        "grid_codes": {k: v for k, v in sorted(grid_codes.items())},
    }

    with open(coords_json, "w", encoding="utf-8") as f:
        json.dump(coords, f, ensure_ascii=False, indent=2)

    print(f"✅ 从 Excel 导入完成: {coords_json}")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] in ("export-xlsx", "import-xlsx"):
        cmd = sys.argv[1]
        out_dir = sys.argv[2] if len(sys.argv) > 2 else None
        if cmd == "export-xlsx":
            export_xlsx(out_dir)
        else:
            import_xlsx(out_dir)
    else:
        pdf = sys.argv[1] if len(sys.argv) > 1 else None
        out_dir = sys.argv[2] if len(sys.argv) > 2 else None
        extract_coords_from_pdf(pdf, out_dir)
