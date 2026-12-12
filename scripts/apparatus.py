#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""实验装置图 / 步骤流程图 / 技术路线图：结构化规格 -> 可编辑分层 SVG，并可独立自检。

子命令
  compile   spec.json -> figure.svg + layout.json（几何侧车，供人工复核）
  check     spec.json + figure.svg -> 自检报告（独立解析 SVG，不依赖编译期状态）
  evidence  spec.json -> 元素来源清单 evidence.csv / evidence.json

只依赖 Python 标准库。所有注释为中文。

渲染器兼容性（重要，已实测）：
  MuPDF/PyMuPDF 的 SVG 渲染器不支持 marker-end、stroke-dasharray、clip-path。
  因此本工具把箭头画成显式多边形，把虚线画成同一条 path 内的多段 M/L 子路径，
  把局部放大画成"重新绘制的放大副本 + 自行裁剪的线段"，保证任何渲染器结果一致。
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict, deque
from pathlib import Path

SCHEMA = "apparatus-spec/1"
PX_PER_MM = 96.0 / 25.4          # 设计稿按 96 dpi 换算物理尺寸
SVG_NS = "http://www.w3.org/2000/svg"
FONT = "Noto Sans CJK SC, Source Han Sans SC, Microsoft YaHei, PingFang SC, Droid Sans Fallback, sans-serif"

# ---- 图元规范：节点类型（形状 + 配色） -------------------------------------
NODE_KINDS = {
    "unit":       {"name": "装置单元", "shape": "roundrect", "fill": "#e8f0fe", "stroke": "#1a4f8a"},
    "instrument": {"name": "仪器", "shape": "roundrect", "fill": "#eaf7ee", "stroke": "#1e7b45"},
    "vessel":     {"name": "容器/反应器", "shape": "rect", "fill": "#fff4e5", "stroke": "#b06a00"},
    "tank":       {"name": "储罐/料仓", "shape": "cylinder", "fill": "#fff4e5", "stroke": "#b06a00"},
    "pump":       {"name": "泵/风机", "shape": "circle", "fill": "#eaf7ee", "stroke": "#1e7b45"},
    "column":     {"name": "塔/柱", "shape": "cylinder", "fill": "#e8f0fe", "stroke": "#1a4f8a"},
    "exchanger":  {"name": "换热器/盘管", "shape": "hexagon", "fill": "#fdeef0", "stroke": "#b0304a"},
    "sensor":     {"name": "传感器/探头", "shape": "circle", "fill": "#eef6ff", "stroke": "#2a5d9e"},
    "material":   {"name": "物料/样品", "shape": "ellipse", "fill": "#fdeef0", "stroke": "#b0304a"},
    "input":      {"name": "输入", "shape": "parallelogram", "fill": "#eef1ff", "stroke": "#334499"},
    "output":     {"name": "输出", "shape": "parallelogram", "fill": "#eef1ff", "stroke": "#334499"},
    "waste":      {"name": "废料/排放", "shape": "ellipse", "fill": "#f2f2f2", "stroke": "#666666", "dashed": True},
    "step":       {"name": "步骤", "shape": "roundrect", "fill": "#f4f0ff", "stroke": "#5b3fa8"},
    "stage":      {"name": "阶段", "shape": "rect", "fill": "#e6f4f4", "stroke": "#0f6b6b"},
    "milestone":  {"name": "里程碑", "shape": "diamond", "fill": "#fff8e1", "stroke": "#a67c00"},
    "decision":   {"name": "判断/终止条件", "shape": "diamond", "fill": "#fff8e1", "stroke": "#a67c00"},
    "data":       {"name": "数据/信息", "shape": "rect", "fill": "#eef6ff", "stroke": "#2a5d9e"},
    "external":   {"name": "外部/环境", "shape": "roundrect", "fill": "#f7f7f7", "stroke": "#777777"},
    "note":       {"name": "注释", "shape": "rect", "fill": "#ffffff", "stroke": "#999999", "dashed": True},
    # 生物来源材料常用的实体类型（figure03 等原始生物学论文）
    "gene":       {"name": "基因", "shape": "roundrect", "fill": "#eaf7ee", "stroke": "#1e7b45"},
    "protein":    {"name": "蛋白", "shape": "ellipse", "fill": "#f4f0ff", "stroke": "#5b3fa8"},
    "complex":    {"name": "复合物", "shape": "hexagon", "fill": "#fff8e1", "stroke": "#a67c00"},
    "metabolite": {"name": "代谢物/小分子", "shape": "ellipse", "fill": "#fff4e5", "stroke": "#b06a00"},
}

# ---- 图元规范：流向类型（颜色 + 线型 + 箭头） ------------------------------
# 颜色取自 Okabe-Ito 色盲友好色板；流向同时用线型与箭头形状区分，不只依赖颜色。
FLOW_KINDS = {
    "material":    {"name": "物料流", "color": "#D55E00", "dash": None, "arrow": "solid"},
    "energy":      {"name": "能量流", "color": "#E69F00", "dash": (10, 5), "arrow": "solid"},
    "information": {"name": "信息流", "color": "#0072B2", "dash": (2, 4), "arrow": "solid"},
    "sequence":    {"name": "步骤顺序", "color": "#333333", "dash": None, "arrow": "solid"},
    "control":     {"name": "控制/调节", "color": "#CC79A7", "dash": None, "arrow": "open"},
    "recycle":     {"name": "回流/循环", "color": "#009E73", "dash": (12, 5), "arrow": "solid"},
    "waste":       {"name": "废料排出", "color": "#7f8c8d", "dash": (3, 4), "arrow": "solid"},
    "dependency":  {"name": "依赖/支撑", "color": "#5d6d7e", "dash": (6, 4), "arrow": "solid"},
    "association": {"name": "结合/关联(无向)", "color": "#888888", "dash": None, "arrow": "none"},
    "inhibit":     {"name": "抑制/阻断", "color": "#8B0000", "dash": None, "arrow": "bar"},
}
DIRECTED = {"material", "energy", "information", "sequence", "control", "recycle", "waste", "dependency", "inhibit"}
SIDES = ("L", "R", "T", "B")

# ---- 版式常量（设计稿单位 px） -------------------------------------------
MARGIN = 24
PAD_X, PAD_Y = 13, 9
LABEL_SIZE, DETAIL_SIZE = 14, 11
LABEL_LH, DETAIL_LH = 18, 15
MAX_TEXT_W = 180
GAP_ADV = 72          # 层级之间的间距（需容纳连线标签）
GAP_CROSS = 22        # 同层之间的间距
BAND_GAP = 46         # 分带之间的间距
# 布局密度：优先用常规密度；放不下时改用紧凑密度，而不是把字号缩到看不清
DENSITY = {
    "normal": {"gap_adv": 72, "gap_cross": 22, "band_gap": 46, "pad_x": 13, "pad_y": 9},
    "compact": {"gap_adv": 54, "gap_cross": 15, "band_gap": 32, "pad_x": 10, "pad_y": 7},
    "tight": {"gap_adv": 44, "gap_cross": 11, "band_gap": 24, "pad_x": 8, "pad_y": 6},
}
MIN_FONT_PT_DEFAULT = 7.0   # 编译时保证的最小字号（最终导出尺寸下的 pt）
CHANNEL = 16          # 贴边通道宽度
ARROW_LEN, ARROW_W = 11.0, 7.0
MIN_W, MIN_H = 72, 40
LEGEND_W = 206
LEGEND_ROW = 19
PORT_GAP = 16
MISSING_TOKENS = ("未说明", "未给出", "缺失", "材料未", "unknown", "n/a", "na")

NODE_FIELDS = {"id", "label", "kind", "detail", "tag", "step", "group", "evidence", "x", "y", "w", "h", "rank", "order"}
EDGE_FIELDS = {"id", "from", "to", "flow", "label", "evidence", "recycle", "from_side", "to_side", "via", "label_pos", "note"}


class SpecError(ValueError):
    """规格不合法。problems 为逐条问题说明。"""

    def __init__(self, problems):
        self.problems = problems if isinstance(problems, list) else [problems]
        super().__init__("；".join(self.problems))


def need(cond, msg):
    if not cond:
        raise SpecError([msg])


# ============================ 文本度量与折行 ================================

def char_width(ch, size):
    """按字符类别估算宽度（保守偏大，宁可多留白也不溢出）。"""
    o = ord(ch)
    if o >= 0x2E80 or 0xFF00 <= o <= 0xFF60 or 0x3000 <= o <= 0x303F:
        return size * 1.0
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
    return sum(char_width(c, size) for c in text)


def wrap_text(text, size, max_w):
    """中英文混排折行：CJK 任意断行，ASCII 优先在空格处断行。"""
    lines = []
    for raw in str(text).split("\n"):
        cur = ""
        for token in re.findall(r"[⺀-鿿＀-￯　-〿]|[^\s⺀-鿿＀-￯　-〿]+|\s+", raw):
            if text_width(cur + token, size) <= max_w or not cur:
                cur += token
            else:
                lines.append(cur.rstrip())
                cur = token.lstrip()
        lines.append(cur.rstrip())
    return [ln for ln in lines] or [""]


# ============================ 几何工具 ======================================

def box_x2(b):
    return b["x"] + b["w"]


def box_y2(b):
    return b["y"] + b["h"]


def boxes_overlap(a, b, pad=0.0):
    return not (box_x2(a) + pad <= b["x"] or box_x2(b) + pad <= a["x"]
                or box_y2(a) + pad <= b["y"] or box_y2(b) + pad <= a["y"])


def overlap_area(a, b):
    """两矩形重叠面积（用于标签兜底时挑重叠最小的位置）。"""
    w = min(box_x2(a), box_x2(b)) - max(a["x"], b["x"])
    h = min(box_y2(a), box_y2(b)) - max(a["y"], b["y"])
    return w * h if w > 0 and h > 0 else 0.0


def box_union(boxes):
    x = min(b["x"] for b in boxes)
    y = min(b["y"] for b in boxes)
    return {"x": x, "y": y, "w": max(box_x2(b) for b in boxes) - x, "h": max(box_y2(b) for b in boxes) - y}


def clip_segment(p, q, box):
    """Liang-Barsky 线段裁剪，返回裁剪后的 (p, q) 或 None。"""
    x0, y0, x1, y1 = p[0], p[1], q[0], q[1]
    dx, dy = x1 - x0, y1 - y0
    t0, t1 = 0.0, 1.0
    for pp, qq in ((-dx, x0 - box["x"]), (dx, box_x2(box) - x0), (-dy, y0 - box["y"]), (dy, box_y2(box) - y0)):
        if abs(pp) < 1e-9:
            if qq < 0:
                return None
            continue
        r = qq / pp
        if pp < 0:
            t0 = max(t0, r)
        else:
            t1 = min(t1, r)
    if t0 > t1:
        return None
    return ((x0 + t0 * dx, y0 + t0 * dy), (x0 + t1 * dx, y0 + t1 * dy))


def seg_hits_box(p, q, box, pad=0.0):
    grown = {"x": box["x"] - pad, "y": box["y"] - pad, "w": box["w"] + 2 * pad, "h": box["h"] + 2 * pad}
    return clip_segment(p, q, grown) is not None


def polyline_length(pts):
    return sum(math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1))


def point_at(pts, t):
    """按弧长比例取点，并返回该点所在线段方向。"""
    total = polyline_length(pts)
    if total <= 0:
        return pts[0], (1.0, 0.0)
    target = max(0.0, min(1.0, t)) * total
    acc = 0.0
    for i in range(len(pts) - 1):
        seg = math.dist(pts[i], pts[i + 1])
        if acc + seg >= target or i == len(pts) - 2:
            k = 0.0 if seg <= 0 else (target - acc) / seg
            d = (pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])
            n = math.hypot(*d) or 1.0
            return (pts[i][0] + d[0] * k, pts[i][1] + d[1] * k), (d[0] / n, d[1] / n)
        acc += seg
    return pts[-1], (1.0, 0.0)


def dedupe(pts, eps=0.5):
    out = [pts[0]]
    for p in pts[1:]:
        if math.dist(p, out[-1]) > eps:
            out.append(p)
    return out


# ============================ 规格校验 ======================================

