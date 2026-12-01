# 最小调用示例（示意）

> 本文件仅说明接口与使用流程；以下输出为**示例**，来自对公开论文 arXiv:1706.03762 的一次本地演示运行，**不是**正式测试案例的结果。

## 输入

- 一份双栏科研 PDF（示例：`1706.03762.pdf`，15 页，arXiv 双栏排版）

## 调用

```bash
python scripts/pdf_extract.py 1706.03762.pdf --out work/parsed --ocr
```

## 示意输出

运行摘要（stdout）：

```json
{
  "status": "success",
  "page_count": 15,
  "counts": {
    "blocks": 274, "sections": 26, "tables": 2, "equations": 4,
    "pages_without_text_layer": 0, "pages_ocr": 0
  },
  "uncertainties": 0
}
```

`document.json` 节选（示例）：

```json
{
  "sections": [
    {"title": "Abstract", "level": 1, "page": 1, "block_id": "p1-b3"},
    {"title": "1 Introduction", "level": 1, "page": 2, "block_id": "p2-b1"},
    {"title": "3.2.1 Scaled Dot-Product Attention", "level": 2, "page": 4, "block_id": "p4-b4"},
    {"title": "References", "level": 1, "page": 10, "block_id": "p10-b9"}
  ],
  "blocks": [
    {"id": "p4-b4", "page": 4, "bbox": [107.5, 388.9, 296.3, 401.2],
     "type": "heading", "text": "3.2.1 Scaled Dot-Product Attention",
     "provenance": "text-layer", "flags": []},
    {"id": "p4-b7", "page": 4, "bbox": [113.0, 489.0, 296.0, 512.0],
     "type": "equation",
     "text": "Attention(Q, K, V ) = softmax( QK^T / sqrt(d_k) )V (1)",
     "provenance": "text-layer", "flags": ["eqno:1", "unicode-math-check-glyphs"]}
  ],
  "tables": [
    {"block_id": "p8-b3", "page": 8, "needs_review": true,
     "markdown": "| Model | BLEU EN-DE | BLEU EN-FR |\n|---|---|---|\n| ... | ... | ... |"}
  ],
  "uncertainties": [],
  "change_log": ["header/footer artifacts removed: 2 repeated margin strings"]
}
```

## 后续动作（由 Agent 按 SKILL.md 执行）

1. 复核带 flags 的块：上例中 `p4-b7`（公式字形核对）、`p8-b3`（表格逐格核对）；
2. 按任务要求完成问答/提取，结论标注 `block_id` + 页码；
3. 组装 `result.json`：`case_id` + output_contract 全部字段 + status + 证据定位 + uncertainties。
