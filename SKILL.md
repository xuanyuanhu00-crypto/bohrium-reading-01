---
name: literature-pdf-parsing
description: >
  解析科研论文 PDF 为带页码与区块坐标的结构化 JSON（正文阅读顺序、章节层级、
  表格单元格、题注、参考文献、DOI），并把结果装配成案例契约要求的 result.json。
  用于「文献文档解析」类任务：给一份或多份本地 PDF，需要提取、问答、核验并把
  关键结论指回原文页码与坐标时调用。不用于理解科学内容本身——图表公式按结构
  元素识别，不做语义解读。
metadata:
  version: "0.2.2"
---

# 文献文档解析（阅读01）

输入：`/input/case.json` 与 `task.md`（案例可能附带一份或多份实际 PDF）。
输出：`/app/output/result.json`，顶层含 `case_id`、case.json 中 `output_contract`
声明的全部业务字段，以及 `status`、`status_reason`、`sources`、`uncertainty`、
`not_reported`、`change_records`。

## 流程

1. **读案例**：解析 `case.json`，取 `case_id`、问题、`output_contract` 字段名与
   类型、材料清单。字段名以案例声明为准，不写死。
2. **确定性解析**（不耗模型请求）：
   `python3 /skills/weekly-skill/scripts/parse_pdf.py PDF路径 --out-dir /app/work/<名字>`
   每份 PDF 产出一个目录，含 `paper.json`（结构化解析：元数据、按阅读顺序排列的
   blocks、逐条 evidence 的 page/bbox/摘录、issues 诊断）。`run.status` 为
   `succeeded` / `partial` / `failed`；`failed` 时读 `issues` 里的原因。
3. **装配契约输出**：
   `python3 /skills/weekly-skill/scripts/map_result.py --bundle /app/work/<名字>/paper.json --case /input/case.json --output /app/output/result.json`
   生成含 `status/status_reason/sources/uncertainty/not_reported/change_records`
   的骨架。将需进一步抽取或回答的业务字段存为 JSON 对象，使用 `--fields /app/work/case-fields.json` 重新装配。
   能用 Python 从 paper.json 精确抽取、过滤、换算的，写 Python 做；
   只有需要语义判断的（如判断某句是否支持某结论）才用模型，并控制请求预算
   （每案例 ≤64 次）。证据不足的字段填契约缺失值并记入 `not_reported`，禁止编造。
4. **自检**：运行 `python3 /skills/weekly-skill/scripts/case_contract.py /input/case.json /app/output/result.json`，检查字段、类型、状态和 `case_id`。用 `sources` 回查证据，抽样回看原页确认坐标与原文。`other` 可能是用于回查的页脚或页码，不纳入章节正文。

## 证据规则

- 每个关键结果在 `sources` 中有 `{page, bbox, quote, block_id, note}`；
  `quote` 必须逐字摘自 evidence 摘录，禁止改写。物理页码从 1 起，
   bbox 为页面左上原点的 0–1 归一化坐标 `[x0,y0,x1,y1]`。仅在契约要求 PDF 点时
   按对应原页尺寸换算，并注明单位。
- 状态枚举：优先按案例契约使用状态值。缺省用 `success` / `partial` / `failed`；
  paper.json 的 `succeeded/partial/failed` 分别映射 `success/partial/failed`，
  映射记入 `change_records`。
- 读不出、版面重建（跨栏拼接、上下标、跨页续表）、符号存疑（负号/乱码字形）的，
  分别进 `not_reported` 与 `uncertainty`，并写明页码与原因。

## 异常处理

- PDF 缺失/损坏/加密：对应案例 `status=failed` 或 `partial`，原因写入 `status_reason`
  与 `issues`，不编造内容。
- 扫描页无文字层（`OCR_REQUIRED`）：如环境有 OCR 工具可回看原页识别；否则如实
  记入 `not_reported`。
- 复杂表格（合并表头、多层表头、跨页续表）：能还原的给行列单元格；不能可靠还原
  的保留 `TABLE_STRUCTURE_UNCERTAIN` 诊断并给可见文字，不虚构结构。
- 数值/符号：负号、上下标、希腊字母以原文为准；出现 `NUMERIC_GLYPH_REVIEW_REQUIRED`
  或 `GLYPH_UNRESOLVED` 诊断时，引用前必须回看原页。

## 依赖

`requirements.txt`：pdfplumber、jsonschema（均为纯 Python）。
运行前 `pip install -r requirements.txt`（或确认环境已装）。
脚本之间仅文件接口：PDF → paper.json → result.json，任何 agent 可复现。
