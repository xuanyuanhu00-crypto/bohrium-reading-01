# 关系类型受控词表

关系边 `type` 只能取下列 10 类。每条边必须有 ≥1 条逐字证据（source_id + paragraph_id + quote），并标注 `source_role`：

- `author_claim`：本论文作者自己的陈述（其实验/计算/推导得出的论断）。
- `citation_report`：作者转述他人工作的内容（综述式引述），不得当作本论文的直接证据。

| 类型 | 方向 | 含义与适用条件 |
|-|-|-|
| uses | A → B | A 使用了 B（Method uses Material/Method；Task uses Dataset）。"使用"须原文明示。 |
| applies_to | A → B | 方法/模型适用于某任务或材料体系。 |
| evaluates_on | A → B | 方法在某数据集/任务/基准上被评估。 |
| measures | A → B | 指标 A 用于度量 B（方法/任务的性能）。 |
| reports_value | A → B | 结论/数值 A 报告了指标 B 的具体结果；数值、单位、条件写入边的 `conditions` 与端点 attributes。 |
| outperforms | A → B | A 优于 B（通常为 Method→Method）；`conditions` 必填（在什么任务、指标、条件下）。 |
| compares_with | A → B | 原文对 A、B 做了比较但未给明确优劣，或比较结果见其他边。 |
| supports | A → B | 结论/证据 A 支持结论 B（可跨篇）。 |
| contradicts | A → B | 结论 A 与结论 B 矛盾（可跨篇）；自动生成 conflicts 条目。 |
| extends | A → B | 方法 A 在方法 B 基础上发展而来（原文明示，如 "building on"、"extending"）。 |

## 建边规则

1. **无引文不建边。** 共现（同段出现）、推测、常识联想不构成边。
2. 方向与原文一致："A outperforms B" 不得反向记录；比较结果未给出时用 `compares_with` 并在 `conditions` 写明"原文未给出优劣结论"。有向证据优先记录 `subject_span + relation_span + object_span` 三个逐字片段；机检 E8 拒绝反向片段，W4 标记无法确定方向的边。
3. 适用条件必须保留：温度、浓度、数据集版本、模型规模等写入 `conditions`；无条件信息的比较不得写成无条件结论。
4. 一条边的 evidence 通常来自同一篇论文；跨篇证据的边会被标记 `cross_source_evidence` 并要求人工确认：不得把两篇论文的条件、样本、数值合成一个结论。
5. 原文明确说"未观察到差异/无法判断"时，不建 outperforms 边；可在 `conditions` 中记录该阴性陈述（属于事实，允许记录）。
6. 不确定的关系不建边，写入 `conflicts.jsonl` 或 result.json 的 uncertainty，不得写成事实。
