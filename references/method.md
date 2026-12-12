# 使用与方法说明

与 `SKILL.md` 同版本 1.6。`SKILL.md` 是执行时的操作指令，本文件是完整的方法说明，供核对流程、字段、限制或自查时查阅。两者冲突时以 `SKILL.md` 为准，并同步修订。

## 1. 适用场景与不适用

- 适用：生物机制图、通路图、结构关系示意图、由实际数据驱动的分类图（散点、柱状等）、保留原图的局部修改。
- 不适用：统计方法选择与数值计算、实验方案设计、海报封面等版式设计、艺术插画、论文正文写作与文献综述。任务包含这类要求时说明超出范围，只完成材料支持的部分。

## 2. 完整调用步骤

1. 读 `/input/case.json`、任务书与 `output_contract`；递归核对输入目录下的原文、附件、数据和原图；按 `environment/resources.yaml` 确认可用工具。
2. 在 `/app/work` 建立实体表、关系表和数值表，逐项记来源定位与确认状态。
3. 选路线：A 原图局部修改、B 新画机制或通路图、C 数据图。
4. 生成可编辑 SVG（命名分组、保留 `<text>` 和稳定 ID）。
5. 从同一版源稿导出真实 PNG 与 PDF，记录渲染器和参数。
6. 运行 `inspect_figure.py` 生成检查报告，读取 `checks` 中未通过项和 `skipped_checks`。
7. 科学校对（逐条对照清单）与视觉校对（整页加原始像素局部）。
8. 写 `/app/output/result.json`、来源与修改记录；被引用的证据清单在输出目录内提供可读副本。
9. 按第 8 节自查清单逐项过一遍。

## 3. 输入与输出解释

- **输入**：`case.json`（含 `case_id`、`output_contract`、材料清单）、任务书、材料文件（PDF、文本、CSV/工作表、原图）。
- **输出**：可编辑源文件（默认 `figure.svg`）、真实渲染件（`figure.png`、`figure.pdf`）、检查报告（`export-checks.json`）、证据清单副本、`result.json`。
- **`result.json`**：字段名与类型以实际 `output_contract` 为准，不套用范例键。至少能关联 `case_id`、输入标识、主结果、相对文件路径、来源与版本、运行状态、不确定性、修改记录；路径须能从输出目录直接读取。
- **状态**：使用协议允许的取值，区分完成、部分完成、材料缺失、证据无法判断、工具运行失败，并写明缺什么、受影响元素和剩余可用产物。

## 4. 关键方法

- **实体—关系清单先行**：每个元素有稳定 ID、图面标签或数值、类型、来源定位、支撑理由、确认状态；边记起点、终点、关系类型、条件、证据等级；数值记原值、单位、列、转换公式和显示精度。图稿 ID 与清单 ID 一一对应。
- **实体命名**：基因符号与蛋白名称的斜体、大小写沿用来源；带物种前缀的写法保留前缀；材料用旧名或同义名时，图面保留材料里的名称，另一名称记入证据表；同名基因与蛋白分开建 ID；复合物画成带标题的容器或单独节点并列出成员，家族成员分别建节点；权威 ID 只在材料给出时记录，不联网查询。
- **证据分级**：区分直接观察、作者模型和证据不足。核验结果与证据等级分开记录：引文已核实的关系仍可能只是作者推测。推测关系用区别于实证关系的画法并在图例单列。
- **关系语法**：每条边在图面写明关系，不只靠箭头形状区分。

| 材料用词 | 画法 | 使用条件 |
|---|---|---|
| 促进、激活、增强 | 指向目标的开口箭头，标“促进” | 材料明确正向影响 |
| 抑制、阻断 | 目标端 T 形终点，按材料标注 | 材料明确抑制作用 |
| 下调、降低 | 写明指标、变化方向和条件 | 单有表达量或活性下降的观察不足以画抑制边 |
| 磷酸化、泛素化等修饰 | 有向边，边上写材料给出的修饰类型 | 材料明确修饰 |
| 结合、相互作用、复合物形成 | 分别标注材料支持的关系原文 | 直接结合须有明确证据，一般相互作用或同属复合物不足以断定直接结合 |
| 募集、招募 | 有向边，标“募集”，方向按材料 | 材料明确募集 |
| 转运、进入、输出 | 同一实体在两个区室各画一次，实心箭头连接并标“转运”；同图另有流向时改用空心箭头 | 材料明确方向 |
| 降解 | 有向边，标“降解”，产物端写材料给出的产物 | 材料明确降解 |
| 相关、共表达 | 无头线，标“相关” | 已知有关联但没有方向，不画成调控 |
| 包含、区室 | 带标题的容器；膜用双线边界并标注 | 材料明确包含 |

