# result.json 输出契约

最终输出 `/app/output/result.json`（交互使用时为用户指定目录）。**若 `/input/case.json` 含 `output_contract`，其全部字段必须原样出现，本文件结构在 contract 之外补充。** 必须包含 `case_id`。

## 结构

```json
{
  "case_id": "<来自 case.json>",
  "status": "success | partial | cannot_judge | refused",
  "status_reason": "部分完成/无法判断/拒答的原因；success 时为空串",
  "graph": {
    "path": "graph.json",
    "stats": {"n_nodes": 0, "n_edges": 0, "nodes_by_type": {}, "edges_by_type": {}}
  },
  "queries": [
    {"query": {"kind": "entity|relation|source|conflicts|stats", "value": "..."},
     "status": "ok | no_result",
     "result_path": "queries/q1.json",
     "summary": "一句话说明结果与证据所在"}
  ],
  "alignment": {
    "n_auto_merged": 0,
    "n_kept_separate": 0,
    "notable_decisions": ["示例：S1 'GNN' 与 S2 'graph neural network' 合并，依据 p-xxx 定义句"]
  },
  "conflicts": ["冲突条目摘要"],
  "verification": {
    "status": "pass | fail",
    "quote_verbatim": "n/m",
    "errors": [], "warnings": []
  },
  "sources": [{"source_id": "S1", "paragraph_id": "p-xxx", "quote": "原文逐字引文"}],
  "not_reported": ["任务要求但论文未报告的内容"],
  "uncertainty": ["无法判断项与原因；候选对默认保持分离的清单"],
  "change_records": ["证据核对、修订或增量更新的变更摘要"],
  "handover": "人工接管位置：哪些条目需要研究者复核"
}
```

## 要求

1. **查询**：至少 3 个真实执行的查询（建议覆盖 entity / relation / conflicts 三类），每个查询的命令、结果子图与证据一并保存到 `/app/output/queries/`。查询无结果（`no_result`）合法，如实记录。
2. **证据与边界**：关键结论都能经 `graph.json` 的 evidence（source_id + paragraph_id + 逐字引文）回到原文段落；位置是组织方 JATS 段落 ID，不是 PDF 页码，不得把自建页码称为原 PDF 页。
3. **诚实状态**：部分完成（`partial`）必须给出已覆盖范围与缺口；材料缺失、无法判断、运行失败分别说明；不把未报告写成事实。
4. **不编造**：不编造软件状态、文献元数据、数值、benchmark 分数；不提交预制答案代替实际运行。
5. 附带产物：`graph.json`、`queries/*.json`、`verification.json` 一并放入输出目录，供复核。
6. **现场复核**：`assemble_result.py --corpus <corpus.json> [--alignment <alignment.json>]` 会重新执行图谱核验和全部查询，并比较完整规范化 JSON payload。`status`、`graph_sha256` 或其他元数据不能替代实际结果；已保存核验报告/查询与现场结果不一致时不得输出 `success`，有可用图内容时至少为 `partial`。结果中的 `verification` 为现场报告，未处置 W1 仍按人工 adjudication 规则降级。
