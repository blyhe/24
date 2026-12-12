# 规格（spec.json）字段说明

本文件是 `scripts/apparatus.py` 与 `scripts/chart.py` 的输入约定。所有字段名区分大小写；不允许出现未列出的字段（自检会报错）。

## 装置图 / 流程图 / 技术路线图：apparatus-spec/1

```json
{
  "schema": "apparatus-spec/1",
  "meta": {
    "title": "图 1 连续流反应装置示意图",
    "subtitle": "可选副标题",
    "direction": "auto | LR | TB",
    "bands": 3,
    "canvas": {"width": 180, "height": 120, "unit": "mm"},
    "legend": "auto | none",
    "notes": ["图注文字，逐条显示在图下方"]
  },
  "nodes": [
    {
      "id": "reactor",
      "label": "恒温反应器",
      "kind": "vessel",
      "detail": "80 ℃ · 30 min",
      "tag": "A",
      "step": 3,
      "group": "g1",
      "evidence": "方法 2.1 第 3 句",
      "x": 0, "y": 0, "w": 0, "h": 0, "rank": 0, "order": 0
    }
  ],
  "edges": [
    {
      "id": "e1",
      "from": "feed",
      "to": "pump",
      "flow": "material",
      "label": "原料液",
      "evidence": "方法 2.1 第 1 句：储液瓶经管路连接恒流泵入口",
      "recycle": false,
      "from_side": "R",
      "to_side": "L",
      "via": [[120, 300]],
      "label_pos": 0.5
    }
  ],
  "groups": [{"id": "g1", "label": "进料与反应单元", "members": ["feed", "pump"], "evidence": "方法 2.1"}],
  "insets": [{"id": "z1", "label": "局部放大：接口对齐", "members": ["reactor", "cond"], "scale": 1.8, "evidence": "方法 2.1"}],
  "missing": [{"id": "e9", "reason": "材料未给出泵与反应器之间的管径"}]
}
```

### meta

| 字段 | 必填 | 说明 |
|-|-|-|
| `title` | 是 | 图题 |
| `subtitle` | 否 | 副标题 |
| `direction` | 否 | `auto`（默认，比较 LR/TB、分带与密度后自动选）、`LR`、`TB` |
| `bands` | 否 | 每个分带包含的层数；给出后固定，否则自动比较 |
| `density` | 否 | `normal` / `compact` / `tight`；给出后固定，否则自动比较 |
| `canvas` | 否 | 目标物理尺寸；给出后工具会整体缩放并保证 viewBox 长宽比与之一致 |
| `min_font_pt` | 否 | 最终导出尺寸下要求的最小字号，默认 7.0；不达标时编译状态为 `needs_more_space` |
| `legend` | 否 | `auto`（默认）或 `none` |
| `notes` | 否 | 图注数组 |

### 校验的两种严重级别

`validate_spec` 返回 `errors` 与 `warnings`：

- **errors（编译中止）**：schema 不对、ID 非法或重复、`kind`/`flow` 不在规范内、连线端点不存在、字段类型错误、自环、分组成员非法。
- **warnings（编译只告警，仍出图）**：未知字段、缺少 `evidence`、同名部件未用 `tag` 区分、步骤编号不连续或与流向矛盾、来源标注为缺失但未登记到 `missing`、分组成员不一致。

这样设计是为了让 Agent 不会因为少写一个出处就拿不到任何图稿；`check` 阶段会把 warnings 全部按错误报告，必须清零后才算合格。

### nodes

| 字段 | 必填 | 说明 |
|-|-|-|
| `id` | 是 | 稳定 ID，`[A-Za-z0-9_.-]{1,64}`，图上元素 ID 为 `node-<id>` |
| `label` | 是 | 原文名称，保持来源大小写与写法 |
| `kind` | 是 | 见 `glyphs-and-legend.md` 的节点类型表 |
| `detail` | 否 | 参数/条件，可为空；材料未给就留空 |
| `tag` | 条件 | 同名部件必须用 `tag` 区分（如两台泵标 A/B） |
| `step` | 条件 | 步骤编号，整数，从 1 连续；沿有向边必须递增 |
| `group` | 否 | 所属分组 ID，必须与 `groups.members` 一致 |
| `evidence` | 是 | 出处定位；写"未说明/缺失"时必须同时写进 `missing` |
| `x` `y` `w` `h` | 否 | 显式坐标/尺寸（设计稿 px），给出后覆盖自动布局 |
| `rank` `order` | 否 | 强制层级与层内顺序 |

### edges

| 字段 | 必填 | 说明 |
|-|-|-|
| `id` | 是 | 图上元素 ID 为 `edge-<id>` |
| `from` `to` | 是 | 端点节点 ID；箭头永远画在 `to` 一侧 |
| `flow` | 是 | 见 `glyphs-and-legend.md` 的流向类型表 |
| `label` | 否 | 线上的说明文字 |
| `evidence` | 是 | 出处定位，方向依据要写清楚 |
| `recycle` | 否 | `true` 表示回流/循环边，不参与分层，自动绕行 |
| `from_side` `to_side` | 否 | 强制端口所在侧 `L/R/T/B` |
| `via` | 否 | 强制经过的点 `[[x,y],...]`，用于手工指定通道 |
| `label_pos` | 否 | 标签在折线上的位置 `(0,1)` |

### groups / insets / missing

- `groups`：分组外框。成员跨带或与其他分组/非成员节点重叠时，工具自动改用"左侧色条 + 图例"表示，并在 warnings 中说明。
- `insets`：局部放大。工具在放大框内重绘成员节点与相关连线，线段自行裁剪；放大框尺寸自动受主图尺寸约束。
- `missing`：材料未说明或前后冲突的元素，必须写 `id` 与 `reason`，会自动追加为图注。

## 数据图表：chart-spec/1

```json
{
  "schema": "chart-spec/1",
  "meta": {"title": "图 2 收率对比", "subtitle": "", "x_label": "温度 (℃)", "y_label": "收率 (%)", "notes": []},
  "chart": {
    "type": "bar | grouped_bar | line | scatter",
    "x": "temperature",
    "group": "group",
    "y": ["yield_pct", "byproduct_pct"],
    "series_labels": {"yield_pct": "目标产物收率"},
    "y_min": 0, "y_max": 100,
    "value_labels": true
  },
  "data": {"file": "data.csv"},
  "evidence": "数据表 data.csv 第 2-7 行"
}
```

- `x` 为分类列（bar/grouped_bar/line）或数值列（scatter）；`group` 可选，用于给分类加前缀（如 `A·25`）。
- `y` 为一个或多个数值列；`scatter` 只支持单列。
- 缺失值（空、`NA`、`-`）不会被补零或插补，图上用独立图元标注并写入图例。
- `check` 会重新读取数据文件，逐点核对图上 `data-value`、系列数与坐标域。
