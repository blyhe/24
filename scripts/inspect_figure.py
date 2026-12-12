#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""对真实导出的 PDF/PNG 做出版前检查（不依赖编译期状态，只看渲染结果）。

检查项
  1. PDF 可打开、页数、页面尺寸与 SVG 声明的物理尺寸一致
  2. 字体清单与嵌入情况；CJK 文本是否由嵌入字体承载
  3. SVG 中的每一条文字都能在 PDF 文本层中提取到（缺字、豆腐块会漏）
  4. 文字包围盒：不越出页面、字号不低于下限、文字之间不重叠
  5. PNG 像素尺寸与按 DPI 推算一致、非空白、背景为白
用法
  python inspect_figure.py figure.svg --pdf figure.pdf --png figure.png --dpi 300 --report checks.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

UNIT_TO_PT = {"mm": 72 / 25.4, "cm": 72 / 2.54, "in": 72.0, "pt": 1.0, "px": 0.75}

# 按目标场景的检查档位：最小字号与建议分辨率。阈值参考常见出版/汇报实践，
# 属于本 Skill 的自检门槛，不代表任何期刊或会议的官方要求。
PROFILES = {
    "journal":      {"min_font_pt": 7.0, "dpi": 300, "note": "期刊论文"},
    "conference":   {"min_font_pt": 7.0, "dpi": 300, "note": "会议论文"},
    "thesis":       {"min_font_pt": 7.0, "dpi": 300, "note": "学位论文"},
    "grant":        {"min_font_pt": 7.5, "dpi": 300, "note": "基金申请"},
    "preprint":     {"min_font_pt": 7.0, "dpi": 300, "note": "预印本"},
    "report":       {"min_font_pt": 8.0, "dpi": 200, "note": "技术报告"},
    "poster":       {"min_font_pt": 10.0, "dpi": 200, "note": "学术海报"},
    "presentation": {"min_font_pt": 11.0, "dpi": 150, "note": "汇报幻灯片"},
    "default":      {"min_font_pt": 7.0, "dpi": 300, "note": "通用"},
}


def local(tag):
    return tag.rsplit("}", 1)[-1]


def svg_texts(svg_path):
    """返回 SVG 中的 (文字, 字号) 列表与声明的物理尺寸。"""
    root = ET.parse(svg_path).getroot()
    texts = []
    for el in root.iter():
        if local(el.tag) == "text":
            content = "".join(el.itertext()).strip()
            if content:
                texts.append((content, float(el.get("font-size") or 12)))
    phys = {}
    for attr in ("width", "height"):
        raw = root.get(attr) or ""
        m = re.fullmatch(r"(\d+(?:\.\d+)?)(mm|cm|in|pt|px)", raw)
        if m:
            phys[attr] = float(m.group(1)) * UNIT_TO_PT[m.group(2)]
    return texts, phys


def norm(text):
    return re.sub(r"\s+", "", text)


def load_pymupdf():
    try:
        import pymupdf
        return pymupdf
    except ImportError:
        try:
            import fitz
            return fitz
        except ImportError:
            return None


