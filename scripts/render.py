#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 SVG 导出为真实 PDF/PNG，并记录渲染器、版本、尺寸与字体。

渲染器回退顺序：inkscape -> cairosvg -> PyMuPDF（MuPDF）。
MuPDF 的 SVG 渲染器不支持 marker / stroke-dasharray / clip-path，
因此由 apparatus.py 生成的图稿不使用这些特性；其他来源的 SVG 会被本脚本检测并告警。

用法：
  python render.py figure.svg --out-dir out --dpi 300 --prefix figure
输出：
  out/figure.pdf  out/figure.png  out/render-record.json
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

FORBIDDEN = {
    "marker-end": "MuPDF 不支持 marker 箭头，导出后箭头会丢失",
    "stroke-dasharray": "MuPDF 不支持虚线属性，导出后线型会变成实线",
    "clip-path": "MuPDF 不支持裁剪路径，导出后内容会溢出",
}


def scan_svg(svg_path):
    text = Path(svg_path).read_text(encoding="utf-8", errors="replace")
    return [f"{k}：{v}" for k, v in FORBIDDEN.items() if k in text]


def try_inkscape(svg, pdf, png, dpi):
    exe = shutil.which("inkscape")
    if not exe:
        return None
    try:
        ver = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=60).stdout.strip()
        subprocess.run([exe, str(svg), "--export-area-page", f"--export-dpi={dpi}",
                        f"--export-filename={png}"], capture_output=True, text=True, timeout=300, check=True)
        subprocess.run([exe, str(svg), "--export-area-page", f"--export-filename={pdf}"],
                       capture_output=True, text=True, timeout=300, check=True)
        return {"renderer": "inkscape", "version": ver}
    except Exception as exc:  # noqa: BLE001 - 记录后回退
        return {"renderer": "inkscape", "error": str(exc)}


def try_cairosvg(svg, pdf, png, dpi):
    try:
        import cairosvg
    except ImportError:
        return None
    try:
        cairosvg.svg2pdf(url=str(svg), write_to=str(pdf))
        cairosvg.svg2png(url=str(svg), write_to=str(png), dpi=dpi)
        return {"renderer": "cairosvg", "version": getattr(cairosvg, "__version__", "unknown")}
    except Exception as exc:  # noqa: BLE001
        return {"renderer": "cairosvg", "error": str(exc)}


def try_pymupdf(svg, pdf, png, dpi):
    try:
        import pymupdf
    except ImportError:
        try:
            import fitz as pymupdf
        except ImportError:
            return None
    try:
        doc = pymupdf.open(str(svg))
        data = doc.convert_to_pdf()
        Path(pdf).write_bytes(data)
        out = pymupdf.open(str(pdf))
        page = out[0]
        pix = page.get_pixmap(dpi=dpi)
        pix.save(str(png))
        return {"renderer": "pymupdf", "version": pymupdf.__doc__.strip().splitlines()[0] if pymupdf.__doc__ else "unknown"}
    except Exception as exc:  # noqa: BLE001
        return {"renderer": "pymupdf", "error": str(exc)}


def inspect_outputs(pdf, png, dpi):
    facts = {}
    try:
        import pymupdf
        doc = pymupdf.open(str(pdf))
        page = doc[0]
        facts["pdf_page_pt"] = [round(page.rect.width, 2), round(page.rect.height, 2)]
        facts["pdf_pages"] = doc.page_count
        fonts = []
        for f in page.get_fonts(full=True):
            fonts.append({"name": f[3], "type": f[2], "encoding": f[5], "embedded": f[1] in ("ttf", "otf", "cff")})
        facts["pdf_fonts"] = fonts
        facts["pdf_text_chars"] = len(page.get_text().strip())
        facts["pdf_expected_px"] = [round(page.rect.width / 72 * dpi), round(page.rect.height / 72 * dpi)]
    except Exception as exc:  # noqa: BLE001
        facts["pdf_error"] = str(exc)
    try:
        from PIL import Image
        with Image.open(png) as im:
            facts["png_px"] = list(im.size)
            facts["png_mode"] = im.mode
    except Exception as exc:  # noqa: BLE001
        facts["png_error"] = str(exc)
    return facts


def main(argv=None):
    ap = argparse.ArgumentParser(description="SVG -> PDF/PNG 导出并记录")
    ap.add_argument("svg")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--prefix", default="figure")
    ap.add_argument("--dpi", type=int, default=300)
    ap.add_argument("--prefer", default="auto", choices=["auto", "inkscape", "cairosvg", "pymupdf"])
    args = ap.parse_args(argv)

    svg = Path(args.svg)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    pdf = out_dir / f"{args.prefix}.pdf"
    png = out_dir / f"{args.prefix}.png"
    record = {"svg": str(svg), "dpi": args.dpi, "attempts": [], "warnings": scan_svg(svg)}

    order = [try_inkscape, try_cairosvg, try_pymupdf]
    if args.prefer == "inkscape":
        order = [try_inkscape]
    elif args.prefer == "cairosvg":
        order = [try_cairosvg]
    elif args.prefer == "pymupdf":
        order = [try_pymupdf]

    used = None
    for fn in order:
        res = fn(svg, pdf, png, args.dpi)
        if res is None:
            record["attempts"].append({"renderer": fn.__name__, "skipped": "未安装"})
            continue
        record["attempts"].append(res)
        if "error" not in res and pdf.exists() and png.exists():
            used = res
            break
    if used is None:
        record["status"] = "fail"
        record["error"] = "没有可用渲染器成功导出，请安装 inkscape / cairosvg / PyMuPDF"
        print(json.dumps(record, ensure_ascii=False, indent=1))
        return 1

    record["status"] = "ok"
    record["renderer"] = used["renderer"]
    record["renderer_version"] = used.get("version", "unknown")
    record["pdf"] = str(pdf)
    record["png"] = str(png)
    record.update(inspect_outputs(pdf, png, args.dpi))
    if record.get("png_px") and record.get("pdf_expected_px"):
        if abs(record["png_px"][0] - record["pdf_expected_px"][0]) > 2 or abs(record["png_px"][1] - record["pdf_expected_px"][1]) > 2:
            record["warnings"].append(f"PNG 像素 {record['png_px']} 与按 DPI 推算 {record['pdf_expected_px']} 不一致")
    if record.get("pdf_fonts") and not any(f["embedded"] for f in record["pdf_fonts"]):
        record["warnings"].append("PDF 中未检测到嵌入字体，投稿前请确认字体已嵌入")
    (out_dir / f"{args.prefix}.render-record.json").write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(record, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
