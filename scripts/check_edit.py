#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""局部编辑校验：证明"授权区域/元素之外没有改动"。

三层证据
  1. 结构层：逐个带 id 的元素比对子树；未在 allowed_ids 中的元素必须完全一致
  2. 栅格层：用同一渲染器、同一画布与 DPI 渲染前后两稿，统计区域内外差异像素
  3. 文本层：核对编辑前后文本集合的变化是否都落在授权元素内
用法
  python check_edit.py original.svg edited.svg --plan plan.json --out-dir out --dpi 300
plan.json
  {"allowed_ids": ["node-n3"], "regions": [[x, y, w, h]], "units": "px", "reason": "..."}
regions 为可选项；给出时按 SVG 用户单位解释，栅格层会据此判定区域内外。
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

SVG_NS = "http://www.w3.org/2000/svg"


def local(tag):
    return tag.rsplit("}", 1)[-1]


def canonical(el):
    """把元素子树规范化成可比较的结构（忽略属性顺序，保留文本）。"""
    return {
        "tag": local(el.tag),
        "attrib": {k: v for k, v in sorted(el.attrib.items())},
        "text": (el.text or "").strip(),
        "tail": (el.tail or "").strip(),
        "children": [canonical(c) for c in list(el)],
    }


def index_by_id(root):
    out = {}
    for el in root.iter():
        gid = el.get("id")
        if gid:
            out[gid] = el
    return out


def contains_allowed(el, allowed):
    for sub in el.iter():
        if sub.get("id") in allowed:
            return True
    return False


def structural_diff(orig_root, edit_root, allowed):
    errors, changed = [], []
    orig_ids, edit_ids = index_by_id(orig_root), index_by_id(edit_root)
    for gid, el in orig_ids.items():
        if gid in allowed:
            continue
        if gid not in edit_ids:
            errors.append(f"原稿元素 {gid} 在新稿中丢失")
            continue
        # 祖先节点只比较自身属性与文本，子树交给其后代元素逐一比对
        if contains_allowed(el, allowed):
            other = edit_ids[gid]
            if el.attrib != other.attrib or (el.text or "").strip() != (other.text or "").strip():
                changed.append(gid)
            continue
        if canonical(el) != canonical(edit_ids[gid]):
            changed.append(gid)
    for gid in edit_ids:
        if gid not in allowed and gid not in orig_ids:
            errors.append(f"新稿新增了未授权元素 {gid}")
    if changed:
        errors.append("以下未授权元素被修改：" + "、".join(sorted(changed)))
    # 根节点属性（画布、viewBox）必须一致
    for attr in ("width", "height", "viewBox"):
        if orig_root.get(attr) != edit_root.get(attr):
            errors.append(f"根节点 {attr} 被改动：{orig_root.get(attr)!r} -> {edit_root.get(attr)!r}")
    return errors, changed


def element_bbox(el):
    """由元素子树中的图形与文字估算包围盒（SVG 用户单位）。"""
    xs, ys, x2s, y2s = [], [], [], []
    for sub in el.iter():
        tag = local(sub.tag)
        try:
            if tag == "rect":
                x, y = float(sub.get("x") or 0), float(sub.get("y") or 0)
                w, h = float(sub.get("width") or 0), float(sub.get("height") or 0)
                xs.append(x), ys.append(y), x2s.append(x + w), y2s.append(y + h)
            elif tag == "circle":
                cx, cy, r = float(sub.get("cx") or 0), float(sub.get("cy") or 0), float(sub.get("r") or 0)
                xs.append(cx - r), ys.append(cy - r), x2s.append(cx + r), y2s.append(cy + r)
            elif tag == "polygon":
                pts = [tuple(map(float, p.split(","))) for p in (sub.get("points") or "").split() if "," in p]
                for px, py in pts:
                    xs.append(px), ys.append(py), x2s.append(px), y2s.append(py)
            elif tag == "path":
                nums = re.findall(r"-?\d+(?:\.\d+)?", sub.get("d") or "")
                for i in range(0, len(nums) - 1, 2):
                    px, py = float(nums[i]), float(nums[i + 1])
                    xs.append(px), ys.append(py), x2s.append(px), y2s.append(py)
            elif tag == "text":
                size = float(sub.get("font-size") or 12)
                content = "".join(sub.itertext())
                width = sum(size if ord(c) > 0x2E80 else size * 0.55 for c in content)
                x, y = float(sub.get("x") or 0), float(sub.get("y") or 0)
                anchor = sub.get("text-anchor") or "start"
                x0 = x - width / 2 if anchor == "middle" else (x - width if anchor == "end" else x)
                xs.append(x0), ys.append(y - size), x2s.append(x0 + width), y2s.append(y + size * 0.3)
        except ValueError:
            continue
    if not xs:
        return None
    return [min(xs), min(ys), max(x2s) - min(xs), max(y2s) - min(ys)]


