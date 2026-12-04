# 最小调用示例（自包含合成笔记）

本示例只展示接口，不是正式案例结果。`fixture/source.txt` 第一行为 `Results`，第二行为 `At 25 °C the measured voltage was 2.0 V.`；`paper-note.json` 和 `paper-note.md` 是按 Schema 编写的合成笔记。

## 输入

- `fixture/source.txt`：两行合成原文；
- `fixture/paper-note.json`：一个 `direct_observation` 主张、逐字证据和结构化未报告项；
- `fixture/paper-note.md`：对应的人读版；
- `fixture/case.json`：声明 `sections` 和 `claims` 两个动态业务字段。

主张保留 `25 °C` 条件和 `2.0 V` 结果，来源指向 `source.txt` 第 2 行。样本量和测量仪器写入 `not_reported`，不把缺失解释为零。

## 调用

从 Skill 根目录执行：

```sh
python -m pip install -r requirements.txt

python scripts/validate_note.py \
  examples/fixture/paper-note.json --check-files

python scripts/assemble_result.py \
  examples/fixture/case.json \
  examples/fixture/paper-note.json \
  /tmp/reading10-demo-result.json

python scripts/case_contract.py \
  examples/fixture/case.json /tmp/reading10-demo-result.json
```

## 已执行的示意结果

开发期实际执行得到 `Valid paper note structure and references`，并通过案例 ID、字段名称和类型检查。输出关键内容为：

```json
{
  "case_id": "demo",
  "status": "success",
  "sections": [{"title": "Results", "claim_ids": ["C1"]}],
  "sources": [{
    "evidence_id": "ev-obs",
    "quote": "At 25 °C the measured voltage was 2.0 V.",
    "claim_ids": ["C1"],
    "locator": {"kind": "markdown_line", "line_start": 2, "line_end": 2}
  }],
  "not_reported": [{
    "topic": "Sample size and measurement instrument",
    "document_ids": ["doc-1"],
    "evidence_ids": ["ev-obs"]
  }]
}
```

## 重复运行与故障排查

- 修改笔记后必须同时更新人读版和证据链接，再重跑 `--check-files`；校验器会检查两个产物非空，并重新计算 `source.txt` 的 SHA-256 与笔记声明比对。
- 直接观测中的数值或 `context` 条件不在支持引文中时会失败，不能用无关引文代替。
- 作者归因应写为 `author_interpretation`，不能混入 `direct_observation`。
- `not_reported` 的文档和证据 ID 必须存在，且证据属于声明的检索文档。
- 示例保持 `review_status=unreviewed`；只有实际收到研究者核对确认后才能改为 `verified`。
