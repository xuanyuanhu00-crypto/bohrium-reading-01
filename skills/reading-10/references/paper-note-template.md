# 结构化文献笔记模板

`paper-note.md` 将共同的证据表与所选模式的结论写在同一份文件。无关栏目可省略。

```markdown
# 文献题名与所读范围

- 研究问题、模式、阅读预算
- 文献标识、DOI 状态、输入父包和完成状态

## 与问题最相关的发现

| 主张 ID | 类型 | 陈述及适用条件 | 原文证据 ID 与定位 | 尚待核查之处 |
| --- | --- | --- | --- | --- |

## 模式输出

筛选写相关性和精读建议。精读写材料、工艺、结构、性能及实验链。探索写竞争解释、证据缺口、迁移边界及可区分解释的观测。可附一项由研究者自行选择的复述或迁移题。

## 未报告项与检索范围

任务要求但原文未报告的结果逐项写入 `paper-note.json` 顶层 `not_reported`：`topic` 写缺失结果，`search_scope` 写实际检查过的章节、表格或全文，`document_ids` 和可选 `evidence_ids` 回链检索材料。未报告不等于数值为零，也不得用表内推算值替代原文明确报告值。

## 解析警告与核对

保留上游问题、位置、影响范围、是否回查及仍未知的部分。
```

`paper-note.json` 使用 [JSON Schema](paper-note.schema.json)。它保留公共包的 `schema_version`、`bundle_id`、`run`、`documents`、`evidence`、`claims`、`artifacts` 和 `issues`，并可含结构化 `not_reported`。新增 `note.mode`、`note.sections`，可选 `research_question` 与 `time_budget_minutes`。每个章节以 `claim_ids` 引用包内主张。输入存在数据包时，在 `run.parent_bundle_ids` 记录其标识，沿用原证据定位、原文和创建运行标识。

DOI 检查结果使用 `metadata.doi` 对象。已有记录原样沿用。直接从页图读到候选值时填写 `status: unverified`、裸 DOI 值 `value`，并在 `observations` 中记录来源、方法与可用定位。对照权威出版信息确认文献身份后，才使用 `verified`。

| `epistemic_kind` | 公共 `kind` | 发布与审核边界 |
| --- | --- | --- |
| `direct_observation` | `author_reported` | 指文献报告的测量、图表或直接观察，链接原始证据。 |
| `author_interpretation` | `author_reported` | 明确作者所作解释，链接出处与限制。 |
| `ai_inference` | `researcher_inference` | 模型基于证据提出的解读，保留支持、限定或背景证据。 |
| `human_insight` | `researcher_inference` | 研究者实际提出且确认的认识，填写 `human_input.source_ref` 和 `confirmed: true`。 |
| `unverified_hypothesis` | `proposed` | 候选假设，保留 `unreviewed`。可在证据不足时带空 `evidence_links`。 |

`verified` 需要支持证据和 `review_confirmation.source_ref`，由研究者核对后填写。优先沿用 `document_id`、`evidence_id` 和已有的 `paper_id`、`block_id`。引用只可指向同包存在的记录，且被引证据必须含逐字 `excerpt.text`。直接观测的陈述与 `context` 中数值、条件必须出现在支持引文中；作者解释必须在陈述或引文中保留明确归因措辞。产物名使用 `paper-note.md`、`paper-note.json`，文件与主张标识在 JSON 中登记。

## 个人认知记录

确认收到真实的个人输入后，才生成或更新 `personal-insights.md`。记录研究者原话或经其确认的表达、来源和日期。向研究者确认这条认知收获可否保存在指定位置，再将其中的 `human_insight` 主张关联到该文件。保留已有正文与历史记录。个人输入仅为提问、任务条件或预算时，延续已有个人记录即可。
