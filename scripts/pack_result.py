#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按案例的 output_contract 组装并校验 /app/output/result.json。

用法
  python pack_result.py --case /input/case.json --out-dir /app/output --manifest manifest.json
manifest.json（本 Skill 产出的事实汇总）
  {
    "status": "ok | partial | failed",
    "main_result": "一句话说明主结果",
    "artifacts": {"editable_source": "figure.svg", "exports": ["figure.png", "figure.pdf"]},
    "sources": [{"element": "node-feed", "source": "材料第 1 行"}],
    "uncertainty": ["..."],
    "change_records": [{"target": "node-pump", "before": "...", "after": "...", "check": "..."}],
    "extra": {"任意自定义键": "值"}
  }
行为
  * 读取 case.json 的 case_id 与 output_contract，逐字段保留原字段名与类型
  * 能与 manifest 对上的字段自动填充，对不上的字段按原类型留空并列入 unfilled 报告
  * 所有声明的产物路径必须存在于输出目录，否则报错
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

KEY_HINTS = {
    "case_id": ["case_id", "caseid", "id"],
    "status": ["status", "state", "run_status"],
    "main_result": ["main_result", "result", "summary", "answer", "figure", "description"],
    "editable_source": ["editable_source", "source_file", "svg", "editable", "source"],
    "exports": ["exports", "export", "preview", "previews", "png", "pdf", "outputs", "files"],
    "sources": ["sources", "source", "evidence", "provenance", "citations"],
    "uncertainty": ["uncertainty", "uncertainties", "limitations", "risks", "caveats"],
    "change_records": ["change_records", "changes", "change_log", "modifications", "edit_records"],
}


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def contract_fields(contract):
    """把 output_contract 规整成 {字段名: 样例值或类型}。"""
    if isinstance(contract, dict):
        return dict(contract)
    if isinstance(contract, list):
        out = {}
        for item in contract:
            if isinstance(item, str):
                out[item] = None
            elif isinstance(item, dict):
                name = item.get("name") or item.get("key") or item.get("field")
                if name:
                    out[name] = item.get("type") or item.get("example") or item.get("default")
        return out
    if isinstance(contract, str):
        return {contract: None}
    return {}


def guess(name):
    low = str(name).lower()
    for canonical, keys in KEY_HINTS.items():
        if low in keys:
            return canonical
    for canonical, keys in KEY_HINTS.items():
        for k in keys:
            if k in low:
                return canonical
    return None


def type_of(sample, field_name):
    if isinstance(sample, dict) and ("type" in sample or "kind" in sample):
        t = str(sample.get("type") or sample.get("kind")).lower()
        if "str" in t or "text" in t:
            return ""
        if "list" in t or "array" in t:
            return []
        if "dict" in t or "object" in t or "map" in t:
            return {}
        if "bool" in t:
            return False
        if "int" in t or "num" in t or "float" in t:
            return 0
    if isinstance(sample, (str, int, float, bool, list, dict)):
        return type(sample)() if not isinstance(sample, bool) else False
    name = str(field_name).lower()
    if any(k in name for k in ("list", "records", "sources", "exports", "files", "uncertain", "changes", "items")):
        return []
    if any(k in name for k in ("id", "status", "result", "summary", "file", "path", "url", "title", "name")):
        return ""
    return {}


def main(argv=None):
    ap = argparse.ArgumentParser(description="组装并校验 result.json")
    ap.add_argument("--case", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--report")
    args = ap.parse_args(argv)

    case = load(args.case)
    manifest = load(args.manifest)
    out_dir = Path(args.out_dir)
    errors, warnings = [], []
    unfilled = []

    case_id = case.get("case_id") or case.get("id") or manifest.get("case_id")
    if not case_id:
        errors.append("case.json 中找不到 case_id")
    contract = case.get("output_contract") or case.get("contract") or {}
    fields = contract_fields(contract)
    if not fields:
        warnings.append("case.json 没有可解析的 output_contract，将只写通用字段")

    values = {
        "case_id": case_id,
        "status": manifest.get("status", "partial"),
        "main_result": manifest.get("main_result", ""),
        "editable_source": (manifest.get("artifacts") or {}).get("editable_source", ""),
        "exports": (manifest.get("artifacts") or {}).get("exports", []),
        "sources": manifest.get("sources", []),
        "uncertainty": manifest.get("uncertainty", []),
        "change_records": manifest.get("change_records", []),
    }
    extra = manifest.get("extra") or {}

    result = {}
    for name, sample in fields.items():
        canonical = guess(name)
        if canonical and values.get(canonical) not in (None, "", [], {}):
            result[name] = values[canonical]
        elif name in extra:
            result[name] = extra[name]
        else:
            result[name] = type_of(sample, name)
            unfilled.append(name)
    for canonical, value in values.items():
        if canonical not in {guess(n) for n in fields} and value not in (None, "", [], {}):
            result.setdefault(canonical, value)
    for key, value in extra.items():
        result.setdefault(key, value)

    # 产物路径必须真实存在
    declared = []
    src = result.get("editable_source") or values["editable_source"]
    if src:
        declared.append(src)
    declared += list(result.get("exports") or values["exports"] or [])
    missing = []
    for rel in declared:
        if not isinstance(rel, str) or not rel:
            continue
        if not (out_dir / rel).exists():
            missing.append(rel)
    if missing:
        errors.append("result.json 引用了不存在的文件：" + "、".join(missing))

    if unfilled:
        warnings.append("以下 output_contract 字段未能自动填充，请人工确认后补写：" + "、".join(unfilled))
    if result.get("status") not in ("ok", "partial", "failed"):
        warnings.append("status 建议使用 ok / partial / failed")

    result["case_id"] = case_id
    out_path = out_dir / "result.json"
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    report = {"status": "fail" if errors else "ok", "errors": errors, "warnings": warnings,
              "unfilled_fields": unfilled, "declared_files": declared, "result_path": str(out_path)}
    if args.report:
        Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