- **图例与数据映射**：类别到颜色、形状、线宽、节点大小的映射只定义一次，用同一列表同时驱动图标记和图例；每个图例项记录它编码的数据列或类别；按列名读实际数据；缺失值不补。配色与冗余编码规则见 `palette.md`。
- **原图底稿转换**：PDF 原图用 `figure_to_svg.py` 转成文字仍为 `<text>` 的 SVG，并给文字和路径加稳定 ID。底稿与原页的像素差异来自字体替换，报告其比例；局部编辑以底稿为对照基准。
- **导出与渲染一致**：箭头头部与虚线优先用显式几何（部分渲染器忽略 `marker-*` 与 `stroke-dasharray`）；目标规格固定尺寸时画布写物理单位。

## 5. 工具速查

| 工具 | 用法 | 说明 |
|---|---|---|
| `figure_to_svg.py` | `python figure_to_svg.py 原图.pdf --page N [--clip x0,y0,x1,y1] --dpi 150 --out original.svg --report convert.json` | 页码从 1 起，裁切用 PDF 点。报告含 `resolution_px`、`labels`（每个文字的 ID、内容、像素包围框）、`fidelity_vs_source`（与原页的差异像素数和比例） |
| `figure_to_svg.py --measure` | `python figure_to_svg.py --measure edited.svg --dpi 150` | 量出已有 SVG 中每个文字的像素包围框，改后仅用于诊断越界。编辑前按任务授权、底稿包围框和可用空间冻结 `plan.json` 的 ID、区域、单位和分辨率，验收时沿用该计划，不得按改后框扩区 |
| `check_edit.py` | `python check_edit.py 原稿.svg 新稿.svg plan.json` | `plan` 为 `{"allowed_ids":[...],"resolution":[宽,高],"units":"px","regions":[[左,上,右,下]]}`。矩形右、下边不计入，只授权完全落在矩形内的像素。报告 `pixels` 的 `inside`、`outside`、`authorized` |
| `diagram.py` | `compile` / `check` / `publish` / `check-publish SPEC SVG` | 见第 6 节 |
| `check_points.py` | `python check_points.py 原表.csv 图.svg mapping.json`；`--example-mapping` 给出参数样式 | 只适用于无变换的线性圆点图 |
| `check_legend.py` | `python check_legend.py mapping.json 图.svg` | `mapping` 为 `{"legend":{"group":"legend","entries":[{"id":"legend-类别","label":"文字","color":"#1f77b4"}]},"marks":[{"prefix":"bar-","color_attr":"fill"}]}`。核对图例文字与颜色、标记颜色是否都在图例内、图例颜色是否都有标记。需要发现同色类别换色时，从源表独立增加顶层 `mark_entries`（标记 ID → 图例条目 ID）；不提供时报告 `scope=color_set_only`。只读 SVG 属性，不渲染 |
| `check_overlap.py` | `python check_overlap.py figure.svg [--pdf figure.pdf] [--min-font-pt 6] [--overlap-ratio 0.3] [--render-dpi 144]` | 几何位置从 SVG 逐文字实际渲染，字号优先读最终 PDF；报告文字重叠、越出画布、不可见文字和过小片段。旋转文字按外接矩形计算，可能偏保守 |
| `inspect_figure.py` | `python inspect_figure.py figure.svg --png figure.png --pdf figure.pdf --dpi 300 --report checks.json` | 报告含 `checks`、`passed`、`skipped_checks` |

`check_edit.py` 只证明该渲染器在指定分辨率下的结果，不证明浏览器显示一致，也不覆盖所有 SVG 特性；本机字体影响结果。

## 6. 关系图编译器

`diagram.py` 是标准库工具。规格字段：

- `nodes`：`id`、`label`、`evidence`
- `edges`：`id`、`source`、`target`、`type`、`label`、`evidence`，可选布尔 `feedback`
- `groups`：`id`、`label`、`evidence`、`members`（节点或子组 ID）

`type` 取 `positive influence`、`inhibition`、`flow`、`association`。ID 全局唯一，每类最多 128 项。分组是树形结构，每个成员只有一个直接父组。