def check(svg, pdf, png, dpi, min_font_pt, max_overlap_ratio):
    errors, warnings, facts = [], [], {}
    texts, phys = svg_texts(svg)
    facts["svg_text_count"] = len(texts)
    facts["svg_physical_pt"] = [round(phys.get("width", 0), 2), round(phys.get("height", 0), 2)]

    pymupdf = load_pymupdf()
    if pymupdf is None:
        errors.append("缺少 PyMuPDF，无法做 PDF 文本层检查")
    elif pdf is None or not Path(pdf).exists():
        errors.append("缺少 PDF 导出件")
    else:
        doc = pymupdf.open(str(pdf))
        page = doc[0]
        facts["pdf_pages"] = doc.page_count
        facts["pdf_page_pt"] = [round(page.rect.width, 2), round(page.rect.height, 2)]
        if phys.get("width") and abs(page.rect.width - phys["width"]) > 1.5:
            errors.append(f"PDF 页面宽度 {page.rect.width:.1f}pt 与 SVG 声明 {phys['width']:.1f}pt 不一致")
        if phys.get("height") and abs(page.rect.height - phys["height"]) > 1.5:
            errors.append(f"PDF 页面高度 {page.rect.height:.1f}pt 与 SVG 声明 {phys['height']:.1f}pt 不一致")

        fonts = []
        for f in page.get_fonts(full=True):
            fonts.append({"name": f[3], "type": f[2], "encoding": f[5], "embedded": f[1] in ("ttf", "otf", "cff")})
        facts["pdf_fonts"] = fonts
        if not fonts:
            errors.append("PDF 中没有任何字体记录，文字可能已被转成路径或丢失")
        if fonts and not any(f["embedded"] for f in fonts):
            warnings.append("未检测到嵌入字体；若用于投稿请确认字体已嵌入")

        pdf_text = page.get_text()
        facts["pdf_text_chars"] = len(norm(pdf_text))
        missing = []
        for content, _ in texts:
            if norm(content) and norm(content) not in norm(pdf_text):
                missing.append(content)
        if missing:
            errors.append("以下文字未出现在 PDF 文本层（疑似缺字或豆腐块）：" + "、".join(missing[:8]))

        spans = []
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    content = span.get("text", "")
                    if not content.strip():
                        continue
                    x0, y0, x1, y1 = span["bbox"]
                    spans.append({"text": content, "bbox": [x0, y0, x1, y1], "size": round(span.get("size", 0), 2),
                                  "font": span.get("font", "")})
        facts["pdf_span_count"] = len(spans)
        small = [s for s in spans if s["size"] < min_font_pt]
        if small:
            errors.append(f"存在低于 {min_font_pt}pt 的文字（最小 {min(s['size'] for s in small)}pt）："
                          + "、".join(s["text"][:12] for s in small[:6]))
        out_of_page = [s for s in spans if s["bbox"][0] < -1 or s["bbox"][1] < -1
                       or s["bbox"][2] > page.rect.width + 1 or s["bbox"][3] > page.rect.height + 1]
        if out_of_page:
            errors.append("以下文字越出页面：" + "、".join(s["text"][:12] for s in out_of_page[:6]))
        overlaps = []
        for i in range(len(spans)):
            for j in range(i + 1, len(spans)):
                a, b = spans[i]["bbox"], spans[j]["bbox"]
                iw = min(a[2], b[2]) - max(a[0], b[0])
                ih = min(a[3], b[3]) - max(a[1], b[1])
                if iw > 0 and ih > 0:
                    area = iw * ih
                    base = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
                    if base > 0 and area / base > max_overlap_ratio:
                        overlaps.append((spans[i]["text"][:10], spans[j]["text"][:10], round(area / base, 2)))
        if overlaps:
            errors.append("文字互相重叠：" + "；".join(f"{a}×{b}({r})" for a, b, r in overlaps[:6]))
        facts["pdf_min_font_pt"] = round(min((s["size"] for s in spans), default=0), 2)

    if png is None or not Path(png).exists():
        warnings.append("缺少 PNG 预览")
    else:
        try:
            from PIL import Image, ImageStat
            with Image.open(png) as im:
                facts["png_px"] = list(im.size)
                facts["png_mode"] = im.mode
                if "pdf_page_pt" in facts:
                    expect = [round(facts["pdf_page_pt"][0] / 72 * dpi), round(facts["pdf_page_pt"][1] / 72 * dpi)]
                    facts["png_expected_px"] = expect
                    if abs(im.size[0] - expect[0]) > 3 or abs(im.size[1] - expect[1]) > 3:
                        errors.append(f"PNG 像素 {list(im.size)} 与按 {dpi}dpi 推算 {expect} 不一致")
                stat = ImageStat.Stat(im.convert("L"))
                facts["png_stddev"] = round(stat.stddev[0], 2)
                if stat.stddev[0] < 1.0:
                    errors.append("PNG 几乎为纯色，疑似空白导出")
                if im.convert("RGB").getpixel((0, 0)) != (255, 255, 255):
                    warnings.append("PNG 左上角不是白色背景，投稿前请确认是否需要白底")
        except ImportError:
            warnings.append("缺少 Pillow，无法检查 PNG")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"PNG 检查失败：{exc}")

    return errors, warnings, facts


def main(argv=None):
    ap = argparse.ArgumentParser(description="导出件出版前检查")
    ap.add_argument("svg")
    ap.add_argument("--pdf")
    ap.add_argument("--png")
    ap.add_argument("--dpi", type=int)
    ap.add_argument("--profile", default="default", choices=sorted(PROFILES))
    ap.add_argument("--min-font-pt", type=float)
    ap.add_argument("--max-overlap", type=float, default=0.35)
    ap.add_argument("--report")
    args = ap.parse_args(argv)
    profile = PROFILES[args.profile]
    dpi = args.dpi or profile["dpi"]
    min_font = args.min_font_pt if args.min_font_pt is not None else profile["min_font_pt"]
    errors, warnings, facts = check(args.svg, args.pdf, args.png, dpi, min_font, args.max_overlap)
    facts["profile"] = {"name": args.profile, "note": profile["note"], "min_font_pt": min_font, "dpi": dpi}
    report = {"status": "fail" if errors else "ok", "errors": errors, "warnings": warnings, "facts": facts}
    if args.report:
        Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
