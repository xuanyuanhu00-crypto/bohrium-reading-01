---
name: literature-pdf-parsing
description: >
  解析科研论文 PDF 为带页码与区块坐标的结构化 JSON（正文阅读顺序、章节层级、
  表格单元格、题注、参考文献、DOI），并把结果装配成案例契约要求的 result.json。
  用于「文献文档解析」类任务：给一份或多份本地 PDF，需要提取、问答、核验并把
  关键结论指回原文页码与坐标时调用。不用于理解科学内容本身——图表公式按结构
  元素识别，不做语义解读。
---

# 文献文档解析（阅读01）

输入：`/input/case.json` 与 `task.md`（案例可能附带一份或多份实际 PDF）。
输出：`/app/output/result.json`，顶层含 `case_id`、case.json 中 `output_contract`
声明的全部业务字段，以及 `status`、`status_reason`、`sources`、`uncertainty`、
`not_reported`、`change_records`。

## 流程

1. **读案例**：解析 `case.json`，取 `case_id`、问题、`output_contract` 字段名与
   类型、材料清单。字段名以案例声明为准，不写死。
   按字段列出需要回查的材料和定位线索。题目指定表、图、公式或页段时先完成这些结果，
   从核对过的证据写出首版 `result.json`，再补其余范围。无框线数值表可由题注和对齐行恢复，
   交付时逐项核对表头、单位和被问到的单元格。
2. **确定性解析**（不耗模型请求）：
   `python3 /skills/weekly-skill/scripts/parse_pdf.py PDF路径 --out-dir /app/work/<名字>`
   每份 PDF 产出一个目录，含 `paper.json`（结构化解析：元数据、按阅读顺序排列的
   blocks、逐条 evidence 的 page/bbox/摘录、issues 诊断）。`run.status` 为
   `succeeded` / `partial` / `failed`；`failed` 时读 `issues` 里的原因。
   解析后处理会保守合并明确的跨页续表：仅当表号相同、续页含 `continued`/续表、
   物理页相邻且列数一致时合并；重复表头只保留一次，单元格证据仍指向原页，
   表格记录 `page_span` 与 `reconstructed`。不能匹配的续表保持分离并记录
   `TABLE_CONTINUATION_UNRESOLVED`，不得猜测拼接。
   若 `issues` 含 `OCR_REQUIRED` / `OCR_REGION_REVIEW_REQUIRED`，先按下方
   「异常处理」用 `ocr_backfill.py` 补提扫描页与图片区域，再继续装配。
3. **按行列核对表格答案**：题目询问具体单元格时，先用
   `python3 /skills/weekly-skill/scripts/query_table.py --bundle /app/work/<名字>/paper.json --list`
   确定表号、行名和含单位的完整列名，再用同一脚本传 `--table-number 1 --row "行名" --column "列名 (单位)"`。
   用 `--page` 指定目标物理页，需要时用 `--header-row` 和 `--row-key-column` 指定已回看的表头行和行名列。
   多层表头先加 `--list --header-row 2` 查看列路径。重复列名可用 `--header-row 2 --parent-header "1=组名"` 限定，
   上层表头须在同一原页的对应列上方。查询为 `found` 时，保留行名、各层列名和值的 `sources` 引用，
   按案例字段类型填值。单元格原文含脚注标记时，回看并引用表注后再作数值转换。
   `ambiguous`、`empty_cell`、`missing` 或 `needs_review` 时回看原页，结合表头、脚注和行列位置判断；
   仍无法确认的字段说明原因。空格本身不能证明论文其他位置没有报告该值。
