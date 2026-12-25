# Revision Ledger Specification (`outputs/revision_ledger.jsonl`)

> 所属项目：`scientific-project-viewer`（方案 B · 纯追加式改稿与批注闭环账本）  
> 定位：写作端 Agent 在每次改稿、重绘图件或处理作者批注后可选追加的结构化事件日志；看板严格只读读取该文件，将“为什么这样改”和“批注执行回执”锚定到对应段落、句子与图件旁。**无此文件时，看板自动退化至方案 A（从 `outputs/INDEX.md`、`CHANGELOG.md`、`TASK_MANAGER.md`、`MANUSCRIPT-SESSION-HANDOFF.md` 提取章节级与图号级演进历史）。**

---

## 1. 文件位置与追加纪律

- **推荐路径**：`<科研项目根目录>/outputs/revision_ledger.jsonl`（同时兼容项目根目录 `revision_ledger.jsonl`）。
- **严格纯追加（Append-Only）**：UTF-8、每行一条独立 JSON 对象（JSONL）。**禁止原地改写或删除历史行**；若某条口径或改动被新版本取代，追加一条 `event_type: "supersede"` 事件引用旧 `event_id`。
- **正文零污染**：绝不向 `.md` / `.tex` 正文插入 HTML 注释或自定义锚点标记。

---

## 2. 四类事件模型

### 2.1 `revision`（正文或图件改稿事件）

```json
{
  "event_id": "evt-v37-001",
  "event_type": "revision",
  "date": "2026-12-10",
  "from_version": "v36",
  "to_version": "v37",
  "actor": "agent",
  "target_type": "paragraph",
  "file": "01_主稿/manuscript_v37.md",
  "section": "4.3",
  "figure": null,
  "anchor": {
    "quote": "pitchblende-leaner Zone B",
    "prefix": "contrast with ",
    "suffix": ", where chlorite",
    "para_index": 2
  },
  "before_snippet": "low-grade Zone B",
  "after_snippet": "pitchblende-leaner Zone B",
  "reason_tag": "审稿整改",
  "why": "去除 low-grade 主观定性，改为与 TIMA 实测口径一致的相对表述",
  "trigger": "第二轮模拟审稿 R2 硬伤整改",
  "comment_id": null
}
```

### 2.2 `comment_result`（作者批注执行回执事件）

对应工作台导出的批注包中的 `comment_id`，实现「批注 → 改稿 → 留痕回执」闭环：

```json
{
  "event_id": "evt-v38-c01",
  "event_type": "comment_result",
  "date": "2026-12-15",
  "comment_id": "cmt-20261215-01",
  "to_version": "v38",
  "resolution": "applied",
  "actor": "agent",
  "why": "已按作者批注将摘要由 241 词精简至 203 词，并消除重复 15 µm 表述",
  "ref_revision_id": "evt-v38-001"
}
```

`resolution` 取值：`applied`（已执行） | `partial`（部分执行） | `rejected`（未采纳，须在 `why` 说明证据原因） | `needs_confirm`（待作者二次确认）。

### 2.3 `decision`（已定口径 / 已废表述）

```json
{
  "event_id": "evt-v34-d01",
  "event_type": "decision",
  "date": "2026-12-07",
  "to_version": "v34",
  "actor": "author",
  "decision_kind": "guard",
  "section": "4.3",
  "figure": "Fig. 11",
  "why": "不再使用绝对“水力孤立”，统一改为测量域口径 outside the 6-connected Z-percolating cluster"
}
```

`decision_kind` 取值：`accepted`（已定案口径） | `guard`（已废表述，禁止回退）。

### 2.4 `supersede`（取代历史事件，不改写旧行）

```json
{
  "event_id": "evt-v37-s01",
  "event_type": "supersede",
  "date": "2026-12-10",
  "to_version": "v37",
  "ref_event_id": "evt-v31-009",
  "why": "经两轮盲审后移除 Fig. 11 概念图，正文定为实测 Fig. 1–10"
}
```

