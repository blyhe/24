#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 SVG 打包成单文件离线 HTML 预览（可缩放、可拖动、可下载源文件与导出件）。

只依赖标准库；不联网；HTML 内不引用任何外部资源。
用法
  python export_html.py figure.svg --out figure.html [--png figure.png] [--pdf figure.pdf] [--title "图 1"]
"""
from __future__ import annotations

import argparse
import base64
import json
import re
import sys
from pathlib import Path

TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
  :root { color-scheme: light; }
  body { margin: 0; font-family: "Noto Sans CJK SC", "Microsoft YaHei", "PingFang SC", sans-serif; background: #f5f6f8; color: #202124; }
  header { display: flex; align-items: center; gap: 12px; padding: 10px 16px; background: #fff; border-bottom: 1px solid #dadce0; }
  header h1 { font-size: 15px; margin: 0; font-weight: 600; }
  header .meta { font-size: 12px; color: #5f6368; }
  header .spacer { flex: 1; }
  button, a.btn { font-size: 12px; padding: 5px 10px; border: 1px solid #dadce0; border-radius: 4px; background: #fff; color: #202124; cursor: pointer; text-decoration: none; }
  button:hover, a.btn:hover { background: #f1f3f4; }
  #stage { position: relative; overflow: hidden; height: calc(100vh - 52px); background: #e8eaed; }
  #canvas { position: absolute; top: 0; left: 0; transform-origin: 0 0; background: #fff; box-shadow: 0 1px 4px rgba(0,0,0,.2); }
  #canvas svg { display: block; }
  #hint { position: absolute; left: 12px; bottom: 10px; font-size: 12px; color: #5f6368; background: rgba(255,255,255,.9); padding: 4px 8px; border-radius: 4px; }
</style>
</head>
<body>
<header>
  <h1>__TITLE__</h1>
  <span class="meta">__META__</span>
  <span class="spacer"></span>
  <button id="zoom-in">放大</button>
  <button id="zoom-out">缩小</button>
  <button id="reset">适应窗口</button>
  <a class="btn" href="__SVG_DATA__" download="__SVG_NAME__">下载 SVG</a>
  __EXTRA_LINKS__
</header>
<div id="stage"><div id="canvas">__SVG__</div><div id="hint">滚轮缩放 · 拖动平移</div></div>
<script>
(function () {
  var stage = document.getElementById('stage');
  var canvas = document.getElementById('canvas');
  var scale = 1, tx = 0, ty = 0, dragging = false, sx = 0, sy = 0;
  function apply() { canvas.style.transform = 'translate(' + tx + 'px,' + ty + 'px) scale(' + scale + ')'; }
  function fit() {
    var w = canvas.offsetWidth || 1, h = canvas.offsetHeight || 1;
    scale = Math.min(stage.clientWidth / w, stage.clientHeight / h) * 0.92;
    tx = (stage.clientWidth - w * scale) / 2; ty = (stage.clientHeight - h * scale) / 2;
    apply();
  }
  document.getElementById('zoom-in').onclick = function () { scale *= 1.2; apply(); };
  document.getElementById('zoom-out').onclick = function () { scale /= 1.2; apply(); };
  document.getElementById('reset').onclick = fit;
  stage.addEventListener('wheel', function (e) {
    e.preventDefault();
    var rect = stage.getBoundingClientRect();
    var mx = e.clientX - rect.left, my = e.clientY - rect.top;
    var factor = e.deltaY < 0 ? 1.12 : 1 / 1.12;
    var ns = scale * factor;
    tx = mx - (mx - tx) * (ns / scale); ty = my - (my - ty) * (ns / scale);
    scale = ns; apply();
  }, { passive: false });
  stage.addEventListener('mousedown', function (e) { dragging = true; sx = e.clientX - tx; sy = e.clientY - ty; });
  window.addEventListener('mouseup', function () { dragging = false; });
  window.addEventListener('mousemove', function (e) { if (dragging) { tx = e.clientX - sx; ty = e.clientY - sy; apply(); } });
  window.addEventListener('resize', fit);
  fit();
})();
</script>
</body>
</html>
"""


def data_uri(path, mime):
    return f"data:{mime};base64," + base64.b64encode(Path(path).read_bytes()).decode("ascii")


def main(argv=None):
    ap = argparse.ArgumentParser(description="SVG -> 单文件离线 HTML 预览")
    ap.add_argument("svg")
    ap.add_argument("--out", required=True)
    ap.add_argument("--png")
    ap.add_argument("--pdf")
    ap.add_argument("--title")
    args = ap.parse_args(argv)

    svg_path = Path(args.svg)
    svg_text = svg_path.read_text(encoding="utf-8")
    svg_text = re.sub(r"<\?xml[^>]*\?>", "", svg_text, count=1).strip()
    if "<svg" not in svg_text:
        print("输入不是 SVG 文件", file=sys.stderr)
        return 2
    title = args.title or svg_path.stem
    meta = f"{svg_path.name} · {len(svg_text) // 1024} KB"
    extra = []
    if args.png and Path(args.png).exists():
        extra.append(f'<a class="btn" href="{data_uri(args.png, "image/png")}" download="{Path(args.png).name}">下载 PNG</a>')
    if args.pdf and Path(args.pdf).exists():
        extra.append(f'<a class="btn" href="{data_uri(args.pdf, "application/pdf")}" download="{Path(args.pdf).name}">下载 PDF</a>')
    html = (TEMPLATE.replace("__TITLE__", title).replace("__META__", meta)
            .replace("__SVG__", svg_text)
            .replace("__SVG_DATA__", data_uri(svg_path, "image/svg+xml"))
            .replace("__SVG_NAME__", svg_path.name)
            .replace("__EXTRA_LINKS__", "\n  ".join(extra)))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    print(json.dumps({"status": "ok", "html": str(out), "bytes": out.stat().st_size,
                      "offline": True, "external_refs": 0}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
