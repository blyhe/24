#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""数据图表：源数据表 -> 可编辑 SVG，并核对图上每个数值与源表一致。

子命令
  compile  spec.json -> figure.svg（同时写出 mapping.json，逐点记录来源行）
  check    spec.json + figure.svg -> 重新读取源数据，核对图上数值、系列数与坐标域

原则
  * 数值只来自数据文件，不估读、不四舍五入到"看起来合理"
  * 缺失值不补零：用独立图元标出并写入图例
  * 图例、配色与数据点由同一份映射生成，保证图例与图形一致
  * 箭头/虚线不使用 marker、stroke-dasharray、clip-path（MuPDF 渲染器不支持）
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

SCHEMA = "chart-spec/1"
PX_PER_MM = 96.0 / 25.4
SVG_NS = "http://www.w3.org/2000/svg"
FONT = "Noto Sans CJK SC, Source Han Sans SC, Microsoft YaHei, PingFang SC, Droid Sans Fallback, sans-serif"
PALETTE = ["#2a5d9e", "#c0392b", "#1e8449", "#b06a00", "#7d3c98", "#0f6b6b", "#5d6d7e", "#a93226"]
MISSING_COLOR = "#9aa0a6"
TYPES = ("bar", "grouped_bar", "line", "scatter")


class SpecError(ValueError):
    pass


def esc(text):
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;"))


def num(v):
    return f"{v:.2f}".rstrip("0").rstrip(".") if isinstance(v, float) else str(v)


def source_num(raw):
    return str(raw).strip()


def is_missing_point(point, kind):
    return point["y"] is None or (kind == "scatter" and point["x"] is None)


def chart_y_domain(chart, kind, values):
    y_min = chart.get("y_min", min(values))
    y_max = chart.get("y_max", max(values))
    if kind in ("bar", "grouped_bar"):
        y_min, y_max = min(0, y_min), max(0, y_max)
    if y_max <= y_min:
        y_max = y_min + 1
    ticks = nice_ticks(y_min, y_max, 5)
    return y_min, y_max, min(y_min, ticks[0]), max(y_max, ticks[-1])


def char_width(ch, size):
    o = ord(ch)
    if o >= 0x2E80 or 0xFF00 <= o <= 0xFF60 or 0x3000 <= o <= 0x303F:
        return size
    if ch == " ":
        return size * 0.30
    if ch in "iljI.,;:!|'\"()[]{}":
        return size * 0.32
    if ch in "mwMW@%":
        return size * 0.86
    if ch.isdigit():
        return size * 0.56
    if ch.isupper():
        return size * 0.66
    return size * 0.54


def text_width(text, size):
    return sum(char_width(c, size) for c in str(text))


def load_data(path):
    """读取 CSV，返回 (表头, 行字典列表)。空字符串与 NA 记为 None。"""
    with Path(path).open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        rows = list(reader)
        return list(reader.fieldnames or []), rows


def parse_value(raw):
    if raw is None:
        return None
    text = str(raw).strip()
    if text == "" or text.lower() in ("na", "n/a", "nan", "null", "-", "—", "缺失"):
        return None
    try:
        return float(text)
    except ValueError:
        return None


def validate(spec):
    problems = []
    if spec.get("schema") != SCHEMA:
        problems.append(f"schema 必须为 {SCHEMA}")
    meta = spec.get("meta") or {}
    if not str(meta.get("title", "")).strip():
        problems.append("meta.title 不能为空")
    chart = spec.get("chart") or {}
    if chart.get("type") not in TYPES:
        problems.append(f"chart.type 只能是 {TYPES}")
    data = spec.get("data") or {}
    if not str(data.get("file", "")).strip():
        problems.append("data.file 不能为空")
    if not str(spec.get("evidence", "")).strip():
        problems.append("evidence（数据来源）不能为空")
    if chart.get("type") in ("bar", "grouped_bar", "line"):
        if not str(chart.get("x", "")).strip():
            problems.append("chart.x 不能为空")
    if chart.get("type") == "scatter":
        for key in ("x", "y"):
            if not str(chart.get(key, "")).strip():
                problems.append(f"scatter 需要 chart.{key}")
    series = chart.get("y")
    if chart.get("type") in ("bar", "grouped_bar", "line"):
        if not (isinstance(series, list) and series and all(isinstance(s, str) for s in series)):
            problems.append("chart.y 必须是非空列名数组")
    if chart.get("type") == "scatter" and isinstance(series, list) and len(series) > 1:
        problems.append("scatter 只支持单列 y；多系列请分面或改用 line")
    return problems


