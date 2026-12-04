# 抽取中间格式（模型写出，脚本消费）

模型分批阅读 `corpus.json` 的段落，产出两个 JSONL 文件（每行一个 JSON 对象，UTF-8）。字段名与拼写必须严格一致，否则下游脚本报错。每批 15–25 个段落，写完一批立即落盘。

## entities.jsonl

```json
{"name": "ZnI2", "type": "Material", "aliases": ["zinc iodide", "ZnI₂"], "attributes": {}, "evidence": [{"source_id": "S1", "paragraph_id": "p-0007", "quote": "the ZnI2 additive was dissolved in 1 M ZnSO4"}], "note": ""}
```

- `name`（必填）：原文写法，取最完整形式。
- `type`（必填）：见 `entity-types.md` 的 10 类。
- `aliases`（可选数组）：文中出现的缩写/大小写/全简称变体；文中给出"全称（缩写）"定义时，引文必须覆盖定义句。
- `attributes`（可选对象）：关键属性（单位、版本、浓度等），是防止错误合并的依据。
- `evidence`（必填，≥1 条）：`source_id` ∈ {S1, S2}；`paragraph_id` 为语料中的 JATS 段落 ID（**不是 PDF 页码**）；`quote` 逐字复制自该段落（允许截取子串，不得改写、翻译或补全；行内公式/上下标按语料的线性化形式照抄）。
- `note`（可选）：如"该结论为转述他人工作"。

## relations.jsonl

```json
{"type": "outperforms", "subject": "Zn-I2 cell with SSE", "object": "Zn-I2 cell with aqueous electrolyte", "conditions": "capacity retention after 500 cycles, 1 M electrolyte, 25 C", "source_role": "author_claim", "evidence": [{"source_id": "S2", "paragraph_id": "p2-0013", "quote": "the SSE cell retained 91% capacity after 500 cycles, versus 62% for the aqueous counterpart"}], "note": "数值比较的方向和条件须人工回查"}
```

- `type`（必填）：见 `relation-vocabulary.md` 的 10 类。
- `subject` / `object`（必填）：实体的 `name` 或其 alias，必须与 entities.jsonl 中某条对应；否则 build 报错。
- `conditions`（必填可空串）：比较/数值结论的适用条件；无条件信息时如实留空，不得编造。
- `source_role`（必填）：`author_claim`（作者自述）或 `citation_report`（转述他人工作）。
- `evidence`（必填，≥1 条）：同上，逐字。
- 对 `outperforms/uses/extends/evaluates_on/measures/applies_to/supports/contradicts`，优先在有向证据中同时填写 `subject_span`、`relation_span`、`object_span`，三者必须是 quote 的逐字子串，分别匹配边主体、关系谓词和客体，并按该顺序出现。例如 quote `"Method A outperforms Method B"` 对应 `"subject_span":"Method A"`、`"relation_span":"outperforms"`、`"object_span":"Method B"`。未填时脚本仅对明确的 A-relation-B 语序做保守判断；方向存疑会产生 W4，明确反向会产生 E8。

## conflicts.jsonl（可选）

```json
{"topic": "cycling stability of Zn-I2 chemistry", "refs": [], "note": "S1 报告 500 圈后保持率 62%，S2 引述早期工作称 300 圈失效；条件不同，未合并", "sources": ["S1", "S2"]}
```

用于登记源内/源间冲突与无法裁决项。`refs` 可填节点/边 ID（build 前未知可留空，由 note 说明）。

## 常见错误（脚本会拒绝）

- 引文改写、翻译、补全（verify E1 失败）。
- paragraph_id 抄写错误或不属于该 source（verify E2）。
- subject/object 未在 entities.jsonl 中抽取（build ERROR：先补抽实体再建边）。
- 类型越出受控词表（verify E4）。

## 同名条目的 uid 约定

同一篇或跨篇出现**完全相同 name** 的多条实体（如两篇各自的 "25 C" Condition）是合法的；脚本内部按文件顺序赋予 uid（第 2 条起为 `name#2`、`name#3`…）以区分，不会自动合并。关系的 subject/object 引用重名实体时脚本报歧义错误，此时应把实体名写得更具体（如 "25 C (S1 protocol)"）后再建边；decisions.jsonl 引用重名条目时同样使用 uid。
