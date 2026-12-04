# 文献文档解析 Skill（阅读01 · product-arena-08-3027d350）

把科研论文 PDF 解析成**带页码与区块坐标**的结构化 JSON，并装配成案例契约要求的
`result.json`。定位：多栏阅读顺序修正 + 章节结构识别 + 证据定位（page/bbox/quote），
辅以表格结构提取与元数据/DOI/页码识别。

## 组成

| 文件 | 作用 |
|---|---|
| `SKILL.md` | Agent 调用接口：触发条件、流程、证据规则、异常处理 |
| `scripts/parse_pdf.py` | 解析入口：PDF → `paper.json` + `paper.md`（证据化解析） |
| `scripts/pdf_extract.py` | 抽取核心：词级提取、上下标合并、表格检测、阅读顺序、章节/题注/DOI/页码识别 |
| `scripts/pdf_layout.py` | 版式层：词级墨水延伸投影栏沟检测（侧栏/多栏）、列指派与阅读顺序 |
| `scripts/map_result.py` | 契约层：`paper.json` → `result.json`（status/sources/uncertainty/not_reported/change_records） |
| `scripts/ocr_backfill.py` | OCR 补提：扫描页整页 OCR、混合页区域 OCR，证据写回（页码/坐标/`method=ocr`/去重/低置信复核）；工具不可用时如实交付缺口 |
| `scripts/validate_paper.py` | `paper.json` 的 Schema 与证据引用校验 |
| `references/paper.schema.json` | `paper.json` 的 JSON Schema |
| `requirements.txt` | pdfplumber、jsonschema（纯 Python） |

## 方法要点

- **确定性优先**：解析、排序、表格结构、证据定位、JSON 装配全部 Python 完成；
  模型只用于案例要求的语义判断，控制请求预算。
- **阅读顺序**：默认带通栏感知的栏带排序；对 PLOS 式"主栏+窄侧栏"版式，
  用词级墨水延伸投影先检测栏沟、分列后再建行，主栏在前、侧栏整段后置，
  避免侧栏文字混入正文。词距阈值设为 1.5 pt，减少部分出版商字体的相邻词粘连；
  首页通栏标题和连续粗体作者行先于作者单位栏沟保留，避免被拆入侧栏。
- **证据闭环**：每个块、每个表格单元格都有 evidence 记录（物理页码 + 归一化
  bbox + 逐字摘录），`map_result.py` 据此生成 `sources`，可逐条回查原页。明确跨页续表
  合并后仍保留单元格原页证据，并记录 `page_span` 与 `reconstructed`。
- **诚实降级**：损坏/加密 PDF 返回 `failed` 与原因；扫描页、局部图片型区域、乱码字形、复杂表格、
  异常数字字形分别产生结构化诊断，进入 `not_reported` / `uncertainty`，不靠猜。OCR 区域诊断
  只提示按坐标复核，不表示所有普通图件都需要 OCR。

## 适用与限制

- 适用：有原生文字层的科研 PDF（英文为主，中英文节名均识别）；双栏、通栏、
  侧栏版式；需要逐字引用与页码定位的提取、问答、核验。
- 限制：扫描件需外部 OCR（poppler+tesseract，由 `ocr_backfill.py` 调用；不可用时如实降级）；合并表头与跨页续表只能部分还原（会如实标注）；
  公式按结构保留可见字符与上下标，不做 LaTeX 全保真；多作者署名在部分出版商
  PDF 中会合并为一项（已标注）。

## 验证记录（开发期，非正式案例）

- 5 份固定夹具（2 篇 PLOS 真实论文共 34 页、3 份合成样本）：状态语义全部正确
  （2 partial、2 succeeded、1 损坏件 failed）。
- 侧栏混行修复：PLOS anatase 第 1 页（主栏 Introduction 与侧栏混行的已知失败页）
  修复后主栏连续、侧栏后置，全夹具回归状态不变。
