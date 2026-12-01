---
name: scientific-pdf-parsing
description: 解析科研 PDF 文献并产出可核验的结构化结果。当任务要求阅读、解析、翻译、问答、提取参数/表格/公式或结构化科研 PDF（含双栏/多栏排版、复杂表格、数学公式、扫描件）时使用。核心能力是保持原版式阅读顺序（不串栏）、逐块保留页码与坐标溯源、如实标注未报告与不确定项，并按 case 的 output_contract 交付 result.json。适用于 /input/case.json + task.md + PDF 的评测运行环境，也适用于任意本地科研 PDF。
---

# 科研 PDF 文献解析

把一份科研 PDF 解析为**可复核**的结构化结果：正文段落、章节层级、表格、公式、图表题注、参考文献，每一块都带页码与版面坐标，读不出的部分如实标注而不是猜补。

## 何时使用

- 输入是科研论文/报告 PDF，任务要求解析、阅读、提取、翻译、问答或知识结构化。
- 尤其针对：双栏/多栏排版、跨页内容、复杂表格、数学公式与上下标、扫描版 PDF。

## 运行环境约定

- 输入：`/input/case.json`（含 `case_id` 与 `output_contract`）、`/input/task.md`、随案例提供的 PDF。
- 工作目录：`/app/work`；最终交付：`/app/output`，其中必须包含 `result.json`。
- 可用工具：`pdftotext`、`pdftoppm`（poppler）、Python 3；`tesseract`（OCR，若有）；渲染工具用于生成预览。
- 本技能脚本只依赖 poppler + Python 标准库；`pdfinfo`、`tesseract` 为可选，缺失时自动降级并记录。

## 工作流程（必须按序执行）

### 1. 识别输入与问题边界

1. 读 `/input/task.md`，明确任务动作（解析/翻译/问答/提取）与证据范围。
2. 读 `/input/case.json`：记录 `case_id`，列出 `output_contract` 要求的**全部字段**；result.json 必须逐字段覆盖。
3. 找到实际 PDF 文件。**读取真实文件内容，不得依据文件名或标签臆测论文内容。**

### 2. 解析 PDF

在 `/app/work` 下运行：

```bash
python /skills/weekly-skill/scripts/pdf_extract.py /path/to/paper.pdf --out /app/work/parsed --ocr
```

- `--ocr`：对无文字层页面启用 OCR 回退（需要 tesseract；缺失时该页标记为 `none` 并记入 uncertainties，不中断流程）。
- 扫描件或中英文混排时按需加 `--ocr-lang chi_sim+eng`（以本机 `tesseract --list-langs` 为准）。
- 输出：`document.json`（结构化主结果）与 `document.md`（阅读顺序纯文本）。

脚本做了什么（详见 `references/method.md`）：

- 逐页提取带坐标单词（`pdftotext -bbox-layout`），按垂直重叠聚行；
- 跨页重复的天头/地脚字符串识别为页眉页脚并剔除；
- 宽间隙切分把跨栏行拆回单栏片段，递归 XY-cut 还原多栏阅读顺序；
- 启发式分类：标题（含层级）、段落、图表题注、公式（关联右侧编号）、表格（输出 Markdown 草表）、参考文献条目；
- 断词修复（行尾 `-` + 小写开头）；
- 无文字层页面走 OCR 回退，结果块标 `provenance: "ocr"` 与 `needs_review`。

### 3. 校验与人工级修正

脚本是启发式的，输出中带 flags 的块必须复核：

| flag | 含义与处置 |
|-|-|
| `needs_review` | 表格/OCR 块：对照原文渲染图（`pdftoppm -f N -l N -r 150 -png`）逐格核对，修正合并单元格与跨页续表 |
| `heading-uncertain` | 由全大写规则判定的标题：确认是否真是标题，修正 sections |
| `unicode-math-check-glyphs` | 公式含 Unicode 数学符号：分数、根号、上下标的线性化可能失真，对照页面渲染图核对 |
| `margin-note` | 版心外侧边注（如 arXiv 水印）：不计入正文与章节 |
| `ocr-unverified` | OCR 文本：抽查错字（0/O、1/l、上下标丢失） |

对关键结论所依据的页面，**渲染该页图像对照检查**，不要只信文本层。

### 4. 完成任务动作

按 task.md 要求，在解析结果上完成问答/提取/翻译/结构化：

- 每个关键结论标注证据定位：`block_id`、页码、bbox；
- 表格参数比对用 `tables[].markdown` 与原文逐格核对；
- 未在文中报告的信息写 `"未报告"`，材料冲突时并列两种说法并标注各自位置；**无法判断不得写成事实**。

### 5. 组装 result.json

在 `/app/output/result.json` 写入：

- `case_id`（来自 case.json）与 `output_contract` 要求的全部字段；
- `status`：`success` / `partial` / `unable`（附原因与可人工接管位置）；
- 证据与来源定位：页码、块 id、图表/公式位置；
- `uncertainties`：未报告项、存疑块、OCR 降级等；
- `sources`：实际读取的文件清单；
- 变更/处理记录（如页眉剔除、OCR 回退、断词修复——可直接引用 document.json 的 `change_log`）。

若任务要求可编辑产物（如 Markdown/表格文件），同时放入 `/app/output` 并渲染 PDF/PNG 预览。

### 6. 自查清单（提交前）

- [ ] result.json 含 `case_id` 且覆盖 output_contract 全部字段；
- [ ] 每个关键结论可回到页码/块定位；
- [ ] `needs_review` 块已全部人工核对，结果与 flags 一致；
- [ ] 无文字层页面、加密、乱码字体等异常已在 status/uncertainties 中说明；
- [ ] 未把任何臆测内容写成事实；未伪造工具输出。

## 异常处理

| 情况 | 处置 |
|-|-|
| 加密/损坏 PDF | status=unable，说明原因，停止解析 |
| 无文字层且无 tesseract | 该页标记 `none` 记入 uncertainties，其余页正常解析，status=partial |
| 字体乱码（ToUnicode 缺失） | 记录 uncertainties；尝试 OCR 回退；仍不可读则如实标注 |
| 页码错乱/跨页续表 | 按物理页序标注，续表合并时在 change_log 记录 |
| 脚本异常退出 | 读 stderr；退化为 `pdftotext -layout` 提取全文文本并在 uncertainties 说明版式信息丢失 |

## 限制

- 表格为无框线启发式检测，复杂多层表头需人工复核（已自动 flag）；
- 公式按结构元素识别并线性化，不保证语义正确，数学含义需对照渲染图；
- 不提供预制的案例答案；所有结果必须从实际输入文件现场解析得到。