---

## 3. 工作台导出批注包格式（`review_comments.json`）

工作台导出的 JSON 与 Markdown 指令均携带稳定 `comment_id` 与结构化锚点：

```json
{
  "schema": "scientific-project-viewer.comments.v1",
  "project_id": "a1b2c3d4e5f6",
  "project_name": "示例论文项目",
  "base_version": "v37",
  "exported_at": "2026-12-15T19:30:00+08:00",
  "comments": [
    {
      "comment_id": "cmt-20261215-01",
      "target_type": "paragraph",
      "file": "01_主稿/manuscript_v37_zh.md",
      "content_hash": "9f8e7d6c5b4a",
      "section_id": "sec-1",
      "section_heading": "摘要",
      "para_index": 0,
      "char_start": 120,
      "char_end": 168,
      "quote": "选中原句摘录",
      "prefix": "前文上下文",
      "suffix": "后文上下文",
      "intent": "去AI味",
      "body": "这里数字过密，压到 200 词以内并把长句拆开。",
      "created_at": "2026-12-15T19:25:11+08:00"
    }
  ]
}
```

---

### v1.3.0 批注范围

保留 `scientific-project-viewer.comments.v1` 外层结构。旧版收件箱只识别段落和图件，请用新版看板与配套服务处理扩展类型。以下字段描述作者意见的位置，写作端仍需作者授权，按原 `comment_id` 回填处理结果。

| `target_type` | 位置与解释 |
| --- | --- |
| `document` | 当前文件全文，无段号 |
| `title`、`heading` | 仅论文题目或章节标题。核对 `quote` 和可选的 `previous_heading` |
| `section` | 整章或整节，含下级（`include_subsections=true`），无段号 |
| `paragraph`、`caption`、`table` | 现行稿节内段落、题注或整表，`para_index` 从 0 起 |
| `cell` | 表格段内的 `row` 和 `column` 从 0 起，行号包含表头 |
| `gap` | 插入点前的段数为 `para_index`，0 表示节首。核对前后文 `prefix`、`suffix` |
| `range`、`linked` | `points` 依次记录连续范围的两个端点，或 2 至 64 个独立位置。每处含章节、现行段号和摘录。v1.3.1 起，关联选句还保存各自的 `prefix`、`suffix`、`char_start`、`char_end`。偏移按浏览器段内正文的 UTF-16 码元计算，左闭右开，单处最多 512 码元。按用户选择顺序排列，可在同段选多句。 |
| `revision` | `baseline` 下的节内差异序号 `diff_index`，`before`、`after` 各最多 1024 字符。删除段没有现行段号 |
| `figure` | 整图或可选 `region=[x,y,width,height]`。原点在左上，横纵坐标分别以图宽、图高的万分之一计。`figure_version` 依据显示文件大小和修改时间，仅辅助提示变更 |

文件哈希、位置或对照版本失配时，导出可能标记 `needs_review=true`。实时收件箱保留原始锚点，处理前应独立核对文件、版本及摘录。无法确定位置时先向作者核实。未知类型不得按普通段落处理。

## 4. 锚定与失配原则

1. **精确锚定**：`anchor.quote`（优先结合 `prefix`/`suffix`）在现行主稿对应段落唯一命中时，标记为 `exact` 并挂到该段落。
2. **明确失配，绝不静默伪装**：若原文在后续版本已被大幅重写导致 `quote` 未命中，看板将其归入所属章节的「历史条目（原文已变）」，不会静默伪装成仍指向当前某一段。
3. **无账本降级**：当项目不存在 `revision_ledger.jsonl` 时，看板自动从 `outputs/INDEX.md`、`CHANGELOG.md`、`TASK_MANAGER.md` 和 `MANUSCRIPT-SESSION-HANDOFF.md` 抽取章节级修改原因、图件演进履历与 `v01 → vNN` 历代时间线。
