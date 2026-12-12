---
name: weekly-skill
description: 从装置清单、工艺描述、研究方案或源数据表生成并局部编辑装置图、步骤流程图、技术路线图与数据图表；把每个实体、连接、步骤和流向对到材料出处，交付分层可编辑 SVG、真实 PDF/PNG 导出与可复核的检查记录。
---

# 从材料到可复核的装置图与技术路线图

版本 1.2。本 Skill 只做"把已有材料画成别人能看懂、能改、能复跑的图"：不设计实验，不补造材料里没有的部件、连接或数值，不判断方案本身的科学合理性。图上每个实体都必须能指回原文；材料没说清的连接不画成既定事实，而是列进缺失表并在图注写明。

**两条铁律**：命令跑成功不等于图合格——`compile` 成功只说明规格合法，必须过了自检、渲染检查并实际看过图才算完成；看不清时优先改版式（加宽画布、增加分带、拆成多张），不要靠把字号缩到门槛以下来"通过"检查。

## 最小可用闭环（预算紧张时先走这条）

先把完整交付跑通，再回头打磨。四条命令即可得到一份可复核的交付：

```bash
S=/skills/weekly-skill/scripts
python $S/apparatus.py compile spec.json --out /app/output/figure.svg   # 出可编辑图稿
python $S/render.py /app/output/figure.svg --out-dir /app/output --prefix figure --dpi 300
python $S/apparatus.py evidence spec.json --out /app/output/evidence.csv
python $S/pack_result.py --case /input/case.json --out-dir /app/output --manifest manifest.json
```

跑通后再做 `check` / `inspect_figure.py` / `audit_delivery.py` 与目视复核。**任何时刻 `/app/output` 里都要有一份可用的 `result.json`**，不要等全部打磨完才写。

## 最小规格示例（可直接复制后改内容）

```json
{
  "schema": "apparatus-spec/1",
  "meta": {"title": "图 1 装置示意图", "direction": "auto",
           "canvas": {"width": 180, "height": 140, "unit": "mm"}, "min_font_pt": 7},
  "nodes": [
    {"id": "feed", "label": "储液瓶", "kind": "tank", "detail": "500 mL", "evidence": "材料 第 1 行"},
    {"id": "pump", "label": "恒流泵", "kind": "pump", "detail": "2.0 mL/min", "evidence": "材料 第 2 行"},
    {"id": "reactor", "label": "恒温反应器", "kind": "vessel", "detail": "80 ℃", "evidence": "材料 第 3 行"}
  ],
  "edges": [
    {"id": "e1", "from": "feed", "to": "pump", "flow": "material", "label": "原料液", "evidence": "材料 第 1 行"},
    {"id": "e2", "from": "pump", "to": "reactor", "flow": "material", "evidence": "材料 第 2 行"}
  ]
}
```

节点类型见 `reference/glyphs-and-legend.md`（装置类：`unit / instrument / vessel / tank / pump / column / exchanger / sensor`；流程类：`step / stage / milestone / decision`；物料类：`material / input / output / waste / data / external / note`；生物类：`gene / protein / complex / metabolite`）。**区室、单元、阶段等"容器"用 `groups` 表达**（如细胞质、细胞核、反应单元），成员写在 `members` 里。

## 何时使用

适用于：实验装置结构与装配关系、带编号的工艺流程（主序列、并行支路、循环回流、终止条件）、物料/能量/信息流向、技术路线阶段与里程碑、以及需要按源数据逐点映射的图表。也适用于"在已有图稿上只改指定元素"的局部编辑。

不适用于：数据分析与数值拟合、论文排版与期刊格式适配、需要凭空设计装置或干预方案的任务。

## 输入与输出

输入（执行时由平台提供）：`/input/case.json`（含 `case_id`、`output_contract`、材料清单）、`task.md`、实际材料文件（PDF、文本、CSV/表格、原图）。以实际文件内容为准，文件名与标签只作线索。

输出（写在 `/app/output`）：分层可编辑源文件 `figure.svg`、真实渲染件 `figure.png` / `figure.pdf`、结构化中间表示 `spec.json`、几何侧车 `figure.layout.json`、元素来源清单 `evidence.csv`、检查报告 `check.json` / `export-checks.json`、以及按 `output_contract` 组装的 `result.json`。中间文件放 `/app/work`。

## 工作流程

1. **读输入与定约束**。读取 `case.json` 与 `task.md`，原样保留 `case_id` 与 `output_contract` 的字段和类型；核对 `/input` 下每个实际文件（PDF 用文本/渲染工具实际打开，表格读实际行列）。确认目标图种（装置/流程/路线/图表）、尺寸与分辨率、是否要求局部编辑、是否指定图号。**若指定 `figure03` 等图号**：回到随案提供的原始论文，用 PDF 渲染工具把相关页导出成图片实际查看，定位该图所在页码与面板，核对正文描述、图注、实验条件与修订版本；图号或文件名本身不能证明图的内容。**若原图只有位图**：保留位图作底图，在其上叠加可编辑覆盖层（SVG 分层），并在结果中写明"底层为位图，无法做矢量级区域差异检查"。

