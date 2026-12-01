# 阅读01｜文献文档解析 — scientific-pdf-parsing Skill

可被 Agent 调用的科研 PDF 解析技能：把双栏/多栏科研 PDF 解析为**可核验**的结构化结果（章节、段落、表格、公式、题注、参考文献），每一块保留页码与版面坐标溯源，读不出的部分如实标注而不是猜补。

对应 Bohrium 产品赛第 08 题（challenge `product-arena-08-3027d350`）。

## 目录结构

```
SKILL.md                  # 技能本体：触发条件、工作流、异常处理、自查清单
scripts/pdf_extract.py    # 解析器：版式感知提取（poppler + Python 标准库）
references/method.md      # 方法细节与已知限制
examples/minimal-example.md  # 最小调用示例（示意输出，非正式案例结果）
GITHUB_URL.txt            # 本仓库公开链接
```

## 依赖

- 必需：Python 3.8+（仅标准库）、poppler（`pdftotext`、`pdftoppm`）
- 可选：`pdfinfo`（页数/加密探测）、`tesseract`（扫描件 OCR 回退）
- 全部可选依赖缺失时自动降级，降级记录写入输出的 `uncertainties`

## 调用方式

Agent 加载技能后按 `SKILL.md` 工作流执行；解析器单独使用：

```bash
python scripts/pdf_extract.py paper.pdf --out work/parsed --ocr --ocr-lang eng
```

输出：

- `work/parsed/document.json` — 结构化主结果（块/章节/表格/公式 + 页码与 bbox + flags + uncertainties + change_log）
- `work/parsed/document.md` — 按原版式阅读顺序的纯文本

## 结果 schema 摘要

```json
{
  "source_file": "paper.pdf", "page_count": 15, "status": "success|partial|failed",
  "pages":    [{"page": 1, "width": 612, "height": 792, "text_layer": "digital", "block_ids": ["p1-b1"]}],
  "sections": [{"title": "3 Model Architecture", "level": 1, "page": 2, "block_id": "p2-b7"}],
  "blocks":   [{"id": "p2-b7", "page": 2, "bbox": [107.6, 96.0, 296.0, 110.0],
                "type": "heading", "text": "3 Model Architecture",
                "provenance": "text-layer", "flags": []}],
  "tables":   [{"block_id": "p8-b3", "page": 8, "markdown": "| ... |", "needs_review": true}],
  "equations":[{"block_id": "p4-b7", "page": 4, "number": "1", "text": "Attention(Q, K, V ) = ..."}],
  "uncertainties": [], "change_log": []
}
```

块类型：`heading / paragraph / caption / equation / table / reference`；
flags：`needs_review / heading-uncertain / unicode-math-check-glyphs / margin-note / ocr-unverified`。

## 能力边界

- 双栏/多栏阅读顺序还原（XY-cut + 宽间隙切分）、页眉页脚剔除、边注标记、断词修复；
- 无框线表格启发式检测 → Markdown 草表，复杂表头/合并单元格须按 flag 人工复核；
- 公式作结构元素识别与线性化，编号自动关联，数学语义需对照页面渲染图核对；
- 无文字层页面 OCR 回退，OCR 结果一律标 `ocr-unverified`。

## 验证记录

解析器在双栏论文 arXiv:1706.03762（15 页）上实测：15/15 页文字层识别，章节层级 1/2 级正确还原，双栏阅读顺序正确（含通栏图题注打断），表格 2/2 检出，公式编号关联正常；详见 `examples/minimal-example.md`（示例输出）。

## 维护

- 启发式阈值集中在 `pdf_extract.py` 的 `split_thresh / tgap` 与各正则，调参见 `references/method.md`；
- 不随仓库分发任何案例答案或预提取结果；所有输出必须从实际输入现场解析。