4. **装配契约输出**：
   `python3 /skills/weekly-skill/scripts/map_result.py --bundle /app/work/<名字>/paper.json --case /input/case.json --output /app/output/result.json`
   装配时重新校验 `paper.json` 的 Schema 与证据引用；校验失败时先修正解析包，再重新装配。
   生成含 `status/status_reason/sources/uncertainty/not_reported/change_records`
   的骨架。把非表格答案存为 `case-fields.json`，再把字段到原文证据 ID 的对应关系存为 `field-evidence.json`，例如 `{"样本量":["<正文 evidence_id>"]}`。同时传入 `--fields /app/work/case-fields.json --field-evidence /app/work/field-evidence.json` 重新装配。
   表格直接值优先用 `--table-fields /app/work/table-fields.json --source-pdf <原PDF>`。装配器按表号和各级表头重查，并回原页验证数值与行名同排、与表头同列。跨页表保留两页定位。回查失败将该字段列入不确定性，勿改用手填值绕过。
   例如 `{"最高密度":{"table_number":"1","row":"W (wall)","column":"Highest Initial Volumetric Density (kg/m3)","page":5}}`。
   字段名采用案例契约；可传 `header_row`、`row_key_column` 和 `parent_headers`（如 `{"1":"Wet"}`）。
   装配器直接回填找到的值，并把足以回查该字段的单元格和表头写入 `sources`；没有唯一证据或类型不符时留待复核。
   直接录入的正文数值必须出现在绑定的正文引文中，并人工核对对象、量纲和口径。换算值先回查原值、单位与公式，依据契约记录其推导过程。`--source-evidence <block_id>` 用于补充通用引文。控制模型请求预算（每案例 ≤64 次）。
   证据不足时保留已核实答案，把待确认字段与原因写入 `uncertainty`。契约允许空值时用 `null`，禁止空值时保留待确认记录。只有确认全文未报告时才记入 `not_reported`。
5. **自检**：运行 `python3 /skills/weekly-skill/scripts/case_contract.py /input/case.json /app/output/result.json`，检查字段、类型、状态、证据绑定和 `case_id`。对已明确记录待确认字段的部分结果可加 `--allow-partial`。另运行 `python3 /skills/weekly-skill/scripts/validate_paper.py /app/work/<名字>/paper.json`，核对跨页表格的连续页码、单元格证据和坐标。用 `sources` 回查证据，抽样回看原页确认坐标与原文；跨栏、跨页表格及每个 OCR 区域诊断必须回看原页。`other` 可能是用于回查的页脚或页码，不纳入章节正文。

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
- 扫描页无文字层（`OCR_REQUIRED`）：先运行
  `python3 /skills/weekly-skill/scripts/ocr_backfill.py --bundle /app/work/<名字>/paper.json --pdf <原文.pdf> --out /app/work/<名字>/paper.ocr.json`
  做整页 OCR 补提：环境有 poppler（pdftoppm）+ tesseract 时，识别文本以
  `excerpt.method=ocr`、物理页码写回证据并挂入正文块，全部诊断消化后 run.status
  自动提升；工具不可用（退出码 3）时如实交付已有结果，未补提页保持
  `OCR_REQUIRED` 诊断并记入 `not_reported`。补提后装配时把 `--bundle` 指向
  `paper.ocr.json`。
- 局部扫描或图片型区域（`OCR_REGION_REVIEW_REQUIRED`）：同一 `ocr_backfill.py`
  仅渲染并补提 issue 给出的区域，新证据保留区域 bbox，与同页原生文字按归一化
  文本去重；低置信度（<60）的数字/单位词记 `NUMERIC_GLYPH_REVIEW_REQUIRED`，
  引用前回看原页。脚本核对原 PDF 的 SHA-256，避免混入另一份文件的 OCR 证据。
  普通图件不强行 OCR，记录人工判定即可。
- 复杂表格（合并表头、多层表头、跨页续表）：能还原的给行列单元格；不能可靠还原
  的保留 `TABLE_STRUCTURE_UNCERTAIN` 诊断并给可见文字，不虚构结构。
- 数值/符号：负号、上下标、希腊字母以原文为准；出现 `NUMERIC_GLYPH_REVIEW_REQUIRED`
  或 `GLYPH_UNRESOLVED` 诊断时，引用前必须回看原页。

## 依赖

`requirements.txt`：pdfplumber、jsonschema（均为纯 Python）。
运行前 `pip install -r requirements.txt`（或确认环境已装）。
脚本之间仅文件接口：PDF → paper.json → result.json，任何 agent 可复现。