def validate_spec(spec):
    """结构与语义校验。

    返回 {"errors": [...], "warnings": [...]}：
      errors   结构性错误，编译必须中止（ID 非法、端点不存在、类型不对等）
      warnings 语义/溯源缺陷，编译只告警但仍出图，自检 check 时按错误报告
    这样 Agent 不会因为少写一个出处而拿不到任何图稿。
    """
    problems = []
    soft = []
    if not isinstance(spec, dict):
        return {"errors": ["规格根节点必须是对象"], "warnings": []}
    if spec.get("schema") != SCHEMA:
        problems.append(f"schema 必须为 {SCHEMA}")
    meta = spec.get("meta") or {}
    if not isinstance(meta, dict):
        problems.append("meta 必须是对象")
        meta = {}
    if not str(meta.get("title", "")).strip():
        problems.append("meta.title 不能为空")
    direction = meta.get("direction", "auto")
    if direction not in ("LR", "TB", "auto"):
        problems.append("meta.direction 只能是 LR、TB 或 auto")
    nodes, edges = spec.get("nodes"), spec.get("edges")
    if not isinstance(nodes, list) or not nodes:
        problems.append("nodes 必须是非空数组")
        nodes = []
    if not isinstance(edges, list):
        problems.append("edges 必须是数组")
        edges = []
    groups = spec.get("groups") or []
    insets = spec.get("insets") or []
    missing = spec.get("missing") or []
    if not isinstance(groups, list) or not isinstance(insets, list) or not isinstance(missing, list):
        problems.append("groups / insets / missing 必须是数组")
        groups, insets, missing = [], [], []

    ids = {}
    labels = defaultdict(list)
    for n in nodes:
        if not isinstance(n, dict):
            problems.append("nodes 的每一项必须是对象")
            continue
        i = n.get("id")
        if not isinstance(i, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", i or ""):
            problems.append(f"节点 ID 非法：{i!r}")
            continue
        if i in ids:
            problems.append(f"节点 ID 重复：{i}")
        ids[i] = n
        extra = set(n) - NODE_FIELDS
        if extra:
            soft.append(f"节点 {i} 含不支持字段（已忽略）：{sorted(extra)}")
        if not str(n.get("label", "")).strip():
            problems.append(f"节点 {i} 缺少 label")
        if n.get("kind") not in NODE_KINDS:
            problems.append(f"节点 {i} 的 kind 不在图元规范内：{n.get('kind')!r}")
        if not str(n.get("evidence", "")).strip():
            soft.append(f"节点 {i} 缺少 evidence（来源定位）")
        if "step" in n and not (isinstance(n["step"], int) and not isinstance(n["step"], bool)):
            problems.append(f"节点 {i} 的 step 必须是整数")
        if "rank" in n and not isinstance(n["rank"], int):
            problems.append(f"节点 {i} 的 rank 必须是整数")
        if "order" in n and not isinstance(n["order"], int):
            problems.append(f"节点 {i} 的 order 必须是整数")
        for key in ("x", "y", "w", "h"):
            if key in n and not isinstance(n[key], (int, float)):
                problems.append(f"节点 {i} 的 {key} 必须是数字")
        labels[str(n.get("label", "")).strip()].append(i)
    for label, owners in labels.items():
        if len(owners) > 1 and not all(str(ids[o].get("tag", "")).strip() for o in owners):
            soft.append(f"同名部件 {label!r}（{owners}）必须用 tag 区分同类部件")

    eids = set()
    for e in edges:
        if not isinstance(e, dict):
            problems.append("edges 的每一项必须是对象")
            continue
        i = e.get("id")
        if not isinstance(i, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", i or ""):
            problems.append(f"连线 ID 非法：{i!r}")
            continue
        if i in eids or i in ids:
            problems.append(f"连线 ID 重复或与节点冲突：{i}")
        eids.add(i)
        extra = set(e) - EDGE_FIELDS
        if extra:
            soft.append(f"连线 {i} 含不支持字段（已忽略）：{sorted(extra)}")
        if e.get("from") not in ids or e.get("to") not in ids:
            problems.append(f"连线 {i} 的端点不存在：{e.get('from')} -> {e.get('to')}")
        if e.get("flow") not in FLOW_KINDS:
            problems.append(f"连线 {i} 的 flow 不在图元规范内：{e.get('flow')!r}")
        if not str(e.get("evidence", "")).strip():
            soft.append(f"连线 {i} 缺少 evidence（来源定位）")
        if e.get("recycle") is not None and not isinstance(e.get("recycle"), bool):
            problems.append(f"连线 {i} 的 recycle 必须是布尔值")
        for key in ("from_side", "to_side"):
            if key in e and e[key] not in SIDES:
                problems.append(f"连线 {i} 的 {key} 只能是 L/R/T/B")
        if "via" in e:
            via = e["via"]
            if not (isinstance(via, list) and via and all(isinstance(p, list) and len(p) == 2
                                                         and all(isinstance(v, (int, float)) for v in p) for p in via)):
                problems.append(f"连线 {i} 的 via 必须是 [[x,y],...]")
        if "label_pos" in e and not (isinstance(e["label_pos"], (int, float)) and 0 < e["label_pos"] < 1):
            problems.append(f"连线 {i} 的 label_pos 必须在 (0,1) 内")
        if e.get("flow") == "association" and e.get("recycle"):
            problems.append(f"连线 {i}：无向关联不能标记 recycle")
        if e.get("from") == e.get("to"):
            problems.append(f"连线 {i} 不支持自环")

    gids = set()
    for g in groups:
        if not isinstance(g, dict) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", str(g.get("id", "")) or ""):
            problems.append(f"分组 ID 非法：{g!r}")
            continue
        if g["id"] in gids or g["id"] in ids:
            problems.append(f"分组 ID 重复或与节点冲突：{g['id']}")
        gids.add(g["id"])
        members = g.get("members")
        if not (isinstance(members, list) and members and all(m in ids for m in members)):
            problems.append(f"分组 {g['id']} 的 members 必须是非空节点 ID 数组")
        if not str(g.get("label", "")).strip():
            soft.append(f"分组 {g['id']} 缺少 label")
        if not str(g.get("evidence", "")).strip():
            soft.append(f"分组 {g['id']} 缺少 evidence")
    member_owner = {}
    for g in groups:
        for m in g.get("members") or []:
            if m in member_owner:
                soft.append(f"节点 {m} 同时属于 {member_owner[m]} 和 {g.get('id')}")
            member_owner[m] = g.get("id")
    for n in nodes:
        if isinstance(n, dict) and n.get("group") and n["group"] not in gids:
            soft.append(f"节点 {n.get('id')} 的 group 不存在：{n['group']}")
        if isinstance(n, dict) and n.get("group") and member_owner.get(n.get("id")) != n["group"]:
            soft.append(f"节点 {n.get('id')} 的 group 与分组成员表不一致")

    for z in insets:
        if not isinstance(z, dict) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", str(z.get("id", "")) or ""):
            problems.append(f"放大框 ID 非法：{z!r}")
            continue
        members = z.get("members")
        if not (isinstance(members, list) and members and all(m in ids for m in members)):
            problems.append(f"放大框 {z['id']} 的 members 必须是非空节点 ID 数组")
        if not str(z.get("label", "")).strip():
            soft.append(f"放大框 {z['id']} 缺少 label")
        if not str(z.get("evidence", "")).strip():
            soft.append(f"放大框 {z['id']} 缺少 evidence")
        if "scale" in z and not (isinstance(z["scale"], (int, float)) and 1 <= z["scale"] <= 4):
            problems.append(f"放大框 {z['id']} 的 scale 必须在 1~4 之间")

    for m in missing:
        if not isinstance(m, dict) or not str(m.get("id", "")).strip() or not str(m.get("reason", "")).strip():
            soft.append(f"missing 条目需要 id 与 reason：{m!r}")
    declared = {m.get("id") for m in missing if isinstance(m, dict)}
    for holder in list(ids.values()) + list(edges):
        if not isinstance(holder, dict):
            continue
        ev = str(holder.get("evidence", "")).strip()
        if ev and any(tok in ev.lower() for tok in MISSING_TOKENS) and holder.get("id") not in declared:
            soft.append(f"元素 {holder.get('id')} 的来源标注为缺失，必须写入 missing 列表")

    # 步骤编号：唯一、连续，且沿有向边必须递增（回流边除外）
    steps = {n["id"]: n["step"] for n in nodes if isinstance(n, dict) and isinstance(n.get("step"), int)}
    if steps:
        nums = sorted(steps.values())
        if nums != list(range(1, len(nums) + 1)):
            soft.append(f"步骤编号必须从 1 连续编号，当前为 {nums}")
        if len(set(nums)) != len(nums):
            soft.append("步骤编号重复")
        for e in edges:
            if not isinstance(e, dict) or e.get("recycle") or e.get("flow") == "association":
                continue
            a, b = e.get("from"), e.get("to")
            if a in steps and b in steps and steps[b] <= steps[a]:
                soft.append(f"连线 {e.get('id')}：步骤 {steps[a]}（{a}）指向步骤 {steps[b]}（{b}），编号顺序与流向矛盾")
    return {"errors": problems, "warnings": soft}


def compute_ranks(nodes, edges):
    """Kahn 拓扑分层；回流边与无向关联不参与分层。"""
    ids = [n["id"] for n in nodes]
    indeg = {i: 0 for i in ids}
    adj = defaultdict(list)
    for e in edges:
        if e.get("recycle") or e.get("flow") == "association":
            continue
        adj[e["from"]].append(e["to"])
        indeg[e["to"]] += 1
    rank = {i: 0 for i in ids}
    q = deque(sorted(i for i in ids if indeg[i] == 0))
    seen = 0
    while q:
        a = q.popleft()
        seen += 1
        for b in adj[a]:
            rank[b] = max(rank[b], rank[a] + 1)
            indeg[b] -= 1
            if indeg[b] == 0:
                q.append(b)
    if seen != len(ids):
        raise SpecError(["存在未标记 recycle 的回路：" + "、".join(sorted(i for i in ids if indeg[i]))])
    for n in nodes:
        if isinstance(n.get("rank"), int):
            rank[n["id"]] = n["rank"]
    return rank


# ============================ 布局 ==========================================

def node_lines(node, kind):
    """返回 (标签行, 细节行)。"""
    max_w = MAX_TEXT_W * (0.62 if NODE_KINDS[kind]["shape"] == "diamond" else 1.0)
    return wrap_text(node["label"], LABEL_SIZE, max_w), wrap_text(node.get("detail", ""), DETAIL_SIZE, max_w)


def node_size(node, density="normal"):
    kind = node["kind"]
    shape = NODE_KINDS[kind]["shape"]
    pad_x, pad_y = DENSITY[density]["pad_x"], DENSITY[density]["pad_y"]
    label_lines, detail_lines = node_lines(node, kind)
    tw = max([text_width(l, LABEL_SIZE) for l in label_lines]
             + [text_width(l, DETAIL_SIZE) for l in detail_lines] + [0])
    th = len(label_lines) * LABEL_LH + (len(detail_lines) * DETAIL_LH + (4 if detail_lines else 0))
    left_pad = pad_x + (16 if isinstance(node.get("step"), int) else 0)
    w, h = tw + left_pad + pad_x, th + 2 * pad_y
    if shape == "diamond":
        w, h = tw * 1.75 + 2 * pad_x, th * 1.8 + 2 * pad_y
    elif shape == "ellipse":
        w, h = tw * 1.3 + 2 * pad_x, th * 1.45 + 2 * pad_y
    elif shape == "circle":
        side = max(tw * 1.25 + 2 * pad_x, th * 1.25 + 2 * pad_y)
        w, h = side, side
    elif shape == "cylinder":
        w, h = tw + 2 * pad_x, th + 2 * pad_y + 24
    elif shape == "hexagon":
        w, h = tw * 1.2 + 2 * pad_x, th * 1.3 + 2 * pad_y
    elif shape == "parallelogram":
        w += 20
    if node.get("tag"):
        h += 16
    w = max(w, node.get("w", 0) or 0, MIN_W)
    h = max(h, node.get("h", 0) or 0, MIN_H)
    return round(w, 1), round(h, 1), label_lines, detail_lines


def side_port(box, side, cross):
    if side == "L":
        return (box["x"], cross)
    if side == "R":
        return (box_x2(box), cross)
    if side == "T":
        return (cross, box["y"])
    return (cross, box_y2(box))


def side_center(box, side):
    return side_port(box, side, box["y"] + box["h"] / 2 if side in ("L", "R") else box["x"] + box["w"] / 2)


def side_facing(box, other):
    """返回 box 上朝向 other 的那一侧。"""
    if other["x"] >= box_x2(box) - 1:
        return "R"
    if box_x2(other) <= box["x"] + 1:
        return "L"
    if other["y"] >= box_y2(box) - 1:
        return "B"
    if box_y2(other) <= box["y"] + 1:
        return "T"
    dx = (other["x"] + other["w"] / 2) - (box["x"] + box["w"] / 2)
    dy = (other["y"] + other["h"] / 2) - (box["y"] + box["h"] / 2)
    if abs(dx) >= abs(dy):
        return "R" if dx > 0 else "L"
    return "B" if dy > 0 else "T"


def assign_ports(edges, boxes, direction):
    """同一侧多条连线时按对端位置排序并均匀分布端口，避免接口重叠。返回 (端口坐标, 端口所在侧)。"""
    slots = defaultdict(list)
    side_of = {}
    for e in edges:
        src, dst = boxes[e["from"]], boxes[e["to"]]
        if e.get("recycle"):
            default = "B" if direction == "LR" else "R"
            fs = e.get("from_side") or default
            ts = e.get("to_side") or default
        else:
            fs = e.get("from_side") or side_facing(src, dst)
            ts = e.get("to_side") or side_facing(dst, src)
        side_of[(e["id"], "from")] = fs
        side_of[(e["id"], "to")] = ts
        slots[(e["from"], fs)].append((other_cross(src, fs, dst), e["id"], "from"))
        slots[(e["to"], ts)].append((other_cross(dst, ts, src), e["id"], "to"))
    ports = {}
    for (nid, side), items in slots.items():
        items.sort()
        box = boxes[nid]
        span = box["h"] if side in ("L", "R") else box["w"]
        count = len(items)
        if count == 1:
            cross = box["y"] + box["h"] / 2 if side in ("L", "R") else box["x"] + box["w"] / 2
            ports[(items[0][1], items[0][2])] = side_port(box, side, cross)
            continue
        step = min(PORT_GAP + 6, max(span - 2 * PORT_GAP, PORT_GAP) / (count - 1))
        origin = (box["y"] if side in ("L", "R") else box["x"]) + span / 2
        start = origin - step * (count - 1) / 2
        for idx, (_, eid, role) in enumerate(items):
            ports[(eid, role)] = side_port(box, side, start + idx * step)
    return ports, side_of


def other_cross(box, side, other):
    """对端在交叉轴上的坐标，用于端口排序。"""
    if side in ("L", "R"):
        return other["y"] + other["h"] / 2
    return other["x"] + other["w"] / 2


def normal_of(side):
    return {"L": (-1.0, 0.0), "R": (1.0, 0.0), "T": (0.0, -1.0), "B": (0.0, 1.0)}[side]


def simplify(pts):
    """去掉共线中间点与重复点。"""
    pts = dedupe(pts)
    if len(pts) < 3:
        return pts
    out = [pts[0]]
    for i in range(1, len(pts) - 1):
        a, b, c = out[-1], pts[i], pts[i + 1]
        if (abs(a[0] - b[0]) < 0.5 and abs(b[0] - c[0]) < 0.5) or (abs(a[1] - b[1]) < 0.5 and abs(b[1] - c[1]) < 0.5):
            continue
        out.append(b)
    out.append(pts[-1])
    return out


def manhattanize(pts, obstacles):
    """把斜向段拆成正交段，优先选择不碰到节点的拐点。"""
    out = [pts[0]]
    for q in pts[1:]:
        p = out[-1]
        if abs(p[0] - q[0]) > 0.5 and abs(p[1] - q[1]) > 0.5:
            a, b = (q[0], p[1]), (p[0], q[1])
            hit_a = any(seg_hits_box(p, a, o, pad=2) or seg_hits_box(a, q, o, pad=2) for o in obstacles)
            out.append(b if hit_a else a)
        out.append(q)
    return out


def grid_route(p0, s0, p1, s1, obstacles, step=8, pad=6, bend=10):
    """网格 A* 正交避障走线。返回折线点；找不到通路时返回 None。"""
    import heapq
    n0, n1 = normal_of(s0), normal_of(s1)
    start = (p0[0] + n0[0] * 12, p0[1] + n0[1] * 12)
    goal = (p1[0] + n1[0] * 12, p1[1] + n1[1] * 12)
    xs = [b["x"] for b in obstacles] + [b["x"] + b["w"] for b in obstacles] + [start[0], goal[0]]
    ys = [b["y"] for b in obstacles] + [b["y"] + b["h"] for b in obstacles] + [start[1], goal[1]]
    x0, y0 = min(xs) - 3 * MARGIN, min(ys) - 3 * MARGIN
    nx = max(2, int((max(xs) + 3 * MARGIN - x0) / step) + 1)
    ny = max(2, int((max(ys) + 3 * MARGIN - y0) / step) + 1)
    blocked = [[False] * ny for _ in range(nx)]
    for b in obstacles:
        i_lo = max(0, int(math.floor((b["x"] - pad - x0) / step)))
        i_hi = min(nx - 1, int(math.ceil((b["x"] + b["w"] + pad - x0) / step)))
        j_lo = max(0, int(math.floor((b["y"] - pad - y0) / step)))
        j_hi = min(ny - 1, int(math.ceil((b["y"] + b["h"] + pad - y0) / step)))
        for i in range(i_lo, i_hi + 1):
            cx = x0 + i * step
            if cx < b["x"] - pad or cx > b["x"] + b["w"] + pad:
                continue
            for j in range(j_lo, j_hi + 1):
                cy = y0 + j * step
                if b["y"] - pad <= cy <= b["y"] + b["h"] + pad:
                    blocked[i][j] = True

    def cell(p):
        return (min(nx - 1, max(0, int(round((p[0] - x0) / step)))),
                min(ny - 1, max(0, int(round((p[1] - y0) / step)))))

    def free(i, j):
        return 0 <= i < nx and 0 <= j < ny and not blocked[i][j]

    def nearest_free(ci, cj):
        if free(ci, cj):
            return ci, cj
        for r in range(1, 8):
            for di in range(-r, r + 1):
                for dj in range(-r, r + 1):
                    if free(ci + di, cj + dj):
                        return ci + di, cj + dj
        return None

    s_cell, g_cell = nearest_free(*cell(start)), nearest_free(*cell(goal))
    if s_cell is None or g_cell is None:
        return None
    dirs = [(1, 0), (0, 1), (-1, 0), (0, -1)]
    start_state = (s_cell[0], s_cell[1], -1)
    dist = {start_state: 0}
    prev = {}
    heap = [(abs(s_cell[0] - g_cell[0]) + abs(s_cell[1] - g_cell[1]), 0, start_state)]
    end_state = None
    while heap:
        _, g, state = heapq.heappop(heap)
        i, j, d = state
        if (i, j) == g_cell:
            end_state = state
            break
        if g > dist.get(state, float("inf")):
            continue
        for k, (di, dj) in enumerate(dirs):
            ni, nj = i + di, j + dj
            if not free(ni, nj):
                continue
            ng = g + step + (bend if d != -1 and d != k else 0)
            ns = (ni, nj, k)
            if ng < dist.get(ns, float("inf")):
                dist[ns] = ng
                prev[ns] = state
                heapq.heappush(heap, (ng + abs(ni - g_cell[0]) + abs(nj - g_cell[1]), ng, ns))
    if end_state is None:
        return None
    chain = []
    cur = end_state
    while cur in prev:
        chain.append(cur)
        cur = prev[cur]
    chain.append(start_state)
    chain.reverse()
    pts = [(x0 + i * step, y0 + j * step) for i, j, _ in chain]
    pts[0] = start
    pts[-1] = goal
    pts = manhattanize(pts, obstacles)
    return simplify([p0] + pts + [p1])


def seg_cross(p1, p2, p3, p4, eps=1.0):
    """两线段是否"干净地"相交（不含端点接触与共线重叠）。返回交点或 None。"""
    d1 = (p2[0] - p1[0], p2[1] - p1[1])
    d2 = (p4[0] - p3[0], p4[1] - p3[1])
    denom = d1[0] * d2[1] - d1[1] * d2[0]
    if abs(denom) < 1e-9:
        return None
    t = ((p3[0] - p1[0]) * d2[1] - (p3[1] - p1[1]) * d2[0]) / denom
    u = ((p3[0] - p1[0]) * d1[1] - (p3[1] - p1[1]) * d1[0]) / denom
    if t <= eps / max(1e-6, math.hypot(*d1)) or t >= 1 - eps / max(1e-6, math.hypot(*d1)):
        return None
    if u <= eps / max(1e-6, math.hypot(*d2)) or u >= 1 - eps / max(1e-6, math.hypot(*d2)):
        return None
    return (p1[0] + d1[0] * t, p1[1] + d1[1] * t)


def find_crossings(spec, routes):
    """找出连线之间的交叉点；交叉处由后画的那条线画桥接弧，避免被误读成节点连接。"""
    ids = [e["id"] for e in spec["edges"]]
    crossings = defaultdict(list)
    pairs = []
    for i in range(len(ids)):
        for j in range(i + 1, len(ids)):
            a, b = routes[ids[i]], routes[ids[j]]
            for si in range(len(a) - 1):
                for sj in range(len(b) - 1):
                    pt = seg_cross(a[si], a[si + 1], b[sj], b[sj + 1])
                    if pt is not None:
                        crossings[ids[j]].append({"seg": si, "at": pt})
                        pairs.append((ids[i], ids[j], round(pt[0], 1), round(pt[1], 1)))
    return crossings, pairs


def route_hits(pts, boxes, skip=()):
    """按自检同样的判据（留 1px 余量）判断走线是否穿过无关节点。"""
    hits = []
    for i in range(len(pts) - 1):
        for nid, b in boxes.items():
            if nid in skip:
                continue
            if seg_hits_box(pts[i], pts[i + 1], b, pad=1):
                hits.append(nid)
    return sorted(set(hits))


def build_routes(spec, boxes, ports, sides, direction, warnings):
    """为每条连线生成正交折线。

    优先走网格 A*；拿到路线后用与自检相同的判据复核，若仍穿过节点则加大障碍余量重试，
    全部失败才退回简单走线并告警。
    """
    obstacles = [dict(b) for b in boxes.values()]
    routes = {}
    for e in spec["edges"]:
        p0, p1 = ports[(e["id"], "from")], ports[(e["id"], "to")]
        s0, s1 = sides[(e["id"], "from")], sides[(e["id"], "to")]
        skip = (e["from"], e["to"])
        if e.get("via"):
            pts = [p0] + [tuple(p) for p in e["via"]] + [p1]
        else:
            pts, blockers = None, []
            # 先用常规网格与余量；通道太窄时依次改用更细网格、更小余量
            for step, pad in ((8, 6), (8, 4), (6, 3), (4, 2), (4, 1), (3, 1)):
                cand = grid_route(p0, s0, p1, s1, obstacles, step=step, pad=pad)
                if cand is None:
                    continue
                blockers = route_hits(cand, boxes, skip)
                pts = cand
                if not blockers:
                    break
            if pts is None or blockers:
                pts = fallback_route(p0, p1, obstacles, direction)
                warnings.append(
                    f"连线 {e['id']}（{e['from']}[{s0}] -> {e['to']}[{s1}]）未找到避障通路，已退回简单走线；"
                    f"受阻节点：{blockers or sorted(boxes)}，请调整 rank/order 或用 via 指定通道")
        routes[e["id"]] = simplify(pts)
    return routes


def _pt(adv, a, c):
    return (a, c) if adv == 0 else (c, a)


def fallback_route(p0, p1, obstacles, direction):
    adv = 0 if direction == "LR" else 1
    a0, a1 = p0[adv], p1[adv]
    c0, c1 = p0[1 - adv], p1[1 - adv]
    if abs(a0 - a1) < 1 or abs(c0 - c1) < 1:
        return [p0, p1]
    am = (a0 + a1) / 2
    return [p0, _pt(adv, am, c0), _pt(adv, am, c1), p1]


def compute_layout(spec, direction, band_size, warnings, density="normal"):
    """按给定方向、分带宽度与密度完成一次完整布局。band_size 为每带包含的层数，None 表示不分带。"""
    meta = spec.get("meta") or {}
    nodes, edges = spec["nodes"], spec["edges"]
    cfg = DENSITY[density]
    gap_adv, gap_cross, band_gap = cfg["gap_adv"], cfg["gap_cross"], cfg["band_gap"]
    rank = compute_ranks(nodes, edges)
    boxes = {}
    info = {}
    for n in nodes:
        w, h, label_lines, detail_lines = node_size(n, density)
        info[n["id"]] = {"w": w, "h": h, "label_lines": label_lines, "detail_lines": detail_lines}

    # 同层排序：显式 order 优先，其次按声明顺序，再用重心法减少交叉
    layers = defaultdict(list)
    for idx, n in enumerate(nodes):
        layers[rank[n["id"]]].append(n["id"])
    order_hint = {n["id"]: n.get("order", idx) for idx, n in enumerate(nodes)}
    for r in layers:
        layers[r].sort(key=lambda i: (order_hint[i], i))
    for _ in range(2):
        for r in sorted(layers)[1:]:
            pos = {nid: k for r2 in layers for k, nid in enumerate(layers[r2])}
            bary = {}
            for nid in layers[r]:
                nbrs = [pos[e["from"]] for e in edges if e["to"] == nid and e["from"] in pos and rank[e["from"]] < r]
                nbrs += [pos[e["to"]] for e in edges if e["from"] == nid and e["to"] in pos and rank[e["to"]] < r]
                bary[nid] = sum(nbrs) / len(nbrs) if nbrs else pos[nid]
            layers[r].sort(key=lambda i: (bary[i], order_hint[i], i))

    # 分带：连续若干层排成一行（LR）或一列（TB），带与带沿交叉轴堆叠
    all_ranks = sorted(layers)
    step = band_size or len(all_ranks)
    bands = [all_ranks[i:i + step] for i in range(0, len(all_ranks), step)]
    cross_cursor = MARGIN
    for band in bands:
        adv_cursor = MARGIN
        band_cross = 0.0
        for r in band:
            col = layers[r]
            if direction == "LR":
                col_w = max(info[i]["w"] for i in col)
                cross_total = sum(info[i]["h"] for i in col) + gap_cross * (len(col) - 1)
                c = cross_cursor
                for i in col:
                    n = next(x for x in nodes if x["id"] == i)
                    x = adv_cursor + (col_w - info[i]["w"]) / 2
                    boxes[i] = {"x": round(n.get("x", x), 1), "y": round(n.get("y", c), 1),
                                "w": info[i]["w"], "h": info[i]["h"]}
                    c += info[i]["h"] + gap_cross
                adv_cursor += col_w + gap_adv
            else:
                row_h = max(info[i]["h"] for i in col)
                cross_total = sum(info[i]["w"] for i in col) + gap_cross * (len(col) - 1)
                c = cross_cursor
                for i in col:
                    n = next(x for x in nodes if x["id"] == i)
                    y = adv_cursor + (row_h - info[i]["h"]) / 2
                    boxes[i] = {"x": round(n.get("x", c), 1), "y": round(n.get("y", y), 1),
                                "w": info[i]["w"], "h": info[i]["h"]}
                    c += info[i]["w"] + gap_cross
                adv_cursor += row_h + gap_adv
            band_cross = max(band_cross, cross_total)
        cross_cursor += band_cross + band_gap

    ports, sides = assign_ports(edges, boxes, direction)
    routes = build_routes(spec, boxes, ports, sides, direction, warnings)
    crossings, crossing_pairs = find_crossings(spec, routes)
    if crossing_pairs:
        warnings.append(f"存在 {len(crossing_pairs)} 处连线交叉（已画桥接弧）："
                        + "、".join(f"{a}×{b}" for a, b, _, _ in crossing_pairs[:6]))

    # 分组：外框或色条
    groups = resolve_groups(spec, boxes, warnings)

    # 连线标签：优先放在线段中点（带白底），避开节点、其他标签，尽量不遮挡其他连线
    labels = {}
    occupied = [dict(b) for b in boxes.values()]
    other_segments = {e["id"]: [] for e in edges}
    for e in edges:
        pts = routes[e["id"]]
        for i in range(len(pts) - 1):
            other_segments[e["id"]].append((pts[i], pts[i + 1]))
    for e in edges:
        if not str(e.get("label", "")).strip():
            continue
        lines = wrap_text(e["label"], DETAIL_SIZE, 150)
        lw = max(text_width(l, DETAIL_SIZE) for l in lines) + 10
        lh = len(lines) * DETAIL_LH + 6
        pts = routes[e["id"]]
        foreign = [seg for eid, segs in other_segments.items() if eid != e["id"] for seg in segs]
        foreign_boxes = [dict(x=min(p[0], q[0]), y=min(p[1], q[1]),
                              w=abs(p[0] - q[0]) + 1, h=abs(p[1] - q[1]) + 1) for p, q in foreign]
        t_candidates = [e.get("label_pos", 0.5)] + [round(0.025 * k, 3) for k in range(1, 40)
                                                    if abs(0.025 * k - e.get("label_pos", 0.5)) > 1e-6]
        offsets = [0, -(lh / 2 + 5), lh / 2 + 5, -(lh + 10), lh + 10, -(lh * 1.8), lh * 1.8,
                   -(lh * 2.6), lh * 2.6, -(lh * 3.4), lh * 3.4, -(lh * 4.2), lh * 4.2,
                   -(lh * 5.2), lh * 5.2, -(lh * 6.2), lh * 6.2]
        best, best_score = None, None
        for avoid_lines in (True, False):
            for t in t_candidates:
                (px, py), (dx, dy) = point_at(pts, t)
                for off in offsets:
                    nx, ny = -dy * off, dx * off
                    cand = {"x": round(px + nx - lw / 2, 1), "y": round(py + ny - lh / 2, 1),
                            "w": round(lw, 1), "h": round(lh, 1)}
                    if cand["x"] < 4 or cand["y"] < 4:
                        continue
                    overlap = sum(overlap_area(cand, o) for o in occupied)
                    if avoid_lines and overlap == 0:
                        if any(boxes_overlap(cand, b, pad=1) for b in foreign_boxes):
                            continue
                    if overlap > 0:
                        # 记下重叠最小的候选，作为最后兜底
                        if best_score is None or overlap < best_score:
                            best_score, best = overlap, cand
                        continue
                    best, best_score = cand, 0
                    break
                if best is not None and best_score == 0:
                    break
            if best is not None and best_score == 0:
                break
        if best is None or best_score:
            warnings.append(f"连线 {e['id']} 的标签与其他图元重叠（最小重叠 {best_score or 0:.0f} px²），"
                            f"请调整 label_pos、via 或增加分带")
        labels[e["id"]] = {"box": best, "lines": lines}
        occupied.append(best)

    # 图例与局部放大：自动选择不重叠且整体版式代价最小的位置
    target = target_of(meta)
    band_unions = [box_union([boxes[i] for r in band for i in layers[r]]) for band in bands]
    legend = None
    if meta.get("legend", "auto") != "none":
        legend = build_legend(spec, boxes, groups, labels, direction, warnings, target, band_unions)
        occupied.append(legend["box"])
    insets = []
    for z in spec.get("insets") or []:
        insets.append(build_inset(z, boxes, routes, spec, occupied, direction, warnings, target, band_unions))
        occupied.append(insets[-1]["box"])

    # 标题、注释与画布
    title = {"text": meta["title"], "size": 17}
    notes = [str(x) for x in (meta.get("notes") or [])]
    for m in spec.get("missing") or []:
        notes.append(f"注：{m.get('id')} —— {m.get('reason')}")
    content = [dict(b) for b in boxes.values()] + [dict(g["box"]) for g in groups.values() if g["mode"] == "frame"]
    content += [dict(l["box"]) for l in labels.values()] + [dict(i["box"]) for i in insets]
    if legend:
        content.append(dict(legend["box"]))
    for pts in routes.values():
        for p in pts:
            content.append({"x": p[0], "y": p[1], "w": 1, "h": 1})
    union = box_union(content)
    head = MARGIN + 34
    tail = MARGIN + (len(notes) * 18 + 12 if notes else 0)
    canvas = {"x": 0, "y": 0, "w": max(union["x"] + union["w"] + MARGIN, 420),
              "h": max(union["y"] + union["h"] + tail, 300)}
    if union["y"] < head:
        shift = head - union["y"]
        for b in list(boxes.values()) + [g["box"] for g in groups.values() if g["mode"] == "frame"]:
            b["y"] = round(b["y"] + shift, 1)
        for lab in labels.values():
            lab["box"]["y"] = round(lab["box"]["y"] + shift, 1)
        if legend:
            legend["box"]["y"] = round(legend["box"]["y"] + shift, 1)
        for eid in routes:
            routes[eid] = [(p[0], round(p[1] + shift, 1)) for p in routes[eid]]
        for i in insets:
            i["box"]["y"] = round(i["box"]["y"] + shift, 1)
            i["frame"]["y"] = round(i["frame"]["y"] + shift, 1)
            i["inner"]["y"] = round(i["inner"]["y"] + shift, 1)
            i["source"]["y"] = round(i["source"]["y"] + shift, 1)
        union["y"] += shift
        canvas["h"] += shift
    canvas["w"], canvas["h"] = round(canvas["w"], 1), round(canvas["h"], 1)
    return {
        "direction": direction, "bands": bands, "density": density, "rank": rank, "boxes": boxes, "info": info,
        "ports": {f"{k[0]}|{k[1]}": [round(v[0], 1), round(v[1], 1)] for k, v in ports.items()},
        "port_sides": {f"{k[0]}|{k[1]}": v for k, v in sides.items()},
        "routes": {k: [[round(p[0], 1), round(p[1], 1)] for p in v] for k, v in routes.items()},
        "crossings": {k: [{"seg": c["seg"], "at": [round(c["at"][0], 1), round(c["at"][1], 1)]} for c in v]
                      for k, v in crossings.items()},
        "crossing_pairs": [[a, b, x, y] for a, b, x, y in crossing_pairs],
        "groups": groups, "labels": labels, "legend": legend, "insets": insets,
        "title": title, "notes": notes, "canvas": canvas, "warnings": warnings,
    }


def finalize(lay, meta):
    """按目标画布换算物理尺寸与整体缩放；viewBox 长宽比与物理尺寸严格一致，避免渲染器留白。"""
    canvas = lay["canvas"]
    viewbox = [0.0, 0.0, canvas["w"], canvas["h"]]
    target = meta.get("canvas") or {}
    unit = target.get("unit", "mm")
    phys_w = canvas["w"] / PX_PER_MM
    phys_h = canvas["h"] / PX_PER_MM
    scale = 1.0
    if target.get("width") and target.get("height"):
        tw, th = float(target["width"]), float(target["height"])
        want = tw / th
        # 把 viewBox 扩到目标长宽比：只改 viewBox，不移动任何元素，内容自然居中
        if viewbox[2] / viewbox[3] < want:
            extra = viewbox[3] * want - viewbox[2]
            viewbox[0] = -extra / 2
            viewbox[2] += extra
        else:
            extra = viewbox[2] / want - viewbox[3]
            viewbox[1] = -extra / 2
            viewbox[3] += extra
        scale = tw / (viewbox[2] / PX_PER_MM)
        phys_w, phys_h = tw, th
        if scale < 0.999:
            lay["warnings"].append(f"内容超出目标画布，已整体缩放 {scale:.2f} 倍；请核对最小字号是否仍可读")
    # 最终导出尺寸下的最小字号（细节文字 11px 为最小设计字号）
    min_font_pt = round(DETAIL_SIZE * 0.75 * scale, 2)
    need = float(meta.get("min_font_pt", MIN_FONT_PT_DEFAULT))
    lay["min_font_pt"] = min_font_pt
    lay["font_ok"] = min_font_pt >= need - 1e-6
    lay["min_font_required_pt"] = need
    if not lay["font_ok"]:
        lay["warnings"].append(
            f"最小字号只有 {min_font_pt} pt（要求 ≥ {need} pt）：请加大 meta.canvas、增加 meta.bands、"
            f"减少同层元素或拆成多张图；不要靠缩小字号通过检查")
    lay["viewbox"] = [round(v, 2) for v in viewbox]
    lay["physical"] = {"width": round(phys_w, 2), "height": round(phys_h, 2), "unit": unit, "scale": round(scale, 4)}
    return lay


def layout(spec):
    """布局入口：自动比较方向、分带与密度方案，优先保证最小字号达标，其次贴合目标画布。

    选型顺序体现"宁可加密布局，也不要把字号缩到看不清"：常规密度放不下时依次尝试紧凑、紧密密度。
    """
    meta = spec.get("meta") or {}
    want = meta.get("direction", "auto")
    n_ranks = len({r for r in compute_ranks(spec["nodes"], spec["edges"]).values()})
    directions = ["LR", "TB"] if want == "auto" else [want]
    band_opts = [None]
    if n_ranks > 2:
        band_opts += [b for b in (2, 3, 4) if b < n_ranks]
    if isinstance(meta.get("bands"), int):
        band_opts = [meta["bands"]]
    density_opts = [meta["density"]] if meta.get("density") in DENSITY else ["normal", "compact", "tight"]

    best = None
    scores = []
    for density in density_opts:
        for d in directions:
            for b in band_opts:
                warns = []
                lay = finalize(compute_layout(spec, d, b, warns, density), meta)
                lay["warnings"] = warns
                score = layout_score(lay, meta)
                scores.append({"direction": d, "bands": b, "density": density, "score": round(score, 4),
                               "canvas_px": [lay["canvas"]["w"], lay["canvas"]["h"]],
                               "scale": lay["physical"]["scale"], "min_font_pt": lay["min_font_pt"],
                               "font_ok": lay["font_ok"], "route_failures": lay.get("route_failures", 0)})
                if best is None or score < best[0]:
                    best = (score, lay)
        # 该密度已经同时满足最小字号与全部避障走线时，不再尝试更紧的密度
        if best and best[1]["font_ok"] and best[1].get("route_failures", 0) == 0:
            break
    chosen = best[1]
    chosen["chosen_score"] = round(best[0], 4)
    chosen["candidates"] = scores
    return chosen


def layout_score(lay, meta):
    """评分越小越好：先看最小字号是否达标、走线是否全部避障成功，再看缩放系数与长宽比。"""
    cw, ch = lay["canvas"]["w"], lay["canvas"]["h"]
    score = fit_cost(cw, ch, target_of(meta))
    if not lay.get("font_ok", True):
        score += 2.0
    failures = sum(1 for w in lay.get("warnings", []) if "未找到避障通路" in w)
    lay["route_failures"] = failures
    score += 0.6 * failures
    return score



def fit_cost(w_px, h_px, target):
    """版式代价：越小越好。首要目标是让最终缩放系数尽量接近 1（字号可读），其次才是长宽比贴合。"""
    tw, th = target.get("tw"), target.get("th")
    want = target.get("aspect") or 1.45
    cost = 0.0
    if tw and th:
        cost = max((w_px / PX_PER_MM) / tw, (h_px / PX_PER_MM) / th)
    return cost + 0.15 * abs(math.log((w_px / h_px) / want))


def target_of(meta):
    canvas = meta.get("canvas") or {}
    if canvas.get("width") and canvas.get("height"):
        tw, th = float(canvas["width"]), float(canvas["height"])
        return {"tw": tw, "th": th, "aspect": tw / th}
    return {"tw": None, "th": None, "aspect": 1.45}


def panel_anchors(union, direction, band_unions=None):
    """图例/放大框的候选锚点：全局空白 + 各分带右侧（LR）或下方（TB）的空白。"""
    right = union["x"] + union["w"] + MARGIN
    below = union["y"] + union["h"] + MARGIN
    mid_y = union["y"] + union["h"] / 2
    if direction == "LR":
        anchors = [(union["x"], below), (right, union["y"]), (right, mid_y), (right, below),
                   (union["x"] + union["w"], below)]
    else:
        anchors = [(right, union["y"]), (right, mid_y), (union["x"], below), (right, below),
                   (union["x"] + union["w"], below)]
    for u in band_unions or []:
        if direction == "LR":
            anchors += [(u["x"] + u["w"] + MARGIN, u["y"]), (u["x"] + u["w"] + MARGIN, u["y"] + u["h"] / 2)]
        else:
            anchors += [(u["x"], u["y"] + u["h"] + MARGIN), (u["x"] + u["w"] / 2, u["y"] + u["h"] + MARGIN)]
    return anchors


def place_panel(width, height, occupied, direction, target, band_unions=None):
    """在候选锚点中选择不与已有图元重叠、且整体版式代价最小的位置。"""
    union = box_union([dict(o) for o in occupied])
    best = None
    for x, y in panel_anchors(union, direction, band_unions):
        cand = {"x": round(x, 1), "y": round(y, 1), "w": round(width, 1), "h": round(height, 1)}
        if any(boxes_overlap(cand, o, pad=6) for o in occupied):
            continue
        grown = box_union([dict(o) for o in occupied] + [cand])
        score = fit_cost(grown["w"] + MARGIN, grown["h"] + MARGIN, target)
        if best is None or score < best[0]:
            best = (score, cand)
    if best is None:
        x, y = panel_anchors(union, direction, band_unions)[0]
        return {"x": round(x, 1), "y": round(y, 1), "w": round(width, 1), "h": round(height, 1)}, False
    return best[1], True


GROUP_COLORS = ["#8e44ad", "#16a085", "#d35400", "#2c3e50", "#c0392b", "#7f8c8d"]


def resolve_groups(spec, boxes, warnings):
    """决定每个分组用外框还是色条：外框不得与其他分组或非成员节点重叠，否则退化为色条。"""
    groups = {}
    unions = {}
    for g in spec.get("groups") or []:
        unions[g["id"]] = box_union([boxes[m] for m in g["members"]])
    for g in spec.get("groups") or []:
        gid = g["id"]
        u = unions[gid]
        pad = 16
        frame = {"x": round(u["x"] - pad, 1), "y": round(u["y"] - pad - 18, 1),
                 "w": round(u["w"] + 2 * pad, 1), "h": round(u["h"] + 2 * pad + 18, 1)}
        mode = "frame"
        for other_id, other_u in unions.items():
            if other_id != gid and boxes_overlap(frame, other_u, pad=0):
                mode = "stripe"
        for nid, b in boxes.items():
            if nid in g["members"]:
                continue
            if boxes_overlap(frame, b, pad=0):
                mode = "stripe"
        if mode == "stripe":
            warnings.append(f"分组 {gid} 的成员跨区或与其他分组重叠，改用左侧色条标识（见图例）")
        groups[gid] = {"mode": mode, "box": frame, "label": g["label"], "members": list(g["members"]),
                       "evidence": g.get("evidence", ""), "color": GROUP_COLORS[len(groups) % len(GROUP_COLORS)]}
    return groups


def build_legend(spec, boxes, groups, labels, direction, warnings, target, band_unions=None):
    """图例条目完全由实际用到的流向与节点类型生成，保证图例与图形一致。"""
    used_flows, used_kinds = [], []
    for e in spec["edges"]:
        if e["flow"] not in used_flows:
            used_flows.append(e["flow"])
    for n in spec["nodes"]:
        if n["kind"] not in used_kinds:
            used_kinds.append(n["kind"])
    entries = [{"type": "flow", "key": f, "name": FLOW_KINDS[f]["name"]} for f in used_flows]
    entries += [{"type": "kind", "key": k, "name": NODE_KINDS[k]["name"]} for k in used_kinds]
    for gid, g in groups.items():
        if g["mode"] == "stripe":
            entries.append({"type": "group", "key": gid, "name": g["label"], "color": g["color"]})
    if spec.get("insets"):
        entries.append({"type": "inset", "key": "__inset__", "name": "局部放大"})
    row_h = LEGEND_ROW
    width = LEGEND_W
    height = 28 + row_h * len(entries) + 8
    occupied = [dict(b) for b in boxes.values()] + [dict(g["box"]) for g in groups.values() if g["mode"] == "frame"]
    occupied += [dict(l["box"]) for l in labels.values()]
    box, free = place_panel(width, height, occupied, direction, target, band_unions)
    if not free:
        warnings.append("图例与图形区域重叠，请扩大画布或调整布局")
    return {"box": box, "entries": entries, "row_h": row_h}


def nearest_points(a, b):
    """返回矩形 a 与 b 之间最近的一对点，用于画放大框的引线。"""
    def clamp(v, lo, hi):
        return max(lo, min(hi, v))
    ax = clamp(b["x"] + b["w"] / 2, a["x"], a["x"] + a["w"])
    ay = clamp(b["y"] + b["h"] / 2, a["y"], a["y"] + a["h"])
    bx = clamp(ax, b["x"], b["x"] + b["w"])
    by = clamp(ay, b["y"], b["y"] + b["h"])
    ax2 = clamp(bx, a["x"], a["x"] + a["w"])
    ay2 = clamp(by, a["y"], a["y"] + a["h"])
    return (ax2, ay2), (bx, by)


def build_inset(z, boxes, routes, spec, occupied, direction, warnings, target, band_unions=None):
    """局部放大：在放大框内重绘成员节点与相关连线，线段自行裁剪。"""
    members = z["members"]
    union = box_union([boxes[m] for m in members])
    main = box_union([dict(b) for b in boxes.values()])
    scale = float(z.get("scale", 2.0))
    # 放大框不得喧宾夺主：不超过主图宽度的 42%、高度的 48%
    max_w, max_h = main["w"] * 0.42, main["h"] * 0.48
    scale = min(scale, max(1.0, (max_w - 28) / union["w"]), max(1.0, (max_h - 50) / union["h"]))
    scale = round(scale, 2)
    pad = 14
    title_h = 22
    box_w, box_h = union["w"] * scale + 2 * pad, union["h"] * scale + 2 * pad + title_h
    base = [dict(b) for b in boxes.values()] + [dict(o) for o in occupied if o is not None]
    box, free = place_panel(box_w, box_h, base, direction, target, band_unions)
    if not free:
        warnings.append(f"放大框 {z['id']} 与图形区域重叠，请调整 scale 或位置")
    frame = {"x": round(union["x"] - 4, 1), "y": round(union["y"] - 4, 1),
             "w": round(union["w"] + 8, 1), "h": round(union["h"] + 8, 1)}
    return {"id": z["id"], "label": z["label"], "evidence": z.get("evidence", ""), "members": list(members),
            "scale": scale, "box": box, "frame": frame,
            "inner": {"x": round(box["x"] + pad, 1), "y": round(box["y"] + pad + title_h, 1)},
            "source": {"x": union["x"], "y": union["y"], "w": union["w"], "h": union["h"]}}


# ============================ SVG 输出 ======================================

def esc(text):
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;"))


def num(v):
    return f"{v:.2f}".rstrip("0").rstrip(".") if isinstance(v, float) else str(v)


def pts_attr(pts):
    return " ".join(f"{num(p[0])},{num(p[1])}" for p in pts)


def shape_polygon(kind, box):
    x, y, w, h = box["x"], box["y"], box["w"], box["h"]
    if kind == "diamond":
        return [(x + w / 2, y), (x + w, y + h / 2), (x + w / 2, y + h), (x, y + h / 2)]
    if kind == "parallelogram":
        k = min(18.0, w * 0.18)
        return [(x + k, y), (x + w, y), (x + w - k, y + h), (x, y + h)]
    if kind == "hexagon":
        k = min(w * 0.22, 26.0)
        return [(x + k, y), (x + w - k, y), (x + w, y + h / 2), (x + w - k, y + h), (x + k, y + h), (x, y + h / 2)]
    if kind == "cylinder":
        ry = min(12.0, h * 0.16)
        cx = x + w / 2
        pts = []
        for i in range(13):                       # 顶部椭圆上半圈（从左到右）
            a = math.pi + math.pi * i / 12
            pts.append((cx + w / 2 * math.cos(a), y + ry + ry * math.sin(a)))
        for i in range(13):                       # 底部椭圆下半圈（从右到左）
            a = math.pi * i / 12
            pts.append((cx + w / 2 * math.cos(a), y + h - ry + ry * math.sin(a)))
        return pts
    if kind in ("ellipse", "circle"):
        cx, cy = x + w / 2, y + h / 2
        return [(cx + w / 2 * math.cos(a), cy + h / 2 * math.sin(a)) for a in [i * math.pi / 24 for i in range(48)]]
    return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]


def emit_shape(kind, box, style, inset=False):
    """输出节点外形。返回 SVG 片段列表。"""
    shape = NODE_KINDS[kind]["shape"]
    fill, stroke = style["fill"], style["stroke"]
    sw = 1.6
    out = []
    if shape in ("rect", "roundrect"):
        rx = 8 if shape == "roundrect" else 0
        if style.get("dashed"):
            out.append(f'<path d="{dashed_rect_path(box, 6, 4)}" fill="{fill}" stroke="none"/>')
            out.append(f'<path d="{dashed_rect_path(box, 6, 4)}" fill="none" stroke="{stroke}" stroke-width="{sw}"/>')
        else:
            out.append(f'<rect x="{num(box["x"])}" y="{num(box["y"])}" width="{num(box["w"])}" height="{num(box["h"])}" '
                       f'rx="{rx}" ry="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>')
    else:
        pts = shape_polygon(shape, box)
        if style.get("dashed"):
            out.append(f'<polygon points="{pts_attr(pts)}" fill="{fill}" stroke="none"/>')
            out.append(f'<path d="{dashed_path(pts + [pts[0]], 6, 4)}" fill="none" stroke="{stroke}" stroke-width="{sw}"/>')
        else:
            out.append(f'<polygon points="{pts_attr(pts)}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>')
    return out


def dashed_path(pts, on, off):
    """把折线拆成多段 M/L 子路径，替代 stroke-dasharray（MuPDF 不支持后者）。"""
    d = []
    for i in range(len(pts) - 1):
        p, q = pts[i], pts[i + 1]
        seg = math.dist(p, q)
        if seg <= 0:
            continue
        ux, uy = (q[0] - p[0]) / seg, (q[1] - p[1]) / seg
        pos = 0.0
        while pos < seg:
            end = min(pos + on, seg)
            d.append(f"M{num(p[0] + ux * pos)} {num(p[1] + uy * pos)}L{num(p[0] + ux * end)} {num(p[1] + uy * end)}")
            pos += on + off
    return "".join(d)


def dashed_rect_path(box, on, off):
    x, y, w, h = box["x"], box["y"], box["w"], box["h"]
    return dashed_path([(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)], on, off)


def emit_text(x, y, text, size, fill="#111111", anchor="start", weight=None, extra=""):
    w = f' font-weight="{weight}"' if weight else ""
    return (f'<text x="{num(x)}" y="{num(y)}" font-family="{FONT}" font-size="{size}" '
            f'text-anchor="{anchor}" fill="{fill}"{w}{extra}>{esc(text)}</text>')


def text_block(cx, cy, lines, size, lh, fill="#111111", weight=None):
    """以 (cx, cy) 为中心输出多行文字块。"""
    total = len(lines) * lh
    y = cy - total / 2 + size * 0.82
    return [emit_text(cx, y + i * lh, ln, size, fill, "middle", weight) for i, ln in enumerate(lines)]


def emit_body(pts, style, crossings=None, r=6.0):
    """输出线体：按交叉点切段，并在交叉处画桥接弧（不用 clip-path/marker，MuPDF 可渲染）。"""
    color, dash = style["color"], style["dash"]
    out = []
    crossings = crossings or []
    for i in range(len(pts) - 1):
        p, q = pts[i], pts[i + 1]
        seg_len = math.dist(p, q)
        if seg_len < 1e-6:
            continue
        d = ((q[0] - p[0]) / seg_len, (q[1] - p[1]) / seg_len)
        n = (-d[1], d[0])
        here = sorted([c for c in crossings if c["seg"] == i],
                      key=lambda c: (c["at"][0] - p[0]) * d[0] + (c["at"][1] - p[1]) * d[1])
        cursor = p
        for c in here:
            t = (c["at"][0] - p[0]) * d[0] + (c["at"][1] - p[1]) * d[1]
            if t - r <= 0 or t + r >= seg_len:
                continue
            a = (c["at"][0] - d[0] * r, c["at"][1] - d[1] * r)
            b = (c["at"][0] + d[0] * r, c["at"][1] + d[1] * r)
            if math.dist(cursor, a) > 0.5:
                out.append(body_piece(cursor, a, color, dash))
            bump = []
            for k in range(7):
                tt = k / 6
                base = (a[0] + (b[0] - a[0]) * tt, a[1] + (b[1] - a[1]) * tt)
                h = r * math.sin(math.pi * tt)
                bump.append((base[0] + n[0] * h, base[1] + n[1] * h))
            out.append(f'<path d="{path_d(bump)}" fill="none" stroke="{color}" stroke-width="2"/>')
            cursor = b
        if math.dist(cursor, q) > 0.5:
            out.append(body_piece(cursor, q, color, dash))
    return out


def body_piece(p, q, color, dash):
    if dash:
        return f'<path d="{dashed_path([p, q], dash[0], dash[1])}" fill="none" stroke="{color}" stroke-width="2"/>'
    return f'<path d="{path_d([p, q])}" fill="none" stroke="{color}" stroke-width="2"/>'


def emit_edge(e, route, style, arrow=True, crossings=None):
    """输出连线：线体（实线、显式虚线或带桥接弧）+ 显式箭头多边形。"""
    color = style["color"]
    pts = list(route)
    if len(pts) < 2:
        return []
    d = (pts[-1][0] - pts[-2][0], pts[-1][1] - pts[-2][1])
    n = math.hypot(*d) or 1.0
    ux, uy = d[0] / n, d[1] / n
    tip = pts[-1]
    kind = style["arrow"]
    body = list(pts)
    if kind in ("solid", "open") and n > ARROW_LEN:
        body[-1] = (tip[0] - ux * ARROW_LEN, tip[1] - uy * ARROW_LEN)
    out = emit_body(body, style, crossings)
    if not arrow or kind == "none":
        return out
    nx, ny = -uy, ux
    if kind == "solid":
        tri = [tip, (tip[0] - ux * ARROW_LEN + nx * ARROW_W / 2, tip[1] - uy * ARROW_LEN + ny * ARROW_W / 2),
               (tip[0] - ux * ARROW_LEN - nx * ARROW_W / 2, tip[1] - uy * ARROW_LEN - ny * ARROW_W / 2)]
        out.append(f'<polygon points="{pts_attr(tri)}" fill="{color}" stroke="none"/>')
    elif kind == "open":
        a = (tip[0] - ux * ARROW_LEN + nx * ARROW_W / 2, tip[1] - uy * ARROW_LEN + ny * ARROW_W / 2)
        b = (tip[0] - ux * ARROW_LEN - nx * ARROW_W / 2, tip[1] - uy * ARROW_LEN - ny * ARROW_W / 2)
        out.append(f'<path d="M{num(a[0])} {num(a[1])}L{num(tip[0])} {num(tip[1])}L{num(b[0])} {num(b[1])}" '
                   f'fill="none" stroke="{color}" stroke-width="2"/>')
    elif kind == "bar":
        a = (tip[0] + nx * ARROW_W, tip[1] + ny * ARROW_W)
        b = (tip[0] - nx * ARROW_W, tip[1] - ny * ARROW_W)
        out.append(f'<path d="M{num(a[0])} {num(a[1])}L{num(b[0])} {num(b[1])}" fill="none" stroke="{color}" stroke-width="2.4"/>')
    return out


def path_d(pts):
    return "".join(("M" if i == 0 else "L") + f"{num(p[0])} {num(p[1])}" for i, p in enumerate(pts))


def render_svg(spec, lay):
    meta = spec.get("meta") or {}
    canvas, phys = lay["canvas"], lay["physical"]
    vb = lay.get("viewbox") or [0, 0, canvas["w"], canvas["h"]]
    parts = ['<?xml version="1.0" encoding="UTF-8"?>',
             f'<svg xmlns="{SVG_NS}" version="1.1" width="{phys["width"]}{phys["unit"]}" '
             f'height="{phys["height"]}{phys["unit"]}" viewBox="{num(vb[0])} {num(vb[1])} {num(vb[2])} {num(vb[3])}">',
             '<title>' + esc(meta["title"]) + '</title>',
             '<desc>由 apparatus.py 生成的可编辑分层图稿；图层、ID 与 data-* 属性可被外部工具复核与修改。</desc>',
             '<g id="layer-background">',
             f'<rect x="{num(vb[0])}" y="{num(vb[1])}" width="{num(vb[2])}" height="{num(vb[3])}" fill="#ffffff"/>',
             '</g>']

    # 分组层
    parts.append('<g id="layer-groups">')
    for gid, g in lay["groups"].items():
        if g["mode"] != "frame":
            parts.append(f'<g id="group-{esc(gid)}" data-mode="stripe" data-color="{esc(g["color"])}" '
                         f'data-label="{esc(g["label"])}" data-evidence="{esc(g.get("evidence", ""))}">')
            for m in g["members"]:
                b = lay["boxes"][m]
                parts.append(f'<rect x="{num(b["x"])}" y="{num(b["y"])}" width="4" height="{num(b["h"])}" '
                             f'fill="{esc(g["color"])}" stroke="none"/>')
            parts.append('</g>')
            continue
        parts.append(f'<g id="group-{esc(gid)}" data-mode="frame" data-color="{esc(g["color"])}" '
                     f'data-label="{esc(g["label"])}" data-evidence="{esc(g.get("evidence", ""))}">')
        parts.append(f'<rect x="{num(g["box"]["x"])}" y="{num(g["box"]["y"])}" width="{num(g["box"]["w"])}" '
                     f'height="{num(g["box"]["h"])}" rx="10" ry="10" fill="#fafafa" stroke="{esc(g["color"])}" stroke-width="1.2"/>')
        parts.append(emit_text(g["box"]["x"] + 10, g["box"]["y"] + 16, g["label"], 12, g["color"], "start", "bold"))
        parts.append('</g>')
    parts.append('</g>')

    # 连线层
    parts.append('<g id="layer-edges">')
    for e in spec["edges"]:
        style = FLOW_KINDS[e["flow"]]
        route = lay["routes"][e["id"]]
        parts.append(f'<g id="edge-{esc(e["id"])}" data-from="{esc(e["from"])}" data-to="{esc(e["to"])}" '
                     f'data-flow="{esc(e["flow"])}" data-recycle="{str(bool(e.get("recycle"))).lower()}" '
                     f'data-evidence="{esc(e.get("evidence", ""))}" data-route="{pts_attr(route)}">')
        parts.extend(emit_edge(e, route, style, crossings=lay.get("crossings", {}).get(e["id"])))
        parts.append('</g>')
    parts.append('</g>')

    # 节点层
    parts.append('<g id="layer-nodes">')
    for n in spec["nodes"]:
        box = lay["boxes"][n["id"]]
        style = NODE_KINDS[n["kind"]]
        info = lay["info"][n["id"]]
        parts.append(f'<g id="node-{esc(n["id"])}" data-kind="{esc(n["kind"])}" data-label="{esc(n["label"])}" '
                     f'data-evidence="{esc(n.get("evidence", ""))}" data-box="{num(box["x"])},{num(box["y"])},{num(box["w"])},{num(box["h"])}">')
        parts.extend(emit_shape(n["kind"], box, style))
        cx = box["x"] + box["w"] / 2 + (8 if isinstance(n.get("step"), int) else 0)
        cy = box["y"] + box["h"] / 2 + (8 if n.get("tag") else 0)
        if info["detail_lines"]:
            total = len(info["label_lines"]) * LABEL_LH + len(info["detail_lines"]) * DETAIL_LH + 4
            y = cy - total / 2 + LABEL_SIZE * 0.82
            for i, ln in enumerate(info["label_lines"]):
                parts.append(emit_text(cx, y + i * LABEL_LH, ln, LABEL_SIZE, "#111111", "middle"))
            y += len(info["label_lines"]) * LABEL_LH + 4
            for i, ln in enumerate(info["detail_lines"]):
                parts.append(emit_text(cx, y + i * DETAIL_LH, ln, DETAIL_SIZE, "#5f6368", "middle"))
        else:
            parts.extend(text_block(cx, cy, info["label_lines"], LABEL_SIZE, LABEL_LH))
        if isinstance(n.get("step"), int):
            bx, by = box["x"] + 15, box["y"] + box["h"] / 2
            parts.append(f'<circle cx="{num(bx)}" cy="{num(by)}" r="11" fill="#ffffff" stroke="{style["stroke"]}" stroke-width="1.6"/>')
            parts.append(emit_text(bx, by + 4.5, str(n["step"]), 12, style["stroke"], "middle", "bold"))
        if n.get("tag"):
            tx, ty = box_x2(box) - 30, box["y"] + 6
            parts.append(f'<rect x="{num(tx)}" y="{num(ty)}" width="24" height="16" rx="4" ry="4" fill="{style["stroke"]}" stroke="none"/>')
            parts.append(emit_text(tx + 12, ty + 12, str(n["tag"]), 11, "#ffffff", "middle", "bold"))
        parts.append('</g>')
    parts.append('</g>')

    # 标签层
    parts.append('<g id="layer-labels">')
    for eid, lab in lay["labels"].items():
        b = lab["box"]
        e = next(x for x in spec["edges"] if x["id"] == eid)
        parts.append(f'<g id="label-{esc(eid)}" data-edge="{esc(eid)}">')
        parts.append(f'<rect x="{num(b["x"])}" y="{num(b["y"])}" width="{num(b["w"])}" height="{num(b["h"])}" '
                     f'fill="#ffffff" fill-opacity="0.88" stroke="none"/>')
        parts.extend(text_block(b["x"] + b["w"] / 2, b["y"] + b["h"] / 2, lab["lines"], DETAIL_SIZE, DETAIL_LH, "#333333"))
        parts.append('</g>')
    parts.append('</g>')

    # 放大框层
    if lay["insets"]:
        parts.append('<g id="layer-insets">')
        for z in lay["insets"]:
            parts.extend(emit_inset(z, lay, spec))
        parts.append('</g>')

    # 图例层
    if lay["legend"]:
        parts.append('<g id="layer-legend">')
        parts.extend(emit_legend(lay["legend"]))
        parts.append('</g>')

    # 标题与注释层
    parts.append('<g id="layer-title">')
    parts.append(emit_text(MARGIN, MARGIN + 6, lay["title"]["text"], lay["title"]["size"], "#111111", "start", "bold"))
    if meta.get("subtitle"):
        parts.append(emit_text(MARGIN, MARGIN + 26, meta["subtitle"], 11, "#5f6368", "start"))
    for i, note in enumerate(lay["notes"]):
        parts.append(emit_text(MARGIN, canvas["h"] - MARGIN + 4 - (len(lay["notes"]) - 1 - i) * 18, note, DETAIL_SIZE, "#5f6368", "start"))
    parts.append('</g>')
    parts.append('</svg>')
    return "\n".join(parts) + "\n"


def emit_legend(legend):
    b = legend["box"]
    out = [f'<g id="legend" data-entries="{len(legend["entries"])}">',
           f'<rect x="{num(b["x"])}" y="{num(b["y"])}" width="{num(b["w"])}" height="{num(b["h"])}" '
           f'fill="#ffffff" stroke="#9aa0a6" stroke-width="1.2"/>',
           emit_text(b["x"] + 12, b["y"] + 20, "图例", 12.5, "#111111", "start", "bold")]
    y = b["y"] + 34
    for ent in legend["entries"]:
        x0 = b["x"] + 12
        if ent["type"] == "flow":
            style = FLOW_KINDS[ent["key"]]
            sample = [(x0, y + 8), (x0 + 44, y + 8)]
            out.extend(emit_edge({"id": "legend"}, sample, style))
            out.append(emit_text(x0 + 58, y + 12, ent["name"], 11.5, "#333333", "start"))
        elif ent["type"] == "group":
            out.append(f'<rect x="{num(x0)}" y="{num(y + 3)}" width="5" height="13" fill="{esc(ent["color"])}" stroke="none"/>')
            out.append(emit_text(x0 + 58, y + 12, ent["name"], 11.5, "#333333", "start"))
        elif ent["type"] == "inset":
            out.append(f'<path d="{dashed_rect_path({"x": x0, "y": y + 1, "w": 44, "h": 14}, 5, 3)}" fill="none" stroke="#a67c00" stroke-width="1.4"/>')
            out.append(emit_text(x0 + 58, y + 12, ent["name"], 11.5, "#333333", "start"))
        else:
            style = NODE_KINDS[ent["key"]]
            mini = {"x": x0 + 6, "y": y + 1, "w": 34, "h": 14}
            out.extend(emit_shape(ent["key"], mini, style))
            out.append(emit_text(x0 + 58, y + 12, ent["name"], 11.5, "#333333", "start"))
        y += legend["row_h"]
    out.append('</g>')
    return out


def emit_inset(z, lay, spec):
    box, inner, src = z["box"], z["inner"], z["source"]
    scale = z["scale"]
    out = [f'<g id="inset-{esc(z["id"])}" data-members="{esc(",".join(z["members"]))}" '
           f'data-scale="{num(scale)}" data-evidence="{esc(z.get("evidence", ""))}">',
           f'<rect x="{num(box["x"])}" y="{num(box["y"])}" width="{num(box["w"])}" height="{num(box["h"])}" '
           f'fill="#fffdf5" stroke="#a67c00" stroke-width="1.4"/>',
           emit_text(box["x"] + 10, box["y"] + 16, z["label"], 12, "#7a5a00", "start", "bold")]
    # 原图上的取景框与引线
    f = z["frame"]
    out.append(f'<path d="{dashed_rect_path(f, 5, 3)}" fill="none" stroke="#a67c00" stroke-width="1.4"/>')
    pa, pb = nearest_points(f, box)
    out.append(f'<path d="M{num(pa[0])} {num(pa[1])}L{num(pb[0])} {num(pb[1])}" '
               f'fill="none" stroke="#a67c00" stroke-width="1.2"/>')

    def tx(p):
        return (inner["x"] + (p[0] - src["x"]) * scale, inner["y"] + (p[1] - src["y"]) * scale)

    clip = {"x": inner["x"], "y": inner["y"], "w": src["w"] * scale, "h": src["h"] * scale}
    for n in spec["nodes"]:
        if n["id"] not in z["members"]:
            continue
        b = lay["boxes"][n["id"]]
        nb = {"x": inner["x"] + (b["x"] - src["x"]) * scale, "y": inner["y"] + (b["y"] - src["y"]) * scale,
              "w": b["w"] * scale, "h": b["h"] * scale}
        style = dict(NODE_KINDS[n["kind"]])
        out.append(f'<g id="inset-{esc(z["id"])}-{esc(n["id"])}">')
        out.extend(emit_shape(n["kind"], nb, style, inset=True))
        info = lay["info"][n["id"]]
        fs = round(LABEL_SIZE * min(scale, 1.25), 1)
        out.extend(text_block(nb["x"] + nb["w"] / 2, nb["y"] + nb["h"] / 2,
                              info["label_lines"], fs, round(fs * 1.28, 1)))
        out.append('</g>')
    for e in spec["edges"]:
        if e["from"] not in z["members"] and e["to"] not in z["members"]:
            continue
        route = [tx(p) for p in lay["routes"][e["id"]]]
        style = FLOW_KINDS[e["flow"]]
        clipped = []
        for i in range(len(route) - 1):
            seg = clip_segment(route[i], route[i + 1], clip)
            if seg:
                clipped.append(seg)
        if not clipped:
            continue
        pts = [clipped[0][0]]
        for seg in clipped:
            if math.dist(pts[-1], seg[0]) > 1:
                pts.append(seg[0])
            pts.append(seg[1])
        inside_end = all(0 <= pts[-1][0] - clip["x"] <= clip["w"] and 0 <= pts[-1][1] - clip["y"] <= clip["h"]
                         for _ in [0]) and math.dist(pts[-1], tx(lay["routes"][e["id"]][-1])) < 1
        out.append(f'<g id="inset-{esc(z["id"])}-{esc(e["id"])}">')
        out.extend(emit_edge(e, pts, style, arrow=True))
        out.append('</g>')
    out.append('</g>')
    return out


# ============================ 独立自检 ======================================

def parse_svg(path):
    return ET.parse(path).getroot()


def local(tag):
    return tag.rsplit("}", 1)[-1]


def collect(el):
    """按 id 前缀收集图元几何。"""
    out = {"nodes": {}, "edges": {}, "labels": {}, "groups": {}, "legend": None, "insets": {}}
    for g in el.iter():
        gid = g.get("id") or ""
        if gid.startswith("node-"):
            out["nodes"][gid[5:]] = g
        elif gid.startswith("edge-"):
            out["edges"][gid[5:]] = g
        elif gid.startswith("label-"):
            out["labels"][gid[6:]] = g
        elif gid.startswith("group-"):
            out["groups"][gid[6:]] = g
        elif gid == "legend":
            out["legend"] = g
        elif gid.startswith("inset-") and g.get("data-members"):
            out["insets"][gid[6:]] = g
    return out


def text_boxes(g):
    """按属性估算每个 text 的包围盒。"""
    out = []
    for t in g.iter():
        if local(t.tag) != "text":
            continue
        size = float(t.get("font-size") or 12)
        content = "".join(t.itertext())
        w = text_width(content, size)
        x, y = float(t.get("x") or 0), float(t.get("y") or 0)
        anchor = t.get("text-anchor") or "start"
        x0 = x - w / 2 if anchor == "middle" else (x - w if anchor == "end" else x)
        out.append({"x": x0, "y": y - size * 0.86, "w": w, "h": size * 1.16, "text": content})
    return out


def shape_boxes(g):
    """由实际图形元素计算包围盒（不含文字）。"""
    boxes = []
    for el in g.iter():
        tag = local(el.tag)
        try:
            if tag == "rect":
                boxes.append({"x": float(el.get("x") or 0), "y": float(el.get("y") or 0),
                              "w": float(el.get("width") or 0), "h": float(el.get("height") or 0)})
            elif tag == "circle":
                cx, cy, r = float(el.get("cx") or 0), float(el.get("cy") or 0), float(el.get("r") or 0)
                boxes.append({"x": cx - r, "y": cy - r, "w": 2 * r, "h": 2 * r})
            elif tag == "polygon":
                pts = [tuple(map(float, p.split(","))) for p in (el.get("points") or "").split() if "," in p]
                if pts:
                    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
                    boxes.append({"x": min(xs), "y": min(ys), "w": max(xs) - min(xs), "h": max(ys) - min(ys)})
            elif tag == "path":
                nums = re.findall(r"-?\d+(?:\.\d+)?", el.get("d") or "")
                pts = [(float(nums[i]), float(nums[i + 1])) for i in range(0, len(nums) - 1, 2)]
                if pts:
                    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
                    boxes.append({"x": min(xs), "y": min(ys), "w": max(xs) - min(xs), "h": max(ys) - min(ys)})
        except ValueError:
            continue
    return boxes


def parse_route_points(g):
    pts = []
    for p in (g.get("data-route") or "").split():
        if "," in p:
            a, b = p.split(",")
            pts.append((float(a), float(b)))
    return pts


def check_svg(spec, svg_path):
    """独立解析 SVG 做几何与一致性自检，返回 (errors, warnings, facts)。"""
    errors, warnings, facts = [], [], {}
    try:
        root = parse_svg(svg_path)
    except ET.ParseError as exc:
        return [f"SVG 无法解析：{exc}"], warnings, facts
    if local(root.tag) != "svg":
        errors.append("根元素不是 svg")
    vb = (root.get("viewBox") or "").split()
    if len(vb) != 4:
        errors.append("缺少 viewBox")
        return errors, warnings, facts
    canvas = {"x": float(vb[0]), "y": float(vb[1]), "w": float(vb[2]), "h": float(vb[3])}
    facts["canvas_px"] = [canvas["w"], canvas["h"]]
    for attr in ("width", "height"):
        val = root.get(attr) or ""
        if not re.fullmatch(r"\d+(\.\d+)?(mm|cm|in|pt)", val):
            errors.append(f"{attr} 必须是带物理单位的数值（当前 {val!r}），否则导出尺寸不可控")
    if root.get("width") and root.get("height"):
        facts["physical"] = [root.get("width"), root.get("height")]

    geo = collect(root)
    spec_nodes = {n["id"]: n for n in spec["nodes"]}
    spec_edges = {e["id"]: e for e in spec["edges"]}
    for nid in spec_nodes:
        if nid not in geo["nodes"]:
            errors.append(f"SVG 中缺少节点 node-{nid}")
    for nid in geo["nodes"]:
        if nid not in spec_nodes:
            errors.append(f"SVG 中出现规格外节点 node-{nid}")
    for eid in spec_edges:
        if eid not in geo["edges"]:
            errors.append(f"SVG 中缺少连线 edge-{eid}")
    for eid in geo["edges"]:
        if eid not in spec_edges:
            errors.append(f"SVG 中出现规格外连线 edge-{eid}")

    # 节点几何
    node_boxes = {}
    for nid, g in geo["nodes"].items():
        shapes = shape_boxes(g)
        if not shapes:
            errors.append(f"节点 {nid} 没有可见外形")
            continue
        main = shapes[0]
        node_boxes[nid] = main
        if g.get("data-kind") != spec_nodes.get(nid, {}).get("kind"):
            errors.append(f"节点 {nid} 的 data-kind 与规格不一致")
        for tb in text_boxes(g):
            if tb["x"] < main["x"] - 1 or tb["y"] < main["y"] - 1 or \
               tb["x"] + tb["w"] > box_x2(main) + 1 or tb["y"] + tb["h"] > box_y2(main) + 1:
                errors.append(f"节点 {nid} 的文字 {tb['text']!r} 溢出节点框")
        if main["x"] < canvas["x"] - 0.5 or main["y"] < canvas["y"] - 0.5 or \
           box_x2(main) > canvas["x"] + canvas["w"] + 0.5 or box_y2(main) > canvas["y"] + canvas["h"] + 0.5:
            errors.append(f"节点 {nid} 超出画布")
    ids = list(node_boxes)
    for i in range(len(ids)):
        for j in range(i + 1, len(ids)):
            if boxes_overlap(node_boxes[ids[i]], node_boxes[ids[j]], pad=-0.5):
                errors.append(f"节点 {ids[i]} 与 {ids[j]} 重叠")

    # 连线几何
    for eid, g in geo["edges"].items():
        e = spec_edges.get(eid)
        if not e:
            continue
        route = parse_route_points(g)
        if len(route) < 2:
            errors.append(f"连线 {eid} 缺少 data-route")
            continue
        if g.get("data-from") != e["from"] or g.get("data-to") != e["to"]:
            errors.append(f"连线 {eid} 的端点与规格不一致")
        if g.get("data-flow") != e["flow"]:
            errors.append(f"连线 {eid} 的流向类型与规格不一致")
        drawn = shape_boxes(g)
        if not drawn:
            errors.append(f"连线 {eid} 没有绘制线体")
        style = FLOW_KINDS.get(e["flow"], {})
        if style.get("arrow") not in (None, "none") and len(drawn) < 2:
            errors.append(f"连线 {eid} 缺少箭头图元（箭头必须显式绘制，不能依赖 marker）")
        # 箭头尖端必须落在终点端口上
        tip_ok = any(math.dist((b["x"] + b["w"] / 2, b["y"] + b["h"] / 2), route[-1]) < 14 for b in drawn)
        if style.get("arrow") not in (None, "none") and not tip_ok:
            errors.append(f"连线 {eid} 的箭头没有落在终点 {e['to']} 上（方向可能画反）")
        src_box, dst_box = node_boxes.get(e["from"]), node_boxes.get(e["to"])
        if src_box and dst_box:
            start_ok = (src_box["x"] - 1 <= route[0][0] <= box_x2(src_box) + 1 and
                        src_box["y"] - 1 <= route[0][1] <= box_y2(src_box) + 1)
            end_ok = (dst_box["x"] - 1 <= route[-1][0] <= box_x2(dst_box) + 1 and
                      dst_box["y"] - 1 <= route[-1][1] <= box_y2(dst_box) + 1)
            if not start_ok:
                errors.append(f"连线 {eid} 的起点没有落在 {e['from']} 的边界上")
            if not end_ok:
                errors.append(f"连线 {eid} 的终点没有落在 {e['to']} 的边界上")
            for i in range(len(route) - 1):
                for nid, b in node_boxes.items():
                    if nid in (e["from"], e["to"]):
                        continue
                    if seg_hits_box(route[i], route[i + 1], b, pad=1):
                        errors.append(f"连线 {eid} 穿过节点 {nid}")

    # 标签
    label_boxes = []
    for eid, g in geo["labels"].items():
        shapes = shape_boxes(g)
        if not shapes:
            continue
        lb = shapes[0]
        label_boxes.append((eid, lb))
        for tb in text_boxes(g):
            if tb["x"] < lb["x"] - 2 or tb["x"] + tb["w"] > box_x2(lb) + 2:
                errors.append(f"标签 {eid} 的文字超出底板")
    for i in range(len(label_boxes)):
        for j in range(i + 1, len(label_boxes)):
            if boxes_overlap(label_boxes[i][1], label_boxes[j][1], pad=-0.5):
                errors.append(f"标签 {label_boxes[i][0]} 与 {label_boxes[j][0]} 重叠")
    for eid, lb in label_boxes:
        for nid, nb in node_boxes.items():
            if boxes_overlap(lb, nb, pad=-1):
                errors.append(f"标签 {eid} 压住节点 {nid}，请调整 label_pos 或 via")

    # 图例一致性：图例必须覆盖全部实际用到的流向与节点类型
    if geo["legend"] is None:
        if (spec.get("meta") or {}).get("legend", "auto") != "none":
            errors.append("缺少图例层")
    else:
        texts = " ".join(tb["text"] for tb in text_boxes(geo["legend"]))
        for f in {e["flow"] for e in spec["edges"]}:
            if FLOW_KINDS[f]["name"] not in texts:
                errors.append(f"图例缺少流向 {f}（{FLOW_KINDS[f]['name']}）")
        for k in {n["kind"] for n in spec["nodes"]}:
            if NODE_KINDS[k]["name"] not in texts:
                errors.append(f"图例缺少节点类型 {k}（{NODE_KINDS[k]['name']}）")

    # 渲染器兼容性
    for el in root.iter():
        tag = local(el.tag)
        if tag == "marker":
            warnings.append("出现 marker：MuPDF 渲染器不支持，请改用显式多边形箭头")
        if el.get("stroke-dasharray"):
            warnings.append("出现 stroke-dasharray：MuPDF 渲染器不支持，请改用多段 M/L 子路径")
        if el.get("clip-path"):
            warnings.append("出现 clip-path：MuPDF 渲染器不支持，请改用几何裁剪")

    # 放大框
    for z in spec.get("insets") or []:
        if z["id"] not in geo["insets"]:
            errors.append(f"SVG 中缺少放大框 inset-{z['id']}")

    # 组合质量：重复连线、交叉、留白比例（供人工判断，不作为硬错误）
    pair_seen = defaultdict(list)
    for eid, g in geo["edges"].items():
        e = spec_edges.get(eid)
        if e:
            pair_seen[(e["from"], e["to"])].append(eid)
    for pair, eids in pair_seen.items():
        if len(eids) > 1:
            warnings.append(f"节点 {pair[0]} -> {pair[1]} 之间有 {len(eids)} 条连线（{eids}），确认它们语义确实不同")
    routes = {eid: parse_route_points(g) for eid, g in geo["edges"].items()}
    ids = sorted(routes)
    cross_count = 0
    for i in range(len(ids)):
        for j in range(i + 1, len(ids)):
            a, b = routes[ids[i]], routes[ids[j]]
            if len(a) < 2 or len(b) < 2:
                continue
            for si in range(len(a) - 1):
                for sj in range(len(b) - 1):
                    if seg_cross(a[si], a[si + 1], b[sj], b[sj + 1]) is not None:
                        cross_count += 1
    facts["crossings"] = cross_count
    if cross_count:
        warnings.append(f"图上有 {cross_count} 处连线交叉；编译时会画桥接弧，交叉处不代表连接")
    ink = sum(b["w"] * b["h"] for b in node_boxes.values())
    facts["ink_ratio"] = round(ink / (canvas["w"] * canvas["h"]), 3)
    if facts["ink_ratio"] < 0.08:
        warnings.append(f"节点面积仅占画布 {facts['ink_ratio']:.1%}，留白过多，可考虑减小画布或增加分带")

    # 文字是否越出画布
    for tb in text_boxes(root):
        if tb["x"] < canvas["x"] - 1 or tb["y"] < canvas["y"] - 1 or \
           tb["x"] + tb["w"] > canvas["x"] + canvas["w"] + 1 or tb["y"] + tb["h"] > canvas["y"] + canvas["h"] + 1:
            errors.append(f"文字 {tb['text']!r} 超出画布")
    facts["node_count"] = len(geo["nodes"])
    facts["edge_count"] = len(geo["edges"])
    facts["label_count"] = len(geo["labels"])
    return errors, warnings, facts


# ============================ 来源清单 ======================================

def evidence_rows(spec):
    rows = []
    for n in spec["nodes"]:
        rows.append({"id": n["id"], "type": "node", "kind": n["kind"], "name": NODE_KINDS[n["kind"]]["name"],
                     "label": n["label"], "detail": n.get("detail", ""), "tag": n.get("tag", ""),
                     "step": n.get("step", ""), "source": n.get("evidence", "")})
    for e in spec["edges"]:
        rows.append({"id": e["id"], "type": "edge", "kind": e["flow"], "name": FLOW_KINDS[e["flow"]]["name"],
                     "label": f'{e["from"]} -> {e["to"]}', "detail": e.get("label", ""), "tag": "",
                     "step": "", "source": e.get("evidence", "")})
    for g in spec.get("groups") or []:
        rows.append({"id": g["id"], "type": "group", "kind": "group", "name": "分组",
                     "label": g["label"], "detail": ",".join(g["members"]), "tag": "", "step": "",
                     "source": g.get("evidence", "")})
    for z in spec.get("insets") or []:
        rows.append({"id": z["id"], "type": "inset", "kind": "inset", "name": "局部放大",
                     "label": z["label"], "detail": ",".join(z["members"]), "tag": "", "step": "",
                     "source": z.get("evidence", "")})
    return rows


# ============================ 命令行 ========================================

def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def cmd_compile(args):
    spec = load_json(args.spec)
    res = validate_spec(spec)
    if res["errors"]:
        for p in res["errors"]:
            print("规格错误：" + p, file=sys.stderr)
        return 2
    for p in res["warnings"]:
        print("规格告警：" + p, file=sys.stderr)
    lay = layout(spec)
    svg = render_svg(spec, lay)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(svg, encoding="utf-8")
    side = Path(args.layout) if args.layout else out.with_suffix(".layout.json")
    side.write_text(json.dumps(lay, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    warnings = list(res["warnings"]) + list(lay["warnings"])
    print(json.dumps({
        "status": "ok" if lay["font_ok"] else "needs_more_space",
        "svg": str(out), "layout": str(side),
        "nodes": len(spec["nodes"]), "edges": len(spec["edges"]),
        "canvas_px": [lay["canvas"]["w"], lay["canvas"]["h"]],
        "physical": lay["physical"],
        "density": lay.get("density"), "min_font_pt": lay["min_font_pt"],
        "min_font_required_pt": lay["min_font_required_pt"], "font_ok": lay["font_ok"],
        "warnings": warnings,
    }, ensure_ascii=False, indent=1))
    return 0


def cmd_check(args):
    spec = load_json(args.spec)
    res = validate_spec(spec)
    errors, warnings, facts = [], [], {}
    # check 阶段把语义/溯源告警也当作错误报告，编译阶段只告警是为了不阻断出图
    errors.extend("规格：" + p for p in res["errors"])
    errors.extend("规格：" + p for p in res["warnings"])
    if not res["errors"]:
        errors2, warnings, facts = check_svg(spec, args.svg)
        errors.extend(errors2)
    report = {"status": "fail" if errors else "ok", "errors": errors, "warnings": warnings, "facts": facts}
    if args.report:
        Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 1 if errors else 0


def cmd_evidence(args):
    spec = load_json(args.spec)
    res = validate_spec(spec)
    if res["errors"]:
        for p in res["errors"]:
            print("规格错误：" + p, file=sys.stderr)
        return 2
    rows = evidence_rows(spec)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.suffix.lower() == ".csv":
        import csv
        with out.open("w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)
    else:
        out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"status": "ok", "rows": len(rows), "out": str(out)}, ensure_ascii=False))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="装置图/流程图/技术路线图 规格编译与自检")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("compile", help="规格 JSON -> 可编辑 SVG")
    c.add_argument("spec")
    c.add_argument("--out", required=True)
    c.add_argument("--layout", help="几何侧车输出路径，默认与 SVG 同名 .layout.json")
    c.set_defaults(func=cmd_compile)
    k = sub.add_parser("check", help="独立自检规格与 SVG")
    k.add_argument("spec")
    k.add_argument("svg")
    k.add_argument("--report")
    k.set_defaults(func=cmd_check)
    e = sub.add_parser("evidence", help="导出元素来源清单")
    e.add_argument("spec")
    e.add_argument("--out", required=True)
    e.set_defaults(func=cmd_evidence)
    args = ap.parse_args(argv)
    try:
        return args.func(args)
    except SpecError as exc:
        for p in exc.problems:
            print("规格错误：" + p, file=sys.stderr)
        return 2
    except json.JSONDecodeError as exc:
        print(f"JSON 解析失败：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