- 普通有向边必须无环，并从左到右。`feedback: true` 只用于确实处在有向环中的返回边；它只影响排版，不改变起点、终点和关系类型。`association` 不参与分列和环判断，也不能标 `feedback`。
- `compile` 把边的 `label` 和 `evidence` 存在 SVG 元数据里。`publish` 在图下追加逐边可编辑文字，依次是来源、起点、关系原文、终点；无向关联两端都标“端点”。
- `check` 只接受基础图；出版稿用 `check-publish`，它核对清单文字、位置和样式，并确认基础图仍通过严格检查。
- 复杂修饰、多重归属、定位和证据差异不要压成这四种关系，改写命名分组 SVG。

## 7. 限制

- 脚本只提供文件级证据，不能替代科学判断、视觉校对或平台评分。
- `check_legend.py` 的图例条目必须位于指定 `<g>` 内，SVG ID、条目 ID 和 JSON 对象键必须唯一。色样取显式 `fill`，无填充（包括 `fill="none"`）时取 `stroke`。可在映射顶层加入 `"mark_entries":{"bar-17":"legend-类别"}`。从源表的行 ID 和类别独立生成此对象，生成时检查行 ID 唯一，不得从成图或绘图循环回填。键必须恰好覆盖 `marks` 选中的所有标记，值必须引用已声明条目。`scope=per_mark` 逐项比较标记的 `color_attr` 和该条目的预期颜色。同色类别无法单凭颜色区分。省略 `mark_entries` 时 `scope=color_set_only` 仅核对图例和颜色集合，类别换色仍可通过。两种模式均不核对数值或渲染效果。
- `check_overlap.py` 的几何位置来自 SVG 的逐文字实际渲染，字号优先来自最终 PDF 文字层；旋转或紧排文字按外接矩形计算，可能误报。SVG 转换器不支持的字体或透明属性会使检查失败而非默默通过。
- 渲染器差异：无单位或 px 画布存在 CSS 像素与用户单位按 1pt 两种约定；部分渲染器会忽略箭头标记与虚线；字体可能被替换。
- 位图无法恢复为可编辑图层；只有位图时新增内容放独立组，并报告原元素不可编辑的缺口。
- PDF 底稿与原页不是逐像素一致，差异比例以报告为准。
- OCR 只能辅助定位；嵌入图、扫描页、上下标与符号须查看实渲染页。
- 平台预算有限，应尽早保存可交付物，再逐步改进。

## 8. 失败处理与自查

失败处理：

- 材料缺失、相互矛盾、只能推测：分别记录并写入不确定性，不用领域常识补成事实。
- 导出失败：保留已成功的文件，记录工具与报错；必要时更换渲染器或改用显式几何。
- 依赖缺失：记录替代检查与未检项，不把未检查项写成通过。
- 检查失败：优先修源稿并重导；超出预算时保留部分交付并准确标注未完成项。

提交前逐项确认：

- 每个元素 ID 都能在源文件中找到，并能回查到来源定位。
- 每条边的方向、符号类型与材料一致；抑制符号落在目标端；修饰和转运的表达与材料一致。
- 跨膜实体落在膜边界上，区室归属与来源一致。
- 图例项、顺序、配色与数据表分类一一对应；每个图例项有编码依据。
- 文字无重叠、无越界、无过小片段，`check_overlap.py` 报告 `ok` 为 true。
- 数值与单位和来源一致；缺失未补值；未做材料未要求的统计。
- 渲染件中箭头、抑制符号、虚线与文字真实可见，无裁切、遮挡、缺字。
- 局部修改的检查报告 `ok` 为 true 且 `outside` 为 0。
- 导出检查报告无未通过项，`skipped_checks` 已说明。
- `result.json` 字段齐全、路径可读、状态诚实。

## 9. 版本与维护

- 当前版本 1.6。修订规则时同步更新 `SKILL.md` 与本文件，并重跑一次 `inspect_figure.py` 自检。
- 依赖：Python 3.10+；`diagram.py`、`check_points.py`、`check_legend.py` 仅用标准库；`figure_to_svg.py`、`check_edit.py`、`check_overlap.py`、`inspect_figure.py` 需要 PyMuPDF（导入名 `pymupdf` 或 `fitz`）和 Pillow（需支持 `Image.Resampling`），`check_edit.py` 另需 lxml。脚本不联网、不安装依赖、不修改图稿。
- 参考：SBGN Activity Flow 的终端语义、PathVisio GPML 的实体类型与线型词汇、mEPN 的边上文字标注、Okabe–Ito 配色。均为公开资料，本工具只借用概念，不实现也不输出这些格式。