- 同样的两篇 PLOS PDF 复跑，新版将首页误入正文的出版页脚区块从各 3 个降为 0 个，两个 DOI 均保留，五份夹具的运行状态均与改动前一致。另验证了案例业务字段缺失和补齐两种状态。
- 同批夹具上的历史独立评测（2026-11-27，通用 AI 基线对照）见开发记录；
  正式增益以平台 3 个固定案例的基础 Agent/Skill 对照为准。
- 2026-12-02 新增 arXiv（15 页）与 MDPI（21 页）真实 PDF 冒烟复跑，两份均通过完整
  Schema/证据校验。词距从 3 pt 调整为 1.5 pt 后，首页粘连单词恢复正常；MDPI 三行标题
  和完整作者行保持通栏顺序。MDPI 一个无框线表未能可靠还原，明确产生
  `TABLE_STRUCTURE_UNCERTAIN` 并将状态降为 `partial`，不再把漏表静默记为成功。

## 自查

针对案例时，使用 `map_result.py --case <case.json>`。用 `--fields values.json --field-evidence bindings.json` 提供正文答案和逐字段证据 ID，如 `{"sample_size":["<evidence_id>"]}`。表格值使用 `--table-fields selectors.json --source-pdf paper.pdf` 复核原页行列。最后运行 `python scripts/case_contract.py case.json result.json`。如果必填字段因证据不足且契约禁止空值，装配器保留已核实的答案，并在 `uncertainty` 中点名该字段。可用 `--allow-partial` 检查这类部分结果。典型 PLOS 出版页脚与独立印刷页码保留为 `other` 证据，章节正文排除这些区块。

```
pip install -r requirements.txt
python scripts/parse_pdf.py 任意论文.pdf --out-dir /tmp/demo1
python scripts/validate_paper.py /tmp/demo1/paper.json
python scripts/map_result.py --bundle /tmp/demo1/paper.json --case /input/case.json --output /tmp/demo1/result.json
python scripts/case_contract.py /input/case.json /tmp/demo1/result.json
```
检查 `paper.json` 的 `run.status` 与 `issues`，再核对 `result.json` 顶层字段。开发自测运行
`PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tests`，并执行
`python scripts/pdf_layout.py` 检查双栏/侧栏排序。新增跨页表格测试同时验证完整 Schema 和单元格原页溯源。

## 可靠性、维护与复用

- **独立验收**：按 [最小示例](examples/README.md) 可从合成 PDF 完成解析、Schema、动态契约和表格检查，无需外部论文或模型请求。也可直接运行 `python examples/self_check.py`，一键执行依赖、14 项自检步骤和防覆盖故障注入，结果保存为 [自检报告](examples/self-check-report.json)。
- **防误覆盖**：`parse_pdf.py` 要求全新的 `--out-dir`；`map_result.py` 的 `--output` 不得与 bundle、case 或 fields 输入相同。重复验收使用 `run1/run2` 等目录，比较页数、区块、表格、issue 和坐标，不要求 run_id 或时间戳一致。
- **故障定位**：输入/依赖失败、文字层缺失、区域 OCR 复核、表格结构不确定分别处理；`partial` 必须保留可用证据和人工接管位置。
- **维护约束**：修改阅读顺序、表格或证据结构时，同步更新 `paper.schema.json`、示例和 unittest；不得在包内保留生成的 PDF、缓存或个人绝对路径。运行环境及依赖版本记录在 `paper.json.run.tools`。
- **适用范围**：仅解析与证据定位，不理解科学含义。真实扫描件、无框线表和公式的剩余边界见上文，不以 Schema 通过替代内容复核。

## 创新证据（开发期消融）

运行 `python examples/ablation.py` 可复现 [消融报告](examples/ablation-report.json)。简化基线对所有续表直接合并且不做区域 OCR 诊断；当前方法在两项正确对照无误拒的同时，检出列数不匹配的续表和局部扫描区域两类问题。该基线只用于说明新增约束的价值，不是基础 Agent。

可选参数 `--pdf <论文.pdf> --out <报告.json>` 额外比较 3 pt 与 1.5 pt 的≥25 字符英文粘连词探针。开发期真实首页中，MDPI 从 26 降为 4，arXiv 从 29 降为 0；该计数是诊断启发式，不等同于全文准确率。
