# 最小调用示例

以下输入和输出都是**示例**，用来说明接口和完整流程，不是正式案例结果。

## 输入（虚构演示材料）

`notes.txt`：

```text
示例材料（非正式案例）：第 1 行“信号 A 促进响应 B”。
```

`spec.json`：

```json
{"nodes":[{"id":"a","label":"信号 A","evidence":"notes.txt:1"},{"id":"b","label":"响应 B","evidence":"notes.txt:1"}],"edges":[{"id":"e","label":"促进","source":"a","target":"b","type":"positive influence","evidence":"notes.txt:1"}]}
```

## 调用

```powershell
python diagram.py compile spec.json figure.svg
python diagram.py check spec.json figure.svg
python inspect_figure.py figure.svg --png figure.png --pdf figure.pdf --dpi 300 --expect-id node-a --report checks.json
```

导出 PNG 和 PDF：用 Inkscape 时执行 `inkscape figure.svg --export-area-page --export-dpi=300 --export-filename=figure.png` 和 `inkscape figure.svg --export-area-page --export-filename=figure.pdf`；没有 Inkscape 时用 PyMuPDF 把 SVG 经 `convert_to_pdf()` 转成 PDF，再从 PDF 按 300 DPI 渲染 PNG。

## 示意输出

- `figure.svg`：可编辑双节点图，含 `node-a`、`node-b`、`edge-e` 三个命名分组，文字保留为 `<text>`。随包附带的 [example-figure.svg](example-figure.svg) 就是这一份示例输出。
- `figure.pdf`：单页，360 × 148 pt，可提取文字“信号 A”“响应 B”。
- `figure.png`：300 DPI，尺寸与画布一致。
- `checks.json`：`passed` 为 true，15 项检查无未通过项，`skipped_checks` 为空。
- `result.json`：按随案 `output_contract` 填写；本示例没有真实合同，只示意应能关联 `case_id`、输入、主结果、相对路径、来源、运行状态、不确定性和修改记录。

PNG 和 PDF 是二进制文件，不随包提供；按上面的命令可以重新生成。

## 局部修改的示例

原图是 PDF 时，先转底稿再改一处文字：

```powershell
python figure_to_svg.py 原图.pdf --page 1 --dpi 150 --out original.svg --report convert.json
# 编辑前按任务授权、原框和相邻受保护元素冻结 plan.json，再编辑得到 edited.svg。
# 以下量测仅用于诊断。
python figure_to_svg.py --measure edited.svg --dpi 150
python check_edit.py original.svg edited.svg plan.json
python check_overlap.py edited.svg --pdf edited.pdf --min-font-pt 6 --render-dpi 144
```

冻结计划的 `regions` 只含预先授权的区域，`allowed_ids` 只列获准修改的文字 ID，`resolution` 用 `convert.json` 的 `resolution_px`，`units` 为 `px`。通过标准是 `ok` 为 true 且 `pixels.outside` 为 0。
