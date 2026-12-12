#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""离线自测：用 examples/ 里的自拟示例跑通完整链路，并验证异常输入会被正确拒绝。

本脚本不联网、不调用任何外部服务，也不依赖官方测试集。
用法
  python tests/selfcheck.py [--out-dir DIR] [--dpi 200]
输出
  自测报告 JSON（默认写到临时目录），终端打印每项结果；任一必需项失败则退出码非 0。
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
EXAMPLES = ROOT / "examples"


def run(cmd):
    proc = subprocess.run([sys.executable, *cmd], capture_output=True, text=True)
    return proc.returncode, proc.stdout, proc.stderr


def parse_json(text):
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {}


def expect(name, cond, detail, results):
    results.append({"name": name, "ok": bool(cond), "detail": detail})
    print(("PASS  " if cond else "FAIL  ") + name + ("" if cond else f"  -> {detail}"))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir")
    ap.add_argument("--dpi", type=int, default=200)
    args = ap.parse_args(argv)
    out = Path(args.out_dir) if args.out_dir else Path(tempfile.mkdtemp(prefix="apparatus-selfcheck-"))
    out.mkdir(parents=True, exist_ok=True)
    results = []

    # ---- 1. 装置图 / 流程图 / 技术路线图：编译 + 自检 ----
    for stem in ("example-apparatus", "example-flow", "example-route"):
        spec = EXAMPLES / f"{stem}.json"
        svg = out / f"{stem}.svg"
        code, so, se = run([str(SCRIPTS / "apparatus.py"), "compile", str(spec), "--out", str(svg)])
        info = parse_json(so)
        expect(f"{stem} 编译", code == 0 and svg.exists(), se.strip()[:300], results)
        if code != 0:
            continue
        code, so, se = run([str(SCRIPTS / "apparatus.py"), "check", str(spec), str(svg), "--report", str(out / f"{stem}.check.json")])
        rep = parse_json(so)
        expect(f"{stem} 自检 errors=0", code == 0 and not rep.get("errors"), json.dumps(rep.get("errors"), ensure_ascii=False)[:300], results)
        code, so, se = run([str(SCRIPTS / "apparatus.py"), "evidence", str(spec), "--out", str(out / f"{stem}.evidence.csv")])
        expect(f"{stem} 来源清单", code == 0 and (out / f"{stem}.evidence.csv").exists(), se.strip()[:200], results)

        # ---- 2. 导出 + 真实渲染检查 ----
        code, so, se = run([str(SCRIPTS / "render.py"), str(svg), "--out-dir", str(out), "--prefix", stem, "--dpi", "300"])
        rec = parse_json(so)
        expect(f"{stem} 导出 PDF/PNG", code == 0 and (out / f"{stem}.pdf").exists() and (out / f"{stem}.png").exists(),
               json.dumps(rec.get("error") or rec.get("attempts"), ensure_ascii=False)[:300], results)
        if code == 0:
            code, so, se = run([str(SCRIPTS / "inspect_figure.py"), str(svg), "--pdf", str(out / f"{stem}.pdf"),
                                "--png", str(out / f"{stem}.png"), "--profile", "journal",
                                "--report", str(out / f"{stem}.export-checks.json")])
            rep = parse_json(so)
            expect(f"{stem} 期刊档位渲染检查 errors=0", code == 0 and not rep.get("errors"),
                   json.dumps(rep.get("errors"), ensure_ascii=False)[:300], results)

    # ---- 3. 数据图表：编译 + 逐点回查 ----
    spec = EXAMPLES / "example-chart.json"
    svg = out / "example-chart.svg"
    code, so, se = run([str(SCRIPTS / "chart.py"), "compile", str(spec), "--out", str(svg)])
    expect("example-chart 编译", code == 0 and svg.exists(), se.strip()[:300], results)
    if code == 0:
        code, so, se = run([str(SCRIPTS / "chart.py"), "check", str(spec), str(svg), "--report", str(out / "example-chart.check.json")])
        rep = parse_json(so)
        expect("example-chart 逐点回查", code == 0 and not rep.get("errors"),
               json.dumps(rep.get("errors"), ensure_ascii=False)[:300], results)
        code, so, se = run([str(SCRIPTS / "render.py"), str(svg), "--out-dir", str(out), "--prefix", "example-chart", "--dpi", str(args.dpi)])
        expect("example-chart 导出", code == 0, se.strip()[:200], results)

    # ---- 4. 局部编辑：授权区域外不得有变化 ----
    src = out / "example-apparatus.svg"
    if src.exists():
        edited = out / "example-apparatus.edited.svg"
        tree = ET.parse(src)
        ET.register_namespace("", "http://www.w3.org/2000/svg")
        touched = False
        for el in tree.getroot().iter():
            if el.get("id") == "node-pump":
                for child in el.iter():
                    if child.tag.endswith("text") and (child.text or "").strip() == "恒流泵":
                        child.text = "计量泵"
                        touched = True
        tree.write(edited, encoding="utf-8", xml_declaration=True)
        plan = out / "plan.json"
        plan.write_text(json.dumps({"allowed_ids": ["node-pump"], "regions": [], "units": "px",
                                    "reason": "自测：仅改泵的名称"}, ensure_ascii=False), encoding="utf-8")
        code, so, se = run([str(SCRIPTS / "check_edit.py"), str(src), str(edited), "--plan", str(plan),
                            "--out-dir", str(out / "edit-check"), "--dpi", "150",
                            "--report", str(out / "edit-check" / "report.json")])
        rep = parse_json(so)
        facts = rep.get("facts") or {}
        expect("局部编辑 区域外无变化", code == 0 and facts.get("changed_outside") == 0 and facts.get("changed_inside", 0) > 0,
               json.dumps(rep.get("errors"), ensure_ascii=False)[:300], results)
        expect("局部编辑 文本变化被记录", "恒流泵" in (facts.get("text_removed") or []) and "计量泵" in (facts.get("text_added") or []),
               json.dumps(facts.get("text_removed"), ensure_ascii=False)[:200], results)
    else:
        expect("局部编辑 区域外无变化", False, "缺少 example-apparatus.svg", results)

    # ---- 5. 异常输入必须被拒绝 ----
    base = json.loads((EXAMPLES / "example-flow.json").read_text(encoding="utf-8"))

    def mutated(name, fn, expect_err=True):
        spec = json.loads(json.dumps(base))
        fn(spec)
        path = out / f"bad-{name}.json"
        path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        code, so, se = run([str(SCRIPTS / "apparatus.py"), "compile", str(path), "--out", str(out / f"bad-{name}.svg")])
        rejected = code != 0
        expect(f"异常输入被拒绝：{name}", rejected == expect_err, se.strip()[:300] or "未被拒绝", results)

    def drop_evidence(spec):
        spec["nodes"][0].pop("evidence")

    def break_numbering(spec):
        for n in spec["nodes"]:
            if n.get("step") == 3:
                n["step"] = 9

    def unmark_recycle(spec):
        for e in spec["edges"]:
            if e.get("recycle"):
                e.pop("recycle")

    def same_label_no_tag(spec):
        spec["nodes"][1]["label"] = spec["nodes"][0]["label"]

    def dangling_edge(spec):
        spec["edges"][0]["to"] = "not-exist"

    def missing_not_declared(spec):
        spec["nodes"][0]["evidence"] = "材料未说明"

    mutated("缺来源", drop_evidence, expect_err=False)   # 编译只告警，check 才报错
    mutated("编号不连续", break_numbering, expect_err=False)
    mutated("回路未标记", unmark_recycle)
    mutated("同名部件未区分", same_label_no_tag, expect_err=False)
    mutated("连线端点不存在", dangling_edge)
    mutated("缺失来源未登记", missing_not_declared, expect_err=False)

    # ---- 5b. 告警类问题必须在 check 阶段被报出来 ----
    for name, fn in (("缺来源", drop_evidence), ("编号不连续", break_numbering),
                     ("同名部件未区分", same_label_no_tag), ("缺失来源未登记", missing_not_declared)):
        spec = json.loads(json.dumps(base))
        fn(spec)
        path = out / f"warn-{name}.json"
        path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
        svg = out / f"warn-{name}.svg"
        code, so, se = run([str(SCRIPTS / "apparatus.py"), "compile", str(path), "--out", str(svg)])
        if code != 0:
            expect(f"告警类输入仍可编译：{name}", False, se.strip()[:200], results)
            continue
        code, so, se = run([str(SCRIPTS / "apparatus.py"), "check", str(path), str(svg)])
        rep = parse_json(so)
        expect(f"告警类问题在 check 阶段报错：{name}", code != 0 and bool(rep.get("errors")),
               json.dumps(rep.get("errors"), ensure_ascii=False)[:200], results)

    # ---- 5c. 未知字段只告警，不阻断编译 ----
    spec = json.loads(json.dumps(base))
    spec["nodes"][0]["note"] = "Agent 临时加的说明字段"
    path = out / "extra-field.json"
    path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    code, so, se = run([str(SCRIPTS / "apparatus.py"), "compile", str(path), "--out", str(out / "extra-field.svg")])
    expect("未知字段不阻断编译", code == 0, se.strip()[:200], results)

    # ---- 5d. 新图元（装置形态 + 生物实体）可用 ----
    spec = {
        "schema": "apparatus-spec/1",
        "meta": {"title": "图元扩充自测", "direction": "auto", "canvas": {"width": 180, "height": 140, "unit": "mm"}},
        "nodes": [
            {"id": "t1", "label": "储罐", "kind": "tank", "detail": "500 L", "evidence": "自测 第 1 行"},
            {"id": "p1", "label": "进料泵", "kind": "pump", "detail": "2 mL/min", "evidence": "自测 第 2 行"},
            {"id": "c1", "label": "精馏塔", "kind": "column", "detail": "10 块板", "evidence": "自测 第 3 行"},
            {"id": "h1", "label": "换热器", "kind": "exchanger", "detail": "ΔT 20 ℃", "evidence": "自测 第 4 行"},
            {"id": "s1", "label": "温度探头", "kind": "sensor", "detail": "PT100", "evidence": "自测 第 5 行"},
            {"id": "g1", "label": "受体基因", "kind": "gene", "evidence": "自测 第 6 行"},
            {"id": "pr1", "label": "受体蛋白", "kind": "protein", "evidence": "自测 第 7 行"},
            {"id": "cx", "label": "信号复合物", "kind": "complex", "evidence": "自测 第 8 行"},
            {"id": "m1", "label": "代谢物", "kind": "metabolite", "evidence": "自测 第 9 行"}
        ],
        "edges": [
            {"id": "a1", "from": "t1", "to": "p1", "flow": "material", "evidence": "自测 第 1 行"},
            {"id": "a2", "from": "p1", "to": "c1", "flow": "material", "evidence": "自测 第 2 行"},
            {"id": "a3", "from": "c1", "to": "h1", "flow": "energy", "evidence": "自测 第 3 行"},
            {"id": "a4", "from": "s1", "to": "c1", "flow": "information", "evidence": "自测 第 4 行"},
            {"id": "a5", "from": "g1", "to": "pr1", "flow": "sequence", "evidence": "自测 第 6 行"},
            {"id": "a6", "from": "pr1", "to": "cx", "flow": "association", "evidence": "自测 第 7 行"},
            {"id": "a7", "from": "cx", "to": "m1", "flow": "sequence", "evidence": "自测 第 8 行"}
        ],
        "groups": [{"id": "grp", "label": "细胞质", "members": ["pr1", "cx", "m1"], "evidence": "自测 第 7 行"}]
    }
    path = out / "kinds.json"
    path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    svg = out / "kinds.svg"
    code, so, se = run([str(SCRIPTS / "apparatus.py"), "compile", str(path), "--out", str(svg)])
    info = parse_json(so)
    expect("新图元可编译", code == 0 and info.get("font_ok") is True, se.strip()[:300] or json.dumps(info.get("warnings"), ensure_ascii=False)[:200], results)
    if code == 0:
        code, so, se = run([str(SCRIPTS / "apparatus.py"), "check", str(path), str(svg)])
        rep = parse_json(so)
        expect("新图元自检 errors=0", code == 0 and not rep.get("errors"),
               json.dumps(rep.get("errors"), ensure_ascii=False)[:300], results)

    # ---- 5e. 字号守卫：内容过密时必须报 needs_more_space ----
    dense = {"schema": "apparatus-spec/1",
             "meta": {"title": "密度自测", "direction": "auto",
                      "canvas": {"width": 120, "height": 90, "unit": "mm"}, "min_font_pt": 7},
             "nodes": [{"id": f"n{i}", "label": f"部件{i:02d}", "kind": "unit",
                        "detail": f"{i} ℃", "evidence": f"自测 第 {i} 行"} for i in range(1, 25)],
             "edges": [{"id": f"e{i}", "from": f"n{i}", "to": f"n{i + 1}", "flow": "material",
                        "evidence": f"自测 第 {i} 行"} for i in range(1, 24)]}
    path = out / "dense.json"
    path.write_text(json.dumps(dense, ensure_ascii=False), encoding="utf-8")
    code, so, se = run([str(SCRIPTS / "apparatus.py"), "compile", str(path), "--out", str(out / "dense.svg")])
    info = parse_json(so)
    expect("内容过密时报告字号不足", code == 0 and info.get("font_ok") is False
           and info.get("status") == "needs_more_space",
           json.dumps({"status": info.get("status"), "min_font_pt": info.get("min_font_pt")}, ensure_ascii=False), results)

    # ---- 5f. 交付审计：缺 result.json 必须报错 ----
    audit_dir = out / "audit-empty"
    audit_dir.mkdir(exist_ok=True)
    code, so, se = run([str(SCRIPTS / "audit_delivery.py"), "--out-dir", str(audit_dir)])
    rep = parse_json(so)
    expect("交付审计能发现缺失文件", code != 0 and any("result.json" in e for e in rep.get("errors", [])),
           json.dumps(rep.get("errors"), ensure_ascii=False)[:200], results)

    # ---- 6. 汇总 ----
    failed = [r for r in results if not r["ok"]]
    report = {"status": "fail" if failed else "ok", "total": len(results),
              "failed": len(failed), "results": results, "out_dir": str(out)}
    (out / "selfcheck-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n共 {len(results)} 项，失败 {len(failed)} 项；报告：{out / 'selfcheck-report.json'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
