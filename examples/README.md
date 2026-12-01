# 最小调用示例

> 本目录内容为**示例**：演示输入、调用方式与示意输出，不是正式案例结果。

## 输入

任意一份带原生文字层的科研论文 PDF（示例使用开放获取论文：
PLOS ONE《Hydration and strength development in blended cement with ultrafine
granulated copper slag》，15 页，双栏）。

## 调用

```bash
pip install -r ../requirements.txt

# 1) 解析 PDF -> paper.json / paper.md
python ../scripts/parse_pdf.py paper.pdf --out-dir ./demo-paper

# 2) 装配竞赛契约 -> result.json
python ../scripts/map_result.py --bundle ./demo-paper/paper.json \
  --case-id demo-01 --output ./demo-paper/result.json
```

## 示意输出（示例，节选）

`result.json`（节选，字段以真实案例 case.json 的 output_contract 为准）：

```json
{
  "case_id": "demo-01",
  "document": {
    "metadata": {
      "title": "Hydration and strength development in blended cement with ultrafine granulated copper slag",
      "publication_year": 2019,
      "doi": {"status": "unverified", "value": "10.1371/journal.pone.0215677"}
    }
  },
  "status": "partial",
  "status_reason": "0 个 error、1 个 warning/info 诊断，详见 uncertainty/not_reported。",
  "sources": [
    {"page": 1, "bbox": [0.058824, 0.946535, 0.479915, 0.956636],
     "quote": "10.1371/journal.pone.0215677", "block_id": null,
     "note": "metadata.doi: 带印刷页码的首页页脚 DOI (unverified)"}
  ],
  "uncertainty": [
    {"page": 4, "bbox": null, "quote": "", "block_id": null,
     "note": "TABLE_STRUCTURE_UNCERTAIN: 检测到表格线索，未能可靠还原全部行列和单元格。"}
  ],
  "not_reported": [],
  "change_records": [
    {"field": "status", "from": "partial", "to": "partial",
     "reason": "v0.1.1 run.status → contract status 枚举映射"}
  ]
}
```