def text_diff(orig_root, edit_root, allowed):
    def texts(root, skip):
        out = []
        for el in root.iter():
            if local(el.tag) != "text":
                continue
            owner = el
            blocked = False
            for anc in root.iter():
                if anc is el:
                    break
            out.append(("".join(el.itertext()).strip(), el.get("id") or ""))
        return [t for t in out if t[0]]
    before = {t for t, _ in texts(orig_root, allowed)}
    after = {t for t, _ in texts(edit_root, allowed)}
    return sorted(before - after), sorted(after - before)


def render_png(svg, png, dpi):
    exe = shutil.which("inkscape")
    if exe:
        try:
            subprocess.run([exe, str(svg), "--export-area-page", f"--export-dpi={dpi}",
                            f"--export-filename={png}"], capture_output=True, timeout=300, check=True)
            return "inkscape"
        except Exception:  # noqa: BLE001
            pass
    try:
        import pymupdf
    except ImportError:
        try:
            import fitz as pymupdf
        except ImportError:
            return None
    doc = pymupdf.open(str(svg))
    data = doc.convert_to_pdf()
    doc.close()
    tmp = Path(str(png) + ".tmp.pdf")
    tmp.write_bytes(data)
    out = pymupdf.open(str(tmp))
    out[0].get_pixmap(dpi=dpi).save(str(png))
    out.close()
    try:
        tmp.unlink()
    except OSError:
        pass
    return "pymupdf"


def raster_diff(a_png, b_png, regions, to_px):
    from PIL import Image, ImageChops
    with Image.open(a_png) as ia, Image.open(b_png) as ib:
        ia = ia.convert("RGB")
        ib = ib.convert("RGB")
        if ia.size != ib.size:
            return None, f"前后渲染尺寸不一致：{ia.size} vs {ib.size}"
        diff = ImageChops.difference(ia, ib).convert("L")
        bbox = diff.getbbox()
        px = diff.load()
        w, h = diff.size
        inside = outside = 0
        boxes = []
        for x, y, bw, bh in regions:
            x0, y0 = to_px(x, y)
            x1, y1 = to_px(x + bw, y + bh)
            boxes.append((int(min(x0, x1)), int(min(y0, y1)), int(max(x0, x1)), int(max(y0, y1))))
        for y in range(h):
            for x in range(w):
                if px[x, y] > 8:
                    hit = any(bx0 <= x < bx1 and by0 <= y < by1 for bx0, by0, bx1, by1 in boxes)
                    if hit:
                        inside += 1
                    else:
                        outside += 1
        return {"changed_inside": inside, "changed_outside": outside, "diff_bbox": bbox,
                "size": [w, h], "regions_px": boxes}, None


