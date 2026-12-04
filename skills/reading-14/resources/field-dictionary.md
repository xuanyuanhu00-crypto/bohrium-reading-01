# 字段字典：nanopub-extract 断言条目

每条断言是一个 JSON 对象。`必需` = 机检 E1 强制；`条件必需` = 特定条件下必须有；`可空` = 材料未提供时填 null 并在 uncertainty 说明。

| 字段 | 类型 | 必需性 | 定义与填写规则 |
|---|---|---|---|
| id | string | 必需 | `NP-<case_id或paper>-A<三位序号>`，如 `NP-case01-A001`。全文件唯一，追加不重排。 |
| statement | string | 必需 | 一句话断言，只含一个可判真假命题。语言同论文正文（英文论文用英文，附录可附中译，不得用翻译替代原文断言）。保留原文限定词与强度措辞。 |
| statement_lang | string | 可空 | `en` / `zh` / 其他 ISO 代码。 |
| subject | object | 必需 | `{text, type}`。text 为断言主体（材料/方法/体系/数据集……），type ∈ `material, method, metric, dataset, device, organism, concept, other`。 |
| relation | string | 必需 | 受控词表，见 relation-vocabulary.md。方向：subject 是关系的发出方。 |
| object | object | 必需 | `{text, value, unit}`。text 为客体或属性值表述；数值型断言必须填 value（number）与 unit（string，无单位填 null）。 |
| qualifiers | object | 条件必需 | `{conditions, population_or_scope, method_context}`。凡证据中存在的实验条件、体系范围、方法前提，凡影响断言真假边界者，必须保留；无则整个对象可省。 |
| strength | object | 必需 | `{level, source_wording}`。level ∈ `established, suggestive, speculative`；source_wording 抄录原文强度措辞（如 "demonstrate"/"suggest"/"有望"）。判定规则见 assertion-rules.md §4。 |
| evidence | array | 必需（≥1） | 见下表。 |
| provenance | object | 必需 | `{paper_title, authors, year, journal, doi, version, source_file, extraction}`。来自论文首页/PDF 元数据；确认不了的填 null。 |
| confidence | object | 必需 | `{level, basis}`。level ∈ `high, medium, low`；basis 一句话说明依据（如"直接证据＋机检通过"／"仅间接证据"）。 |
| flags | array | 可空 | 机读标记：`no_direct_evidence`、`conflict_with_<A00X>`、`figure_only_evidence`、`unverified_metadata` 等；无则空数组。 |

## evidence 条目

| 字段 | 类型 | 必需性 | 定义与填写规则 |
|---|---|---|---|
| quote | string | 必需 | 从 pages.json 逐字复制的最小充分片段（通常 1–3 句，≤600 字符；超过触发 W1 需能解释）。不得改写、不得跨段拼接（跨段用多个 evidence 条目）。 |
| page | integer | 必需 | 引文所在 PDF 页码（1 起，按 pages.json 的 page 字段）。 |
| section | string | 建议 | 引文所在章节号或名称（如 "3.2"、"Abstract"）；不确定填 null。 |
| locator | object | 建议 | `{start, end}`，locate_evidence.py 返回的原始页文本偏移。有机检 E2 复核，填错会被判 error。 |
| support | string | 必需 | `direct` / `indirect`。indirect 必须填 note。 |
| note | string | 条件必需 | support=indirect 时写推论链一句话；direct 时可省。 |

## provenance 条目

| 字段 | 填写规则 |
|---|---|
| paper_title | 首页标题逐字。 |
| authors | 全部作者，按原文顺序，字符串数组。作者过多（>20）可全列或前 20 加 "et al." 标注。 |
| year | 整数，正式发表年优先，预印本用预印本年并在 version 注明。 |
| journal | 期刊/会议/预印本平台名；无法确认填 null。 |
| doi | 论文页面上印刷的 DOI；无印刷 DOI 填 null，不得凭记忆补。 |
| version | `published` / `preprint` / `accepted` / `unknown`。 |
| source_file | 输入 PDF 文件名。 |
| extraction | `{extractor, n_pages}`，来自 pages.json 头部。 |

## 顶层文件 work/nanopubs.json

```json
{
  "skill": "nanopub-extract",
  "case_id": "<case.json 的 case_id>",
  "source_file": "<PDF 文件名>",
  "run_status": "in_progress|success|partial|cannot_judge|refused",
  "assertions": [ /* 断言条目 */ ],
  "not_reported": ["任务要求但材料未提供的内容"],
  "uncertainty": ["无法判断项及原因"],
  "change_log": ["何时因何修改了哪些断言（如机检后降级 A003 强度）"]
}
```