def category_label(spec, row):
    """分类标签：可选按 group 列前缀，避免不同分组的同名类别混在一起。"""
    chart = spec["chart"]
    base = str(row.get(chart["x"], "")).strip()
    group = chart.get("group")
    if group and str(row.get(group, "")).strip():
        return f'{str(row.get(group)).strip()}·{base}'
    return base


def build_series(spec, rows, header):
    chart = spec["chart"]
    kind = chart["type"]
    series_defs = []
    if kind == "scatter":
        key = chart["y"] if isinstance(chart.get("y"), str) else chart["y"][0]
        series_defs.append({"key": key, "label": (chart.get("series_labels") or {}).get(key, key)})
    else:
        for col in chart["y"]:
            series_defs.append({"key": col, "label": (chart.get("series_labels") or {}).get(col, col)})
    out = []
    for sdef in series_defs:
        if sdef["key"] not in header:
            raise SpecError(f"数据表缺少列 {sdef['key']}（可用列：{header}）")
        points = []
        for idx, row in enumerate(rows):
            if kind == "scatter":
                xv = parse_value(row.get(chart["x"]))
                yv = parse_value(row.get(sdef["key"]))
                points.append({"row": idx + 2, "x": xv, "y": yv, "raw_x": row.get(chart["x"]), "raw_y": row.get(sdef["key"])})
            else:
                yv = parse_value(row.get(sdef["key"]))
                points.append({"row": idx + 2, "x": category_label(spec, row), "y": yv,
                               "raw_x": row.get(chart["x"]), "raw_y": row.get(sdef["key"])})
        out.append({"key": sdef["key"], "label": sdef["label"], "points": points})
    return out


def nice_ticks(lo, hi, count=5):
    if hi <= lo:
        hi = lo + 1
    span = hi - lo
    raw = span / max(1, count)
    mag = 10 ** math.floor(math.log10(raw))
    for step in (1, 2, 2.5, 5, 10):
        if raw <= step * mag:
            break
    step = step * mag
    start = math.floor(lo / step) * step
    ticks = []
    v = start
    while v <= hi + step * 0.5:
        ticks.append(round(v, 10))
        v += step
    return ticks


