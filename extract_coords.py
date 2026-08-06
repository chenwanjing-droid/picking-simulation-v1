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

# 页面尺寸（横版 A3）
PAGE_WIDTH = 1190.55
PAGE_HEIGHT = 841.89

# 底图渲染 DPI（200 DPI → 3308×2339 像素）
FLOORPLAN_DPI = 200

# 起终点关键词
START_KEYWORD = "单证区"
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
    - "start": 单证区
    - "end":   复核区
    - None:    不是货位编码
    """
    if text == START_KEYWORD:
        return "start"
    if text == END_KEYWORD:
        return "end"

    parts = text.split("-")
    if len(parts) == 4 and parts[-1] in ("奇", "偶") and parts[0][0] in "ABCDEFKPQRST":
        return "shelf"
    if len(parts) == 5 and parts[0][0] in "ABCDEFKPQRST":
        try:
            int(parts[1]); int(parts[2]); int(parts[3]); int(parts[4])
            return "grid"
        except ValueError:
            pass
    return None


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

    # 按类型分类
    shelf_codes = {}   # code -> {x, y}  (去重，取第一个)
    grid_codes = {}    # code -> {x, y}
    start_coord = None
    end_coord = None

    for w in words:
        code_type = classify_code(w["text"])
        if code_type is None:
            continue

        # 不翻转，直接用 PDF 原生坐标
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
        raise ValueError(f"底图中未找到起点「{START_KEYWORD}」或终点「{END_KEYWORD}」文字，"
                         "请确认上传的是正确的仓库规划图 PDF")

    # 构建输出
    coords = {
        "meta": {
            "page_width": PAGE_WIDTH,
            "page_height": PAGE_HEIGHT,
            "shelf_count": len(shelf_codes),
            "grid_count": len(grid_codes),
            "total_count": len(shelf_codes) + len(grid_codes),
            "coord_system": "左上原点（不翻转，PDF原生y）",
        },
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
        code_type = "start" if item["code"] == START_KEYWORD else "end"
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

    coords = {
        "meta": {
            "page_width": PAGE_WIDTH,
            "page_height": PAGE_HEIGHT,
            "shelf_count": len(shelf_codes),
            "grid_count": len(grid_codes),
            "total_count": len(shelf_codes) + len(grid_codes),
            "coord_system": "左上原点（不翻转，PDF原生y）",
        },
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
