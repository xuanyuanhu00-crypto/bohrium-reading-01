# 最小调用示例（示意输出，非正式案例结果）

> 说明：本示例演示完整调用流程与输出形态。输入为一篇公开预印本（Vaswani et al., "Attention Is All You Need", arXiv:1706.03762v7），输出为开发期冒烟测试的**示意结果**，用于说明接口，不冒充平台正式案例的评测结果。

## 输入

- `paper.pdf`：论文 PDF（本例 15 页，含文本层）。
- `case.json`（Harbor 运行时位于 `/input/case.json`，此处为示意）：

```json
{
  "case_id": "smoke-test-transformer",
  "output_contract": {"assertions": "array",
                      "verification": "object"}
}
```

## 调用步骤

```bash
# 1. 分页提取
python scripts/extract_pages.py paper.pdf work/pages.json
# -> OK extractor=pdftotext pages=15 chars=59103 low_text_pages=none

# 2-4. Agent 阅读 pages.json 的 Abstract/Conclusions，拆解断言并逐字绑定证据；
#      每条证据用下式定位页码与偏移：
python scripts/locate_evidence.py work/pages.json "achieves 28.4 BLEU"
# -> {"found": true, "matches": [{"page": 1, "start": 2593, ...}], ...}

# 5-6. 机检
python scripts/validate_nanopubs.py work/nanopubs.json work/pages.json work/report.json
# -> {"n_assertions": 3, "n_errors": 0, "n_warnings": 0, "passed": true}   exit 0

# 7. 组装 result.json
python scripts/assemble_result.py case.json work/nanopubs.json work/report.json output/result.json --pages work/pages.json
# -> OK status=success contract_fields=2 unfilled=0 errors=0
```

## 示意输出（断言条目 1 条，完整 3 条见测试记录）

```json
{
  "id": "NP-smoke-A001",
  "statement": "The Transformer achieves 28.4 BLEU on the WMT 2014 English-to-German translation task.",
  "statement_lang": "en",
  "subject": {"text": "the Transformer model", "type": "method"},
  "relation": "measured_as",
  "object": {"text": "BLEU score on WMT 2014 English-to-German", "value": 28.4, "unit": "BLEU"},
  "qualifiers": {"population_or_scope": "WMT 2014 English-to-German translation task"},
  "strength": {"level": "established", "source_wording": "achieves"},
  "evidence": [{
    "quote": "Our model achieves 28.4 BLEU on the WMT 2014 English-\n                                                  to-German translation task, improving over the existing best results, including\n                                                  ensembles, by over 2 BLEU.",
    "page": 1, "section": "Abstract",
    "locator": {"start": 2593, "end": 2853},
    "support": "direct"
  }],
  "provenance": {"paper_title": "Attention Is All You Need",
                 "authors": ["Ashish Vaswani", "Noam Shazeer", "..."],
                 "year": 2017, "journal": null, "doi": null,
                 "version": "preprint", "source_file": "paper.pdf",
                 "extraction": {"extractor": "pdftotext", "n_pages": 15}},
  "confidence": {"level": "high", "basis": "直接证据＋数值一致"},
  "flags": []
}
```

注意：quote 保留了 PDF 提取文本的原始断行与缩进，locate_evidence.py 的归一化（连字、断行连字符、空白折叠）使其仍可机检命中；这正是"逐字复制、不改写"规则的体现。

另附可重复生成和机检的 [20 条合成断言题集](assertion-set-20.json)，生成器为 `build_assertion_set.py`。题集只演示 12 类关系、条件—数值对应、表格和间接推论接口，不是正式案例答案或真实科研数据。