def compile_chart(spec, data_path):
    header, rows = load_data(data_path)
    series = build_series(spec, rows, header)
    chart = spec["chart"]
    meta = spec.get("meta") or {}
    kind = chart["type"]

    values = [p["y"] for s in series for p in s["points"]
              if p["y"] is not None and (kind != "scatter" or p["x"] is not None)]
    if not values:
        raise SpecError("数据表中没有任何可绘制的数值")
    y_min, y_max, y_lo, y_hi = chart_y_domain(chart, kind, values)
    ticks = nice_ticks(y_min, y_max, 5)

    canvas_w, canvas_h = 760, 520
    left, right, top, bottom = 86, 30, 66, 92
    legend_w = 150
    plot = {"x": left, "y": top, "w": canvas_w - left - right - legend_w, "h": canvas_h - top - bottom}

    def y_to_px(v):
        return plot["y"] + plot["h"] - (v - y_lo) / (y_hi - y_lo) * plot["h"]

    parts = ['<?xml version="1.0" encoding="UTF-8"?>',
             f'<svg xmlns="{SVG_NS}" version="1.1" width="{num(canvas_w / PX_PER_MM)}mm" '
             f'height="{num(canvas_h / PX_PER_MM)}mm" viewBox="0 0 {canvas_w} {canvas_h}">',
             f'<title>{esc(meta["title"])}</title>',
             '<desc>由 chart.py 依据源数据表生成；每个数据点带 data-row/data-value，可逐点回查。</desc>',
             '<g id="layer-background">',
             f'<rect x="0" y="0" width="{canvas_w}" height="{canvas_h}" fill="#ffffff"/>',
             '</g>']

    # 标题与坐标轴
    parts.append('<g id="layer-axes">')
    parts.append(f'<text x="{left}" y="34" font-family="{FONT}" font-size="17" font-weight="bold" fill="#111111">'
                 f'{esc(meta["title"])}</text>')
    if meta.get("subtitle"):
        parts.append(f'<text x="{left}" y="52" font-family="{FONT}" font-size="11" fill="#5f6368">{esc(meta["subtitle"])}</text>')
    for t in ticks:
        y = y_to_px(t)
        parts.append(f'<path d="M{num(plot["x"])} {num(y)}L{num(plot["x"] + plot["w"])} {num(y)}" '
                     f'fill="none" stroke="#e3e6ea" stroke-width="1"/>')
        parts.append(f'<text x="{num(plot["x"] - 8)}" y="{num(y + 4)}" font-family="{FONT}" font-size="11" '
                     f'text-anchor="end" fill="#333333">{esc(num(t))}</text>')
    if kind in ("bar", "grouped_bar") and y_lo <= 0 <= y_hi:
        zero_y = y_to_px(0)
        parts.append(f'<path id="axis-zero" d="M{num(plot["x"])} {num(zero_y)}L{num(plot["x"] + plot["w"])} {num(zero_y)}" '
                     f'fill="none" stroke="#333333" stroke-width="1.4"/>')
    parts.append(f'<path d="M{num(plot["x"])} {num(plot["y"])}L{num(plot["x"])} {num(plot["y"] + plot["h"])}'
                 f'L{num(plot["x"] + plot["w"])} {num(plot["y"] + plot["h"])}" fill="none" stroke="#333333" stroke-width="1.4"/>')
    if meta.get("y_label"):
        parts.append(f'<text x="22" y="{num(plot["y"] + plot["h"] / 2)}" font-family="{FONT}" font-size="12" '
                     f'text-anchor="middle" fill="#333333" transform="rotate(-90 22 {num(plot["y"] + plot["h"] / 2)})">'
                     f'{esc(meta["y_label"])}</text>')
    if meta.get("x_label"):
        parts.append(f'<text x="{num(plot["x"] + plot["w"] / 2)}" y="{num(plot["y"] + plot["h"] + 46)}" '
                     f'font-family="{FONT}" font-size="12" text-anchor="middle" fill="#333333">{esc(meta["x_label"])}</text>')
    parts.append('</g>')

    # 数据层
    parts.append('<g id="layer-data">')
    mapping = []
    if kind in ("bar", "grouped_bar"):
        cats = [p["x"] for p in series[0]["points"]]
        n = max(1, len(cats))
        slot = plot["w"] / n
        bar_w = slot * 0.72 / max(1, len(series))
        for si, s in enumerate(series):
            color = PALETTE[si % len(PALETTE)]
            for ci, p in enumerate(s["points"]):
                cx = plot["x"] + slot * (ci + 0.5) - (slot * 0.72) / 2 + bar_w * si
                mapping.append({"series": s["key"], "label": s["label"], "row": p["row"], "x": p["x"], "y": p["y"]})
                if p["y"] is None:
                    # 缺失值：画固定高度的占位框 + 叉号 + 文字，避免被误读成 0
                    base_y = plot["y"] + plot["h"]
                    ph = min(26.0, plot["h"] * 0.12)
                    parts.append(f'<g id="pt-{esc(s["key"])}-{ci}" data-series="{esc(s["key"])}" data-row="{p["row"]}" '
                                 f'data-value="missing" data-missing="true">')
                    parts.append(f'<rect x="{num(cx)}" y="{num(base_y - ph)}" width="{num(bar_w)}" height="{num(ph)}" '
                                 f'fill="none" stroke="{MISSING_COLOR}" stroke-width="1.4"/>')
                    parts.append(f'<path d="M{num(cx)} {num(base_y - ph)}L{num(cx + bar_w)} {num(base_y)}'
                                 f'M{num(cx)} {num(base_y)}L{num(cx + bar_w)} {num(base_y - ph)}" '
                                 f'fill="none" stroke="{MISSING_COLOR}" stroke-width="1.2"/>')
                    parts.append(f'<text x="{num(cx + bar_w / 2)}" y="{num(base_y - ph - 4)}" font-family="{FONT}" '
                                 f'font-size="9.5" text-anchor="middle" fill="{MISSING_COLOR}">缺失</text>')
                    parts.append('</g>')
                    continue
                value_y = y_to_px(p["y"])
                zero_y = y_to_px(0)
                top_y, bottom_y = min(value_y, zero_y), max(value_y, zero_y)
                h = bottom_y - top_y
                raw_value = source_num(p["raw_y"])
                parts.append(f'<g id="pt-{esc(s["key"])}-{ci}" data-series="{esc(s["key"])}" data-row="{p["row"]}" '
                             f'data-value="{esc(raw_value)}">')
                parts.append(f'<rect x="{num(cx)}" y="{num(top_y)}" width="{num(bar_w)}" height="{num(h)}" '
                             f'fill="{color}" stroke="none"/>')
                if chart.get("value_labels", True):
                    label_y = top_y - 5 if p["y"] >= 0 else bottom_y + 12
                    parts.append(f'<text x="{num(cx + bar_w / 2)}" y="{num(label_y)}" font-family="{FONT}" '
                                 f'font-size="10.5" text-anchor="middle" fill="#333333">{esc(raw_value)}</text>')
                parts.append('</g>')
        for ci, cat in enumerate(cats):
            cx = plot["x"] + slot * (ci + 0.5)
            parts.append(f'<text x="{num(cx)}" y="{num(plot["y"] + plot["h"] + 18)}" font-family="{FONT}" '
                         f'font-size="11" text-anchor="middle" fill="#333333">{esc(cat)}</text>')
    elif kind == "line":
        cats = [p["x"] for p in series[0]["points"]]
        n = max(1, len(cats))
        step = plot["w"] / (n - 1) if n > 1 else 0
        for si, s in enumerate(series):
            color = PALETTE[si % len(PALETTE)]
            segments, current = [], []
            for ci, p in enumerate(s["points"]):
                mapping.append({"series": s["key"], "label": s["label"], "row": p["row"], "x": p["x"], "y": p["y"]})
                px = plot["x"] + step * ci if n > 1 else plot["x"] + plot["w"] / 2
                if p["y"] is None:
                    if current:
                        segments.append(current)
                        current = []
                    parts.append(f'<g id="pt-{esc(s["key"])}-{ci}" data-series="{esc(s["key"])}" data-row="{p["row"]}" '
                                 f'data-value="missing" data-missing="true">')
                    parts.append(f'<path d="M{num(px - 5)} {num(y_to_px(y_lo) - 5)}L{num(px + 5)} {num(y_to_px(y_lo) + 5)}'
                                 f'M{num(px - 5)} {num(y_to_px(y_lo) + 5)}L{num(px + 5)} {num(y_to_px(y_lo) - 5)}" '
                                 f'fill="none" stroke="{MISSING_COLOR}" stroke-width="1.6"/>')
                    parts.append('</g>')
                    continue
                py = y_to_px(p["y"])
                current.append((px, py))
                parts.append(f'<g id="pt-{esc(s["key"])}-{ci}" data-series="{esc(s["key"])}" data-row="{p["row"]}" '
                             f'data-value="{esc(source_num(p["raw_y"]))}">')
                parts.append(f'<circle cx="{num(px)}" cy="{num(py)}" r="4" fill="{color}" stroke="#ffffff" stroke-width="1.2"/>')
                parts.append('</g>')
            if current:
                segments.append(current)
            for seg in segments:
                if len(seg) >= 2:
                    d = "".join(("M" if i == 0 else "L") + f"{num(x)} {num(y)}" for i, (x, y) in enumerate(seg))
                    parts.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="2"/>')
        for ci, cat in enumerate(cats):
            px = plot["x"] + step * ci if n > 1 else plot["x"] + plot["w"] / 2
            parts.append(f'<text x="{num(px)}" y="{num(plot["y"] + plot["h"] + 18)}" font-family="{FONT}" '
                         f'font-size="11" text-anchor="middle" fill="#333333">{esc(cat)}</text>')
    else:  # scatter
        s = series[0]
        xs = [p["x"] for p in s["points"] if p["x"] is not None and p["y"] is not None]
        if not xs:
            raise SpecError("scatter 没有任何可绘制的点")
        x_lo, x_hi = chart.get("x_min", min(xs)), chart.get("x_max", max(xs))
        if x_hi <= x_lo:
            x_hi = x_lo + 1
        for ci, p in enumerate(s["points"]):
            mapping.append({"series": s["key"], "label": s["label"], "row": p["row"], "x": p["x"], "y": p["y"]})
            raw_x = source_num(p["raw_x"]) if p["x"] is not None else "missing"
            if p["x"] is None or p["y"] is None:
                raw_y = source_num(p["raw_y"]) if p["y"] is not None else "missing"
                parts.append(f'<g id="pt-{esc(s["key"])}-{ci}" data-series="{esc(s["key"])}" data-row="{p["row"]}" '
                             f'data-x="{esc(raw_x)}" data-value="{esc(raw_y)}" data-missing="true"/>')
                continue
            px = plot["x"] + (p["x"] - x_lo) / (x_hi - x_lo) * plot["w"]
            py = y_to_px(p["y"])
            parts.append(f'<g id="pt-{esc(s["key"])}-{ci}" data-series="{esc(s["key"])}" data-row="{p["row"]}" '
                         f'data-x="{esc(raw_x)}" data-value="{esc(source_num(p["raw_y"]))}">')
            parts.append(f'<circle cx="{num(px)}" cy="{num(py)}" r="4.5" fill="{PALETTE[0]}" stroke="#ffffff" stroke-width="1.2"/>')
            parts.append('</g>')
        for t in nice_ticks(x_lo, x_hi, 5):
            px = plot["x"] + (t - x_lo) / (x_hi - x_lo) * plot["w"]
            if plot["x"] - 1 <= px <= plot["x"] + plot["w"] + 1:
                parts.append(f'<text x="{num(px)}" y="{num(plot["y"] + plot["h"] + 18)}" font-family="{FONT}" '
                             f'font-size="11" text-anchor="middle" fill="#333333">{esc(num(t))}</text>')
    parts.append('</g>')

    # 图例层
    legend_items = [{"name": s["label"], "color": PALETTE[si % len(PALETTE)]} for si, s in enumerate(series)]
    if any(is_missing_point(p, kind) for s in series for p in s["points"]):
        legend_items.append({"name": "缺失值", "color": MISSING_COLOR, "missing": True})
    parts.append('<g id="layer-legend">')
    lx = plot["x"] + plot["w"] + 22
    ly = plot["y"] + 6
    parts.append(f'<rect x="{num(lx - 10)}" y="{num(ly - 16)}" width="{legend_w - 8}" '
                 f'height="{num(len(legend_items) * 20 + 26)}" fill="#ffffff" stroke="#9aa0a6" stroke-width="1"/>')
    parts.append(f'<text x="{num(lx)}" y="{num(ly)}" font-family="{FONT}" font-size="12" font-weight="bold" fill="#111111">图例</text>')
    for i, item in enumerate(legend_items):
        y = ly + 20 + i * 20
        if item.get("missing"):
            parts.append(f'<rect x="{num(lx)}" y="{num(y - 9)}" width="16" height="10" fill="none" '
                         f'stroke="{MISSING_COLOR}" stroke-width="1.4"/>')
        else:
            parts.append(f'<rect x="{num(lx)}" y="{num(y - 9)}" width="16" height="10" fill="{item["color"]}" stroke="none"/>')
        parts.append(f'<text x="{num(lx + 24)}" y="{num(y)}" font-family="{FONT}" font-size="11.5" fill="#333333">'
                     f'{esc(item["name"])}</text>')
    parts.append('</g>')

    # 来源与注释
    parts.append('<g id="layer-notes">')
    parts.append(f'<text x="{left}" y="{num(canvas_h - 22)}" font-family="{FONT}" font-size="10.5" fill="#5f6368">'
                 f'数据来源：{esc(spec["evidence"])}</text>')
    for i, note in enumerate(meta.get("notes") or []):
        parts.append(f'<text x="{left}" y="{num(canvas_h - 8 - (len(meta.get("notes") or []) - 1 - i) * 14)}" '
                     f'font-family="{FONT}" font-size="10.5" fill="#5f6368">{esc(note)}</text>')
    parts.append('</g>')
    parts.append('</svg>')
    return "\n".join(parts) + "\n", mapping


