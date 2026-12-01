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
| `scripts/validate_paper.py` | `paper.json` 的 Schema 与证据引用校验 |
| `references/paper.schema.json` | `paper.json` 的 JSON Schema |
| `requirements.txt` | pdfplumber、jsonschema（纯 Python） |

## 方法要点

- **确定性优先**：解析、排序、表格结构、证据定位、JSON 装配全部 Python 完成；
  模型只用于案例要求的语义判断，控制请求预算。
- **阅读顺序**：默认带通栏感知的栏带排序；对 PLOS 式"主栏+窄侧栏"版式，
  用词级墨水延伸投影先检测栏沟、分列后再建行，主栏在前、侧栏整段后置，
  避免侧栏文字混入正文。
- **证据闭环**：每个块、每个表格单元格都有 evidence 记录（物理页码 + 归一化
  bbox + 逐字摘录），`map_result.py` 据此生成 `sources`，可逐条回查原页。
- **诚实降级**：损坏/加密 PDF 返回 `failed` 与原因；扫描页、乱码字形、复杂表格、
  异常数字字形分别产生结构化诊断，进入 `not_reported` / `uncertainty`，不靠猜。

## 适用与限制

- 适用：有原生文字层的科研 PDF（英文为主，中英文节名均识别）；双栏、通栏、
  侧栏版式；需要逐字引用与页码定位的提取、问答、核验。
- 限制：扫描件需外部 OCR；合并表头与跨页续表只能部分还原（会如实标注）；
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

## 自查

针对案例时，使用 `map_result.py --case <case.json>` 代替 `--case-id`。用 `--fields` 补充有证据的案例字段，最后运行 `python scripts/case_contract.py case.json result.json`。典型 PLOS 出版页脚与独立印刷页码保留为 `other` 证据，章节正文排除这些区块。

```
pip install -r requirements.txt
python scripts/parse_pdf.py 任意论文.pdf --out-dir /tmp/demo1
python scripts/validate_paper.py /tmp/demo1/paper.json
python scripts/map_result.py --bundle /tmp/demo1/paper.json --case-id demo --output /tmp/demo1/result.json
```
检查 `paper.json` 的 `run.status` 与 `issues`，再核对 `result.json` 顶层字段。