2. **建立结构化中间表示**（这是本 Skill 的核心，不要跳过）。写 `spec.json`：节点记 `id / label / kind / detail / evidence`（`evidence` 必须是可定位的出处，如"材料 第 3 行""方法 2.1 第 2 句""数据表 第 5 行"）；连线记 `id / from / to / flow / label / evidence`。同类部件用 `tag` 区分（如两台泵标 A/B）；步骤用 `step` 编号；回流用 `recycle: true`；容器/区室用 `groups`；材料缺失或前后矛盾的连接不要画进图里，而是写进 `missing` 数组并在 `meta.notes` 说明。流向类型只能用图元规范里的值（见 `reference/glyphs-and-legend.md`），不要自造颜色或线型。**写完立刻编译一次**——缺 `evidence`、多写未知字段都只是告警，不会挡住出图；但端点不存在、类型非法会直接报错，必须先修。

3. **编译成可编辑图稿**。`python /skills/weekly-skill/scripts/apparatus.py compile spec.json --out figure.svg`，同时得到 `figure.layout.json`。方向用 `meta.direction: auto`（工具会比较 LR/TB、分带数与 normal/compact/tight 三档密度，优先保证最小字号达标）；需要固定时写 `LR` 或 `TB`，层数多时用 `meta.bands` 指定每带层数。局部放大用 `insets`（工具会在放大框内重绘成员节点并自行裁剪连线）。图例由实际用到的流向与节点类型自动生成；连线交叉处自动画桥接弧，表示"此处不连接"。编译输出里的 `min_font_pt` / `font_ok` 是硬指标：`font_ok=false`（状态 `needs_more_space`）时必须加大画布、增加分带或拆成多张图，**不允许就这样交付**。

4. **独立自检，必须清零**。`python .../apparatus.py check spec.json figure.svg --report check.json`。它不依赖编译期状态，独立解析 SVG，检查：规格字段与来源完整性、同名部件是否用 tag 区分、步骤编号是否连续且沿流向递增、连线端点与箭头是否落在正确一侧、连线是否穿过无关节点、节点/标签是否重叠或越界、图例是否覆盖全部实际用到的类型。**errors 必须为 0**；warnings（交叉、留白、重复连线等）逐条判断是修图还是写进说明。

5. **导出并做真实渲染检查**。先按目标场景选档位（`journal / conference / thesis / grant / preprint / report / poster / presentation`，见 `USAGE.md`），再 `python .../render.py figure.svg --out-dir . --prefix figure --dpi 300`，然后 `python .../inspect_figure.py figure.svg --pdf figure.pdf --png figure.png --profile journal --report export-checks.json`。后者从 PDF 文本层核对：SVG 里每条文字都能提取到（缺字/豆腐块会漏）、最小字号是否达到该档位、是否越出页面、文字是否互相重叠、字体是否嵌入、PNG 像素是否与 DPI 吻合、是否空白。**必须实际打开 PNG/PDF 看过**再下结论；如果当前环境无法查看图片，就明确写"视觉复核未执行"，不要声称视觉正确。需要可交互预览时加 `python .../export_html.py figure.svg --out figure.html --png figure.png --pdf figure.pdf`（单文件离线 HTML，可缩放拖动并下载源文件）。

6. **局部编辑**（任务要求改已有图稿时）。先完整保留原稿与画布、ID、坐标系；只改被授权的文字、样式或元素。写 `plan.json`（`allowed_ids` 与/或 `regions`），改完后 `python .../check_edit.py 原稿.svg 新稿.svg --plan plan.json --out-dir edit-check --dpi 300`：它做结构层（未授权元素必须逐字一致）、栅格层（授权区域外差异像素必须为 0）和文本层三重比对。若源格式无法做区域差异检查，必须写明"无法证明未授权区域未被改动"。

7. **数据图表**（任务给的是源数据时）。`python .../chart.py compile spec.json --out figure.svg`，再 `python .../chart.py check spec.json figure.svg` 重新读源表逐点核对图上数值、系列数与坐标域。缺失值不得补零或插补，用独立图元标注并进图例。

8. **交付与复核**。`python .../apparatus.py evidence spec.json --out evidence.csv` 生成元素来源清单；`python .../pack_result.py --case /input/case.json --out-dir /app/output --manifest manifest.json` 按真实 `output_contract` 组装并校验 `result.json`（被引用文件必须真实存在）。最后 `python .../audit_delivery.py --out-dir /app/output --case /input/case.json --report delivery-audit.json` 做交付完整性审计：result.json 字段与 case_id、可编辑 SVG 可解析且带图层、PNG/PDF 为真实文件、被引用的路径都可读、来源清单与 GITHUB_URL.txt 是否就位；按它的 `next_actions` 补齐后再交付。把输出目录复制到空目录，用同一份 `spec.json` 重跑一次确认能复现同一张图；材料缺失、无法判断、运行失败要分别写明。交付说明里要写清：产物路径与尺寸、用了哪个渲染器与档位、视觉复核结论、以及仍然存在的限制。