def check_chart(spec, svg_path, data_path):
    errors, warnings, facts = [], [], {}
    header, rows = load_data(data_path)
    series = build_series(spec, rows, header)
    chart = spec["chart"]
    chart_type = chart["type"]
    root = ET.parse(svg_path).getroot()
    points = [el for el in root.iter() if (el.get("id") or "").startswith("pt-")]
    facts["svg_points"] = len(points)
    expected = []
    for s in series:
        for p in s["points"]:
            expected.append((s["key"], p["row"], p["y"], p))
    facts["expected_points"] = len(expected)
    if len(points) != len(expected):
        errors.append(f"图上数据点 {len(points)} 个，源数据应为 {len(expected)} 个")
    by_row = {}
    for el in points:
        by_row[(el.get("data-series"), el.get("data-row"))] = el
    for key, row, value, point in expected:
        el = by_row.get((key, str(row)))
        if el is None:
            errors.append(f"缺少数据点：系列 {key} 第 {row} 行")
            continue
        raw = el.get("data-value")
        missing = is_missing_point(point, chart_type)
        expected_raw = source_num(point["raw_y"]) if value is not None else "missing"
        if missing:
            if el.get("data-missing") != "true" or raw != expected_raw:
                errors.append(f"系列 {key} 第 {row} 行是缺失值，图上必须保留原值并标为 missing")
        elif raw == "missing":
            errors.append(f"系列 {key} 第 {row} 行有数值 {value}，图上却被画成缺失")
        else:
            try:
                if float(raw) != value or raw != expected_raw:
                    errors.append(f"系列 {key} 第 {row} 行图上数值 {raw} 与源数据 {expected_raw} 不一致")
            except ValueError:
                errors.append(f"系列 {key} 第 {row} 行的 data-value 无法解析：{raw!r}")
        if chart_type == "scatter":
            expected_x = source_num(point["raw_x"]) if point["x"] is not None else "missing"
            if el.get("data-x") != expected_x:
                errors.append(f"系列 {key} 第 {row} 行图上 x 值 {el.get('data-x')} 与源数据 {expected_x} 不一致")
        if chart_type in ("bar", "grouped_bar") and not missing:
            rect = el.find(".//" + f"{{{SVG_NS}}}rect")
            zero_axis = root.find(".//*[@id='axis-zero']")
            if rect is None or zero_axis is None:
                errors.append(f"系列 {key} 第 {row} 行柱体缺少矩形或零轴")
            else:
                try:
                    rect_y, rect_h = float(rect.get("y")), float(rect.get("height"))
                    zero_y = float(re.match(r"M[-+0-9.eE]+ ([-+0-9.eE]+)", zero_axis.get("d")).group(1))
                    if rect_h < 0 or min(abs(rect_y - zero_y), abs(rect_y + rect_h - zero_y)) > 0.02:
                        errors.append(f"系列 {key} 第 {row} 行柱体必须从零轴延伸且高度非负")
                except (TypeError, ValueError, AttributeError):
                    errors.append(f"系列 {key} 第 {row} 行柱体坐标无效")
    # 坐标域必须覆盖全部可绘制数值；柱图域包含零轴。
    values = [p["y"] for s in series for p in s["points"]
              if p["y"] is not None and (chart_type != "scatter" or p["x"] is not None)]
    if values:
        configured_min = chart.get("y_min", min(0, min(values)) if chart_type in ("bar", "grouped_bar") else min(values))
        configured_max = chart.get("y_max", max(0, max(values)) if chart_type in ("bar", "grouped_bar") else max(values))
        y_min, y_max, _, _ = chart_y_domain(chart, chart_type, values)
        if (min(values) < y_min - 1e-9 or max(values) > y_max + 1e-9
                or (chart_type in ("bar", "grouped_bar") and (configured_min > 0 or configured_max < 0))):
            errors.append("坐标域没有覆盖全部数据点，会出现越界或截断")
        facts["y_range"] = [y_min, y_max]
    # 图例必须覆盖全部系列
    legend_text = ""
    for el in root.iter():
        if (el.get("id") or "") == "layer-legend":
            legend_text = " ".join("".join(t.itertext()) for t in el.iter() if t.tag.endswith("text"))
    for s in series:
        if s["label"] not in legend_text:
            errors.append(f"图例缺少系列 {s['label']}")
    if any(is_missing_point(p, chart_type) for s in series for p in s["points"]) and "缺失值" not in legend_text:
        errors.append("存在缺失值但图例没有缺失值条目")
    for el in root.iter():
        if el.get("stroke-dasharray") or el.get("clip-path") or el.tag.endswith("marker"):
            warnings.append("出现 MuPDF 不支持的样式（marker/dasharray/clip-path）")
    return errors, warnings, facts


