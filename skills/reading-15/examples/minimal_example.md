# 最小调用示例（可执行合成夹具，非正式案例结果）

本目录的 `fixture/` 含两篇明确标注 `SYNTHETIC FIXTURE` 的短文，用于演示完整构建、对齐、方向核验和查询流程。它们不是真实论文，输出不构成平台评分或 Benchmark。

## 输入

- `fixture/input/corpus-manifest.json`：两篇各自独立的合成元数据；根标题和作者仅属于 S1。
- `fixture/input/primary-material.json`、`secondary-material.json`：各一个带 JATS 风格段落 ID 的段落。
- `fixture/entities.txt`、`relations.txt`：按 `resources/extraction-formats.md` 编写的逐行 JSON 示例抽取结果。
- `fixture/decisions.txt`：逐行 JSON 裁决，决定两个跨篇同名 `Sample A` 保持分离，并列出两篇证据段落。
- `fixture/case.json`：声明 `graph`、`queries`、`alignment` 三个业务字段。

两篇均出现 XRD，但 S1 的 `Sample A (S1 protocol)` 与 S2 的 `Sample A (S2 protocol)` 不是同一物理样品。两条 `applies_to` 证据均带 `subject_span`、`relation_span`、`object_span`。

## 调用

以下命令从 Skill 根目录执行；`/tmp/kg-demo` 可替换为用户指定的工作目录。

```bash
python scripts/load_corpus.py \
  --input-dir examples/fixture/input --out /tmp/kg-demo/work/corpus.json

python scripts/align_entities.py \
  --entities examples/fixture/entities.txt --out /tmp/kg-demo/work/alignment.json

python scripts/build_graph.py \
  --corpus /tmp/kg-demo/work/corpus.json \
  --entities examples/fixture/entities.txt \
  --relations examples/fixture/relations.txt \
  --alignment /tmp/kg-demo/work/alignment.json \
  --decisions examples/fixture/decisions.txt \
  --out /tmp/kg-demo/output/graph.json

python scripts/verify_graph.py \
  --graph /tmp/kg-demo/output/graph.json --corpus /tmp/kg-demo/work/corpus.json \
  --alignment /tmp/kg-demo/work/alignment.json --out /tmp/kg-demo/output/verification.json

python scripts/query_graph.py --graph /tmp/kg-demo/output/graph.json \
  --entity XRD --out /tmp/kg-demo/output/queries/entity.json
python scripts/query_graph.py --graph /tmp/kg-demo/output/graph.json \
  --relation applies_to --out /tmp/kg-demo/output/queries/relation.json
python scripts/query_graph.py --graph /tmp/kg-demo/output/graph.json \
  --source S2 --out /tmp/kg-demo/output/queries/source.json

python scripts/assemble_result.py \
  --case examples/fixture/case.json --output-dir /tmp/kg-demo/output \
  --corpus /tmp/kg-demo/work/corpus.json --alignment /tmp/kg-demo/work/alignment.json
python scripts/case_contract.py examples/fixture/case.json /tmp/kg-demo/output/result.json
```

Windows 环境可将 `/tmp/kg-demo` 换成一个已创建的本地工作目录；`query_graph.py` 会创建查询结果的父目录。装配时 `--corpus` 必填、`--alignment` 可选；脚本会现场重验图谱并重放三个查询，逐字段比较完整规范化 payload，而非仅检查状态或图谱哈希。

## 已执行的示意结果

本例于开发期实际执行，结果为：

- 2 个来源、2 个段落、4 条实体候选；
- XRD 方法概念自动对齐为 1 个节点，两个同名 Sample 依据人工决策保持分离；
- 最终 3 个节点、2 条边，6/6 条引文逐字核验通过；
- 2 条关系的方向均由显式片段确认，E8 错误和 W4 警告均为 0；
- 实体、关系、来源三类查询均返回 `ok`；
- `result.json` 为 `status=success`，动态字段类型检查通过。

`result.json` 关键字段摘录（示例）：

```json
{
  "case_id": "synthetic-graph-demo",
  "status": "success",
  "graph": {
    "path": "graph.json",
    "stats": {
      "n_nodes": 3,
      "n_edges": 2,
      "nodes_by_type": {"Method": 1, "Sample": 2},
      "edges_by_type": {"applies_to": 2}
    }
  },
  "queries": [
    {"query": {"kind": "entity", "value": "XRD"}, "status": "ok"},
    {"query": {"kind": "relation", "value": "applies_to"}, "status": "ok"},
    {"query": {"kind": "source", "value": "S2"}, "status": "ok"}
  ],
  "alignment": {"n_auto_merged": 1, "n_kept_separate": 1},
  "verification": {
    "status": "pass",
    "quote_check": {"verbatim_ok": 6, "total": 6},
    "direction_check": {"verified_evidence": 2, "unresolved_evidence": 0, "reversed_edges": 0}
  }
}
```

正式评分仍由平台在固定案例上执行；本例只证明提交包内的接口可以独立运行。
