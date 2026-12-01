# 方法说明：版式感知的科研 PDF 解析

`scripts/pdf_extract.py` 的完整技术路线。只依赖 poppler（pdftotext/pdftoppm）与 Python 标准库；pdfinfo、tesseract 可选。

## 1. 探测（probe）

- 优先 `pdfinfo` 取页数与加密标志；缺失或失败时退回用 `pdftotext` 输出的换页符（`\f`）计数，并记入 `change_log`。
- `pdftotext` 无法打开文件（加密/损坏）→ 直接产出 `status: failed`，不继续。

## 2. 带坐标单词提取

逐页运行 `pdftotext -f N -l N -bbox-layout`，解析 XHTML 得到每个单词的 `(xMin, yMin, xMax, yMax)`。所有后续结构判断都基于坐标，而非文本流顺序——这是不串栏的基础。

## 3. 页眉页脚剔除

- 天头带（页面顶部 7.5%）与地脚带（底部 6.5%）内的字符串，若在 ≥30%（至少 3）的页面上重复出现，判定为页眉/页脚并从正文剔除。
- 版心外侧 6% 边带内的块标 `margin-note`（如 arXiv 侧边水印），不进章节结构。

## 4. 行聚类

单词按 y 排序后，与现有行做垂直区间重叠匹配（重叠 > 词高 50% 归入重叠最大者，否则新开行）。同一物理行的左右两栏单词此时仍在同一行对象中——这是刻意的，表格检测需要整行视图。

## 5. 表格区域检测（无框线启发式）

- 表间隙阈值 `tgap = max(8pt, 1.2 × 行高中位数)`（小于分栏阈值，捕捉单元格间隔）。
- 候选行：≥2 个宽间隙且行宽 < 90% 页宽；允许组内容忍 1 行不符（短行/合并行）。
- 成组条件：≥3 个连续候选行、组内至少一行有 ≥3 个宽间隙（排除三栏正文）、左边界离散度 ≤140pt。
- 输出 Markdown 草表（按 ` || ` 切列）并一律标 `needs_review`：多层表头、合并单元格、跨页续表必须由 Agent 对照渲染图修正。

## 6. 分栏与阅读顺序

- 非表格行在宽间隙 `split_thresh = max(14pt, 1.8 × 行高中位数)` 处切成单栏片段；两栏正文的栏间沟槽必然触发切分。
- 片段聚块：垂直间距 < 1.6 × 行高且水平相交/左对齐才合并；标题片段独立成块且不允许后续段落并入；题注块允许续行。
- 递归 XY-cut：先在全域找横向通缝分带，带内再找纵向沟槽分列，递归至不可分；输出顺序即原版式阅读顺序（通栏图/表/公式正确打断双栏流）。

## 7. 块分类

| 类型 | 规则 |
|-|-|
| heading | 编号模式 `^(\d+\.)*\d*\s+字母`、已知词表（Abstract/Conclusion/References/摘要/参考文献…）独立成行；全大写短行 → 附加 `heading-uncertain` |
| caption | `^(Figure|Fig|Table|Scheme|Algorithm|图|表)\s*N` |
| equation | 右端公式编号 `(n)`（作为独立片段按行重叠关联回公式块）；或 ≤4 行且含 ≥2 个数学符号（∑∫√±≤≥ 及希腊字母）→ 附 `unicode-math-check-glyphs` |
| table | 第 5 节的行组 |
| reference | References 标题之后匹配 `^[n]` 或 `^n.` 的段落 |
| paragraph | 其余 |

断词修复：段落块尾 `-` + 下一块小写开头 → 去连字符合并，记入 `change_log`。

## 8. OCR 回退

页面单词数 < 10 视为无文字层。启用 `--ocr` 时：`pdftoppm -r 300 -gray -png` 渲染 → `tesseract --psm 3`。OCR 块标 `provenance: "ocr"` + `ocr-unverified` + `needs_review`；tesseract 缺失则页面标 `none`，整体 `status: partial`，均写入 uncertainties。

## 9. 输出契约

`document.json`：

- `pages[]`：每页尺寸、文字层类型（digital/ocr/none）、块 id 列表；
- `blocks[]`：`id / page / bbox / type / text / provenance / flags`；
- `sections[]`：标题、层级、页码、块 id、（可选）`uncertain`；
- `tables[]`：块 id、页码、Markdown 草表、`needs_review`；
- `equations[]`：块 id、页码、编号（若有）、线性化文本；
- `uncertainties[]`、`change_log[]`：全部降级与处理记录。

`document.md` 为阅读顺序纯文本，供翻译/问答直接阅读；结构化字段以 JSON 为准。

## 已知限制

- 无框线表格启发式对极端稀疏表格可能漏检，对密集对齐文本可能误判（已用多重守卫压低误判率，仍须人工复核 flagged 块）；
- 公式线性化丢失二维结构（分数线、根号范围、上下标关系），只作结构元素定位，不作数学语义保证；
- 页眉识别依赖跨页重复，单页文档或首页不同页眉可能残留；
- 未做栏内段落级跨页续接（跨页段落按页分块，Agent 组装结果时可按上下文合并）。