def main(argv=None):
    ap = argparse.ArgumentParser(description="数据图表编译与核对")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("compile")
    c.add_argument("spec")
    c.add_argument("--out", required=True)
    c.add_argument("--data", help="覆盖 spec.data.file")
    c.add_argument("--mapping")
    k = sub.add_parser("check")
    k.add_argument("spec")
    k.add_argument("svg")
    k.add_argument("--data", help="覆盖 spec.data.file")
    k.add_argument("--report")
    args = ap.parse_args(argv)

    spec = json.loads(Path(args.spec).read_text(encoding="utf-8-sig"))
    problems = validate(spec)
    if problems:
        for p in problems:
            print("规格错误：" + p, file=sys.stderr)
        return 2
    data_path = Path(args.data or (Path(args.spec).parent / spec["data"]["file"]))
    try:
        if args.cmd == "compile":
            svg, mapping = compile_chart(spec, data_path)
            out = Path(args.out)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(svg, encoding="utf-8")
            mpath = Path(args.mapping) if args.mapping else out.with_suffix(".mapping.json")
            mpath.write_text(json.dumps(mapping, ensure_ascii=False, indent=1), encoding="utf-8")
            print(json.dumps({"status": "ok", "svg": str(out), "mapping": str(mpath), "points": len(mapping)},
                             ensure_ascii=False))
            return 0
        errors, warnings, facts = check_chart(spec, args.svg, data_path)
        report = {"status": "fail" if errors else "ok", "errors": errors, "warnings": warnings, "facts": facts}
        if args.report:
            Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=1))
        return 1 if errors else 0
    except SpecError as exc:
        print(f"规格错误：{exc}", file=sys.stderr)
        return 2
    except FileNotFoundError as exc:
        print(f"文件不存在：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