## 脚本与依赖

脚本都在本 Skill 目录下（平台路径 `/skills/weekly-skill/scripts`），只依赖 Python 3.10+ 标准库；导出与真实渲染检查另需 `PyMuPDF`（缺失时回退 `fitz`）和 `Pillow`，可选 `inkscape` 或 `cairosvg`（存在时优先使用）。全部脚本均为本作品随附的本地工具，不联网、不调用外部服务。缺依赖时按 `reference/failure-checklist.md` 记录替代检查与缺口，**不要把没跑成的检查写成通过**。

| 脚本 | 作用 |
|-|-|
| `apparatus.py` | 规格 → 分层 SVG；`check` 独立自检；`evidence` 导出来源清单 |
| `chart.py` | 源数据表 → 图表 SVG；`check` 逐点回查源表 |
| `render.py` | SVG → 真实 PDF/PNG，记录渲染器、版本、尺寸与字体 |
| `inspect_figure.py` | 按目标场景档位做真实渲染检查 |
| `check_edit.py` | 局部编辑的"区域外未改动"三重证明 |
| `export_html.py` | 单文件离线 HTML 预览（缩放、拖动、下载源文件） |
| `pack_result.py` | 按 `output_contract` 组装并校验 `result.json` |
| `audit_delivery.py` | 交付完整性审计（输出目录是否齐备、路径是否可读） |
| `tests/selfcheck.py` | 用 `examples/` 跑通全链路并验证异常输入会被拒绝 |

## 修复循环的纪律

自检或渲染检查失败时：按报告里的元素 ID 与几何做**定向修复**（只改被诊断出的标签、坐标、通道或间距），修完重跑检查与渲染；**连续两次没有改善就换方案**（换方向、加分带、拆成多张图、加大画布），不要反复微调同一处。放宽语义或版式约束来"通过"检查是不允许的。

## 渲染器兼容性（已实测，务必遵守）

MuPDF/PyMuPDF 的 SVG 渲染器**不支持** `marker-end`、`stroke-dasharray`、`clip-path`。因此本 Skill 生成的图稿：箭头一律画成显式多边形，虚线一律画成同一条 `path` 里的多段 `M/L` 子路径，局部放大一律"重绘放大副本 + 自行裁剪线段"。手工改 SVG 时也不要引入这三类特性，否则导出后箭头会消失、虚线会变实线、放大框会溢出。SVG 根节点必须带物理单位的 `width/height`，且与 `viewBox` 长宽比一致，否则渲染器会留白。

## 异常处理

- **部件参数缺失**（温度、流速、规格未给）：图上不写数值，`detail` 留空，并把该元素写进 `missing` 与图注。
- **工艺描述歧义**（顺序有两种读法）：按材料主序列画，另一读法写进 `uncertainty`，不要两种都画成既定流程。
- **接口信息冲突**（两处描述的连接方向不同）：两条都列出定位与原文，主图只画材料明确支持的那条，另一条进 `missing`。
- **字体缺失**：优先用 CJK 字体链（`Noto Sans CJK SC` → `Source Han Sans SC` → `Microsoft YaHei` → `PingFang SC` → `Droid Sans Fallback`）；导出后用 `inspect_figure.py` 确认每条文字都能从 PDF 提取到。
- **导出失败**：换 `render.py --prefer` 指定渲染器；仍失败则交付 SVG 并如实写明未导出 PNG/PDF 及原因。
- **画布溢出**：`compile` 会依次尝试分带与 normal/compact/tight 三档密度；仍放不下时状态变成 `needs_more_space` 且 `font_ok=false`，此时必须**加大画布、增加分带或拆成多张图**，不要就这样交付。
- **无法定位来源**：宁可标为缺失，也不要凭领域常识补一条连接。
- **无法查看渲染结果**：在结果中写"视觉复核未执行"，不要用自检通过代替目视结论。
- **原图只有位图**：保留位图作底图 + 可编辑覆盖层，并写明无法做矢量级区域差异检查。

## 自查清单（交付前逐条确认）

1. 图上每个实体、每条连线都能在 `evidence.csv` 找到出处；缺失项在 `missing` 与图注里。
2. `check.json` 的 errors 为 0；warnings（交叉、留白、重复连线等）都有处理结论。
3. `export-checks.json` 的 errors 为 0；`compile` 的 `font_ok` 为 true，最小字号达到所用档位（如 `journal` ≥ 7 pt）。
4. 实际打开过 PNG/PDF：中文正常、箭头方向与材料一致、编号与正文顺序一致、图例与图形一致、交叉处有桥接弧、无重叠无裁切。
5. 局部编辑时 `edit-check/report.json` 的 `changed_outside` 为 0。
6. `audit_delivery.py` 的 errors 为 0；`result.json` 用的是真实 `output_contract` 的字段名与类型，`case_id` 原值保留，所有引用文件在输出目录内可读。
7. 输出目录能整体拷走并用同一份 `spec.json` 重跑出同一张图。
