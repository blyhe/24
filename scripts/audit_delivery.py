#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""交付完整性审计：检查输出目录是否满足案例协议与"别人能打开、能改、能复跑"的要求。

用法
  python audit_delivery.py --out-dir /app/output [--case /input/case.json] [--report audit.json]
检查项
  1. result.json 存在、是对象、含 case_id（与 case.json 一致）
  2. 若给出 case.json，则 output_contract 的每个字段名都必须出现在 result.json 中
  3. 至少一个可编辑源文件（.svg）：可解析、根元素是 svg、带图层分组
  4. 真实导出件：至少一个 PNG（校验文件头）与一个 PDF（校验 %PDF 头）
  5. result.json 引用的每个文件路径都能在输出目录内读到
  6. 元素来源清单（evidence.*）与 GITHUB_URL.txt 是否就位
  7. PNG 非空白（可选，需要 Pillow）
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

PATH_KEYS = ("path", "file", "filepath", "src", "source_file", "svg", "png", "pdf", "editable_source",
             "editable", "figure", "preview", "preview_path", "export", "exports", "outputs", "files")
PATH_RE = re.compile(r"^[\w./\-一-鿿]+\.(svg|png|pdf|csv|json|jsonl|md|txt|html)$", re.IGNORECASE)


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def contract_fields(contract):
    if isinstance(contract, dict):
        return list(contract.keys())
    if isinstance(contract, list):
        out = []
        for item in contract:
            if isinstance(item, str):
                out.append(item)
            elif isinstance(item, dict):
                name = item.get("name") or item.get("key") or item.get("field")
                if name:
                    out.append(name)
        return out
    if isinstance(contract, str):
        return [contract]
    return []


def collect_paths(obj, out):
    """从 result.json 里收集看起来像文件路径的字符串。"""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, str) and (str(k).lower() in PATH_KEYS or PATH_RE.match(v)):
                out.append(v)
            else:
                collect_paths(v, out)
    elif isinstance(obj, list):
        for v in obj:
            collect_paths(v, out)
    elif isinstance(obj, str) and PATH_RE.match(obj):
        out.append(obj)


def main(argv=None):
    ap = argparse.ArgumentParser(description="交付完整性审计")
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--case")
    ap.add_argument("--report")
    args = ap.parse_args(argv)

    out_dir = Path(args.out_dir)
    errors, warnings, facts = [], [], {}
    next_actions = []

    if not out_dir.is_dir():
        print(json.dumps({"status": "fail", "errors": [f"输出目录不存在：{out_dir}"]}, ensure_ascii=False, indent=1))
        return 1

    files = [p for p in out_dir.rglob("*") if p.is_file()]
    facts["file_count"] = len(files)
    facts["files"] = sorted(p.relative_to(out_dir).as_posix() for p in files)[:80]

    case = load(args.case) if args.case and Path(args.case).exists() else None
    result_path = out_dir / "result.json"
    result = None
    if not result_path.exists():
        errors.append("缺少 result.json")
        next_actions.append("按案例 output_contract 写出 result.json（可用 pack_result.py 组装）")
    else:
        try:
            result = load(result_path)
        except json.JSONDecodeError as exc:
            errors.append(f"result.json 不是合法 JSON：{exc}")
        if isinstance(result, dict):
            case_id = result.get("case_id")
            if not case_id:
                errors.append("result.json 缺少 case_id")
            elif case and (case.get("case_id") or case.get("id")) and str(case_id) != str(case.get("case_id") or case.get("id")):
                errors.append(f"result.json 的 case_id={case_id} 与 case.json 不一致")
            if case:
                fields = contract_fields(case.get("output_contract") or case.get("contract"))
                missing = [f for f in fields if f not in result]
                if missing:
                    errors.append("result.json 缺少 output_contract 字段：" + "、".join(missing))
                facts["contract_fields"] = fields
        else:
            errors.append("result.json 顶层必须是对象")

    # 可编辑源文件
    svgs = [p for p in files if p.suffix.lower() == ".svg"]
    facts["svg_count"] = len(svgs)
    if not svgs:
        errors.append("缺少可编辑源文件（.svg）")
        next_actions.append("用 apparatus.py compile 或 chart.py compile 生成 figure.svg")
    else:
        for svg in svgs:
            try:
                root = ET.parse(svg).getroot()
            except ET.ParseError as exc:
                errors.append(f"{svg.name} 无法解析：{exc}")
                continue
            if not root.tag.endswith("svg"):
                errors.append(f"{svg.name} 根元素不是 svg")
            layers = [el.get("id") for el in root.iter() if (el.get("id") or "").startswith("layer-")]
            if not layers:
                warnings.append(f"{svg.name} 没有图层分组（layer-*），不利于后续编辑")
            facts.setdefault("svg_layers", {})[svg.name] = layers

    # 真实导出件
    pngs = [p for p in files if p.suffix.lower() == ".png"]
    pdfs = [p for p in files if p.suffix.lower() == ".pdf"]
    facts["png_count"], facts["pdf_count"] = len(pngs), len(pdfs)
    if not pngs:
        errors.append("缺少 PNG 预览")
        next_actions.append("用 render.py 导出真实 PNG")
    else:
        for png in pngs:
            with png.open("rb") as fh:
                if fh.read(8) != b"\x89PNG\r\n\x1a\n":
                    errors.append(f"{png.name} 不是有效 PNG 文件")
    if not pdfs:
        errors.append("缺少 PDF 导出件")
        next_actions.append("用 render.py 导出真实 PDF")
    else:
        for pdf in pdfs:
            with pdf.open("rb") as fh:
                if not fh.read(5).startswith(b"%PDF"):
                    errors.append(f"{pdf.name} 不是有效 PDF 文件")

    if pngs:
        try:
            from PIL import Image, ImageStat
            for png in pngs:
                with Image.open(png) as im:
                    if ImageStat.Stat(im.convert("L")).stddev[0] < 1.0:
                        errors.append(f"{png.name} 几乎为纯色，疑似空白导出")
        except ImportError:
            warnings.append("缺少 Pillow，未做 PNG 空白检查")

    # result.json 引用的路径必须可读
    if isinstance(result, dict):
        refs = []
        collect_paths(result, refs)
        uniq = []
        for r in refs:
            if r and r not in uniq and not r.startswith(("http://", "https://", "/")):
                uniq.append(r)
        missing = [r for r in uniq if not (out_dir / r).exists()]
        facts["referenced_paths"] = uniq
        if missing:
            errors.append("result.json 引用了不存在的文件：" + "、".join(missing[:10]))
            next_actions.append("把被引用的文件补齐到输出目录，或修正 result.json 中的路径")

    # 来源清单与 GitHub 链接
    evidence = [p for p in files if "evidence" in p.name.lower()]
    if not evidence:
        warnings.append("没有元素来源清单（evidence.*），不利于他人复核")
        next_actions.append("用 apparatus.py evidence spec.json --out evidence.csv 生成来源清单")
    if not (out_dir / "GITHUB_URL.txt").exists():
        warnings.append("缺少 GITHUB_URL.txt（本题要求提交根目录放置公开仓库链接）")

    report = {"status": "fail" if errors else "ok", "errors": errors, "warnings": warnings,
              "facts": facts, "next_actions": next_actions}
    if args.report:
        Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