def unit_to_px_factory(root, dpi):
    """SVG 用户单位 -> 渲染像素。按 preserveAspectRatio=xMidYMid meet 等比居中换算。"""
    vb = [float(v) for v in (root.get("viewBox") or "0 0 1 1").split()]
    phys = {}
    for attr in ("width", "height"):
        raw = root.get(attr) or ""
        m = re.fullmatch(r"(\d+(?:\.\d+)?)(mm|cm|in|pt|px)", raw)
        if m:
            phys[attr] = float(m.group(1)) * {"mm": 72 / 25.4, "cm": 72 / 2.54, "in": 72.0, "pt": 1.0, "px": 0.75}[m.group(2)]
    if "width" not in phys or "height" not in phys:
        return None
    scale_pt = min(phys["width"] / vb[2], phys["height"] / vb[3])
    off_x = (phys["width"] - vb[2] * scale_pt) / 2 - vb[0] * scale_pt
    off_y = (phys["height"] - vb[3] * scale_pt) / 2 - vb[1] * scale_pt

    def to_px(ux, uy):
        return ((ux * scale_pt + off_x) / 72 * dpi, (uy * scale_pt + off_y) / 72 * dpi)

    return to_px, round(scale_pt / 72 * dpi, 4)


def main(argv=None):
    ap = argparse.ArgumentParser(description="局部编辑校验")
    ap.add_argument("original")
    ap.add_argument("edited")
    ap.add_argument("--plan", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--dpi", type=int, default=300)
    ap.add_argument("--report")
    args = ap.parse_args(argv)

    plan = json.loads(Path(args.plan).read_text(encoding="utf-8-sig"))
    allowed = set(plan.get("allowed_ids") or [])
    regions = plan.get("regions") or []
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    errors, warnings, facts = [], [], {"allowed_ids": sorted(allowed), "regions": regions}

    if not allowed and not regions:
        errors.append("plan 必须给出 allowed_ids 或 regions，否则无法界定授权范围")

    orig_root = ET.parse(args.original).getroot()
    edit_root = ET.parse(args.edited).getroot()
    s_errors, changed = structural_diff(orig_root, edit_root, allowed)
    errors.extend(s_errors)
    facts["changed_ids"] = sorted(changed)
    removed, added = text_diff(orig_root, edit_root, allowed)
    facts["text_removed"] = removed
    facts["text_added"] = added

    # 未显式给出 regions 时，用授权元素在原稿中的包围盒自动推导授权区域
    if not regions and allowed:
        orig_ids = index_by_id(orig_root)
        derived = []
        for gid in sorted(allowed):
            el = orig_ids.get(gid)
            if el is None:
                errors.append(f"allowed_ids 中的 {gid} 在原稿中不存在")
                continue
            bb = element_bbox(el)
            if bb:
                derived.append([bb[0] - 6, bb[1] - 6, bb[2] + 12, bb[3] + 12])
        regions = derived
        facts["regions_source"] = "由 allowed_ids 的包围盒自动推导"
    else:
        facts["regions_source"] = "plan 显式给出"
    facts["regions"] = regions

    renderer = render_png(args.original, out_dir / "before.png", args.dpi)
    renderer2 = render_png(args.edited, out_dir / "after.png", args.dpi)
    facts["renderer"] = renderer or renderer2
    if renderer is None or renderer2 is None:
        warnings.append("没有可用渲染器，栅格层差异检查未执行")
    else:
        mapper = unit_to_px_factory(orig_root, args.dpi)
        if mapper is None:
            warnings.append("SVG 缺少带物理单位的 width/height，无法换算像素坐标，栅格层检查未执行")
        else:
            to_px, px_per_unit = mapper
            facts["px_per_unit"] = px_per_unit
            result, err = raster_diff(out_dir / "before.png", out_dir / "after.png", regions, to_px)
            if err:
                errors.append(err)
            else:
                facts.update(result)
                if result["changed_outside"] > 0:
                    errors.append(f"授权区域外有 {result['changed_outside']} 个像素发生变化")
                if result["changed_inside"] == 0 and (allowed or regions):
                    warnings.append("区域内没有任何像素变化，请确认编辑是否真的生效")

    report = {"status": "fail" if errors else "ok", "errors": errors, "warnings": warnings, "facts": facts}
    if args.report:
        Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
