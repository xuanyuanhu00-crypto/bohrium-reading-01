# 输出契约

## result.json（/app/output/result.json，必需）

由 assemble_result.py 生成骨架，Agent 补全后交付。固定字段：

| 字段 | 内容 |
|---|---|
| case_id | 原样回填 case.json 的 case_id |
| status | `success` / `partial` / `cannot_judge` / `refused` |
| status_reason | 运行结果与待核查事项 |
| sources | 逐条断言绑定的原文证据与源文件 |
| \<output_contract 各字段\> | 保留 case.json 的全部声明字段。映射不出的值待补，列入 `uncertainty`。按材料补齐后传 `--fields`，确认原文未报告的事项记录到 `not_reported` |
| nanopublications | 断言条目数组（完整结构，见 field-dictionary.md） |
| verification | 当前 nanopubs/pages 现场重验摘要＋全文（`details`）；外部 `supplied_report` 仅作审计，`report_matches_current` / `report_mismatched_fields` 记录一致性，`validation_rerun` 标记是否实际重验 |
| not_reported | 任务要求但材料未提供的内容清单 |
| uncertainty | 无法判断项及原因 |
| change_records | 修改记录（机检后修复、降级等），保留内部 `change_log` 便于兼容 |

## nanopubs.json（/app/output/nanopubs.json，必需）

与 work/nanopubs.json 同构：skill、case_id、source_file、run_status、assertions[]、not_reported[]、uncertainty[]、change_log[]。这是机器可读取的主产物；下游程序只需 JSON.parse，无需人工清洗。

## nanopubs.md（/app/output/nanopubs.md，人读版）

每条断言一节：

```
### NP-case01-A001 — [strength: established] [confidence: high]
断言：<statement>
主体—关系—客体：<subject.text> —<relation>→ <object.text> (value unit)
条件：<qualifiers，无则写"无额外限定">
证据（direct, p.3 §3.2, chars 1234-1456）："<quote>"
来源：<paper_title> (<year>, <journal>, DOI:<doi或null>)
```

## 状态取值

| status | 含义 |
|---|---|
| success | 全部目标结论区处理完，机检通过（warnings 可存在但已评估） |
| partial | 部分完成：写明已覆盖范围（如"摘要与结论已抽取，结果节 3.4 因时间未完成"）与缺口 |
| cannot_judge | 材料无法读取/无法判断：写明原因（扫描件无 OCR、加密、非论文材料） |
| refused | 任务与材料不匹配等原因拒答：写明原因与人工接管位置 |

## Schema

`resources/nanopublication.schema.json` 为 assertions 条目的 JSON Schema（draft 2020-12），可供下游校验。`validate_nanopubs.py` 的 E1 检查不依赖第三方库。
