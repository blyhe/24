# 使用与方法说明

本文件面向"拿到材料要出一张可复核图稿"的使用者（人或 Agent）。配套：`SKILL.md`（主流程）、`reference/spec-schema.md`（字段）、`reference/glyphs-and-legend.md`（图元规范）、`reference/failure-checklist.md`（失败处置）、`examples/`（示例输入）。

## 1. 适用场景

- **装置结构**：从装置清单、装配说明或方法段落抽取部件与接口，画出单元装置的结构与装配关系（储罐、泵、塔、换热器、探头等形态化部件）。
- **步骤顺序**：把工艺描述转成带编号的流程图，表达主序列、并行支路、循环回流与终止条件。
- **材料流向**：用箭头、线型与颜色表达物料、能量、信息流向，含分流合流、回流与废料出口。
- **技术路线**：把研究内容划分为阶段与里程碑，画出阶段目标、方法手段、输入输出与依赖。
- **数据图表**：按源数据表逐点映射出柱状图、分组柱状图、折线图或散点图。
- **局部编辑**：在已有图稿上只改指定元素，并证明授权范围之外没有变化。
- **生物来源材料**：基因、蛋白、复合物、代谢物等实体，以及用 `groups` 表达的区室（细胞质、细胞核等）。

不适用：数据分析与数值拟合、论文排版与期刊格式适配、需要凭空设计装置或干预方案的任务。

## 2. 环境与依赖

- Python 3.10+；`apparatus.py`、`chart.py`、`check_edit.py`、`pack_result.py`、`export_html.py`、`audit_delivery.py` 只用标准库。
- 导出与真实渲染检查需要 `PyMuPDF`（或 `fitz`）与 `Pillow`；`render.py` 在可用时优先使用 `inkscape` 或 `cairosvg`。
- 安装：`python -m pip install PyMuPDF Pillow`（可选 `cairosvg`）。
- 脚本路径以本 Skill 目录为基准；平台安装路径为 `/skills/weekly-skill/scripts`。

## 2.1 检查档位（`inspect_figure.py --profile`）

| 档位 | 最小字号 | 建议 DPI | 场景 |
|-|-|-|-|
| `journal` | 7.0 pt | 300 | 期刊论文 |
| `conference` | 7.0 pt | 300 | 会议论文 |
| `thesis` | 7.0 pt | 300 | 学位论文 |
| `grant` | 7.5 pt | 300 | 基金申请 |
| `preprint` | 7.0 pt | 300 | 预印本 |
| `report` | 8.0 pt | 200 | 技术报告 |
| `poster` | 10.0 pt | 200 | 学术海报 |
| `presentation` | 11.0 pt | 150 | 汇报幻灯片 |
| `default` | 7.0 pt | 300 | 通用 |

这些阈值是本 Skill 的自检门槛，参考常见出版与汇报实践，**不代表任何期刊或会议的官方要求**。渲染时用同一档位的 DPI，否则像素核对会报不一致。

## 3. 完整调用步骤

以"把一段装置描述画成图"为例：

```bash
S=/skills/weekly-skill/scripts
# 1) 写结构化中间表示（人工或 Agent 依据材料填写）
$EDITOR spec.json
# 2) 编译成可编辑 SVG + 几何侧车
python $S/apparatus.py compile spec.json --out figure.svg
# 3) 独立自检（errors 必须为 0）
python $S/apparatus.py check spec.json figure.svg --report check.json
# 4) 导出真实 PDF/PNG
python $S/render.py figure.svg --out-dir . --prefix figure --dpi 300
# 5) 按目标场景档位做真实渲染检查
python $S/inspect_figure.py figure.svg --pdf figure.pdf --png figure.png --profile journal --report export-checks.json
# 6) 导出来源清单
python $S/apparatus.py evidence spec.json --out evidence.csv
# 7) 可选：单文件离线 HTML 预览
python $S/export_html.py figure.svg --out figure.html --png figure.png --pdf figure.pdf
# 8) 按案例协议组装 result.json
python $S/pack_result.py --case /input/case.json --out-dir . --manifest manifest.json
# 9) 交付完整性审计（errors 必须为 0）
python $S/audit_delivery.py --out-dir . --case /input/case.json --report delivery-audit.json
```

预算紧张时，先只跑第 2、4、6、8 步拿到完整交付，再回头补自检与打磨（见 `SKILL.md` 的"最小可用闭环"）。

局部编辑：

```bash
python $S/check_edit.py original.svg edited.svg --plan plan.json --out-dir edit-check --dpi 300
```

数据图表：

```bash
python $S/chart.py compile spec.json --out figure.svg
python $S/chart.py check spec.json figure.svg --report chart-check.json
```

## 4. 输入输出解释

**输入**：`case.json`（`case_id`、`output_contract`、材料清单）、`task.md`、实际材料文件。材料是唯一事实来源，文件名与标签只作线索。

**输出**（建议都放在输出目录）：

