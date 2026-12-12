# 示例输入（均为示意，非正式案例）

本目录的输入与数据**全部为自拟示例**，仅用于说明接口与完整调用流程，**不代表任何真实实验条件、真实工艺或真实研究方案**，也不冒充正式案例结果。

| 文件 | 用途 |
|-|-|
| `example-apparatus.json` | 装置图：部件、接口、物料/能量/信息/控制/回流流向、分组与局部放大 |
| `example-flow.json` | 步骤流程图：步骤编号、并行支路、回流与终止条件 |
| `example-route.json` | 技术路线图：阶段、里程碑、输入输出与依赖 |
| `example-chart.json` | 数据图表规格（分组柱状图，含缺失值） |
| `example-chart-data.csv` | 示例数据表（末行含缺失值） |

## 运行

```bash
S=../scripts
python $S/apparatus.py compile example-apparatus.json --out ../work/example-apparatus.svg
python $S/apparatus.py check   example-apparatus.json ../work/example-apparatus.svg
python $S/apparatus.py evidence example-apparatus.json --out ../work/example-apparatus.evidence.csv

python $S/apparatus.py compile example-flow.json  --out ../work/example-flow.svg
python $S/apparatus.py compile example-route.json --out ../work/example-route.svg

python $S/chart.py compile example-chart.json --out ../work/example-chart.svg
python $S/chart.py check   example-chart.json ../work/example-chart.svg

python $S/render.py ../work/example-apparatus.svg --out-dir ../work --prefix example-apparatus --dpi 300
python $S/inspect_figure.py ../work/example-apparatus.svg --pdf ../work/example-apparatus.pdf --png ../work/example-apparatus.png --dpi 300
```

## 示意输出

示意输出是"可编辑 SVG + 真实 PDF/PNG + 检查报告 + 来源清单"。这些文件由上述命令现场生成，不随 Skill 提交，也不得被当作正式案例结果引用。