| 文件 | 说明 |
|-|-|
| `figure.svg` | 分层可编辑源文件；图层 `layer-background/groups/edges/nodes/labels/insets/legend/title`，元素 ID 为 `node-<id>`、`edge-<id>`、`label-<id>`、`group-<id>`、`inset-<id>`，并带 `data-evidence`、`data-route`、`data-box` 等可复核属性 |
| `figure.layout.json` | 几何侧车：节点框、走线、端口、图例与放大框位置、候选方案评分 |
| `figure.pdf` / `figure.png` | 真实渲染件 |
| `figure.render-record.json` | 渲染器、版本、DPI、页面尺寸、字体清单 |
| `check.json` | 规格与几何自检报告 |
| `export-checks.json` | 真实渲染检查报告 |
| `evidence.csv` | 元素 → 出处清单 |
| `result.json` | 按 `output_contract` 组装的结果 |

`result.json` 以案例实际 `output_contract` 的字段名与类型为准，不要套用固定协议；`pack_result.py` 会逐字段填充、对不上的字段留空并列入 `unfilled_fields` 报告。

## 5. 关键方法

1. **结构化中间表示**：先写"实体—连接—步骤—流向"四类事实，再布图。节点与连线都强制带出处，材料没说清的连接进 `missing` 而不是画成既定事实。
2. **确定性布局**：拓扑分层 → 重心法减少交叉 → 自动比较 LR/TB、分带数与 normal/compact/tight 三档密度（优先保证最小字号达标）→ 网格 A\* 正交避障走线 → 标签避让（含尽量不遮挡其他连线）→ 图例/放大框自动选址 → 交叉处画桥接弧。相同 `spec.json` 必然得到相同图。
3. **字号守卫**：编译会算出最终导出尺寸下的最小字号并与 `meta.min_font_pt`（默认 7.0）比较；不达标时状态为 `needs_more_space` 且 `font_ok=false`，要求加大画布、增加分带或拆图，而不是把字缩到看不清。
4. **渲染器兼容输出**：箭头用显式多边形、虚线用多段 `M/L`、放大框用重绘 + 几何裁剪，避开 MuPDF 不支持的三类特性；根节点物理尺寸与 `viewBox` 长宽比严格一致。
5. **三级独立校验**：
   - 规格层：字段、来源完整性、同名部件区分、步骤编号连续且沿流向递增、回路必须标 `recycle`。分 errors（阻断编译）与 warnings（编译只告警、check 报错）两级。
   - 几何层：独立解析 SVG，核对端点、箭头落点、连线不穿节点、节点/标签不重叠不越界、图例覆盖全部实际类型，并统计交叉数、重复连线与留白比例。
   - 渲染层：按档位从 PDF 文本层核对每条文字可提取、最小字号、越界与重叠、字体嵌入；从 PNG 核对像素尺寸与空白。
6. **局部编辑三重证明**：结构层（未授权元素逐字一致）、栅格层（授权区域外差异像素为 0）、文本层（文本增删都落在授权元素内）。
7. **图例与图形同源**：图例条目由实际用到的流向与节点类型生成，条目数与图形一致。
8. **色盲友好**：流向颜色取 Okabe-Ito 色板，并同时用线型与箭头形状区分，不只依赖颜色。
9. **交付审计**：`audit_delivery.py` 检查 result.json 字段与 case_id、可编辑 SVG 可解析且带图层、PNG/PDF 为真实文件、被引用路径可读、来源清单与 GITHUB_URL.txt 是否就位。

## 6. 限制

- 只表达材料已有内容，不判断方案合理性，不补造部件、连接或数值。
- 布局是确定性的正交布线，不追求"最美"；极端复杂（>30 节点）时建议分面或拆成多张图。
- 文字宽度按字符类别估算，真实宽度以 `inspect_figure.py` 的渲染测量为准。
- 局部编辑的栅格层证明依赖渲染器一致性；跨渲染器比较不成立。
- `chart.py` 只支持 bar / grouped_bar / line / scatter；其他图型需直接写 SVG 并自行核对。

## 7. 失败处理

按 `reference/failure-checklist.md` 逐项处置。原则：导出失败就只交付已成功的部分并说明；材料缺失就进 `missing` 与图注；无法证明的结论不写成"已验证"。`status` 用 `ok / partial / failed`，并在 `uncertainty` 写清限制。

## 8. 自查方法

1. `check.json` 的 errors 为 0；warnings（交叉、留白、重复连线）都有处理结论。
2. `export-checks.json` 的 errors 为 0，所用档位的最小字号达标。
3. 实际打开 PNG/PDF 逐项看：中文、箭头方向、编号顺序、图例一致、交叉处有桥接弧、无重叠无裁切。**无法查看时写"视觉复核未执行"，不要声称视觉正确。**
4. 局部编辑时 `edit-check/report.json` 的 `changed_outside` 为 0。
5. 把输出目录复制到空目录，用同一份 `spec.json` 重跑，确认复现同一张图。
6. 修复失败时按报告里的元素 ID 定向修复；连续两次没有改善就换方案（换方向、加分带、拆图、加大画布），不要放宽约束来"通过"。
7. 一键回归：`python tests/selfcheck.py`（离线，用 `examples/` 跑通全链路并验证异常输入被拒绝）。

## 9. 版本与维护

- 版本 1.2；脚本与文档同版本发布。
- 修改图元规范或布局策略时，同步更新 `reference/glyphs-and-legend.md` 与本文件。
- 已知改进方向：自动分面（内容过密时拆成多面板）、非正交曲线走线、更多图表类型、Draw.io/Excalidraw 互操作。
