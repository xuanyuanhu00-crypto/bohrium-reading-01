# 文献知识图谱构建 Skill（literature-knowledge-graph）

从一组真实论文（组织方 JATS 段落 JSON 语料，或降级处理 PDF 全文）构建**带逐字证据的文献知识图谱**：实体识别与跨篇对齐、有证据才建边的关系抽取、来源绑定（source_id + 段落 ID + 逐字引文）、增量更新与真实查询。对应赛题四个考察点：**抽得准、连得对、对得齐、查得到/回得去**。

## 设计原则

- **确定性脚本做结构与校验，模型只做抽取与对齐决策。** 语料加载、名称归一化、候选对生成、图组装、引文逐字核验、查询全部由 Python（仅标准库）完成；模型只做读段落写 JSONL、裁决候选合并、按核验结果修复。任何 agent 跑同一套脚本得到一致的结构结果（多 agent 兼容）。
- **只建有证据的边。** 每条节点/边携带 `source_id + paragraph_id + 逐字引文`；`verify_graph.py` 对每条引文做逐字子串核验，通不过即失败。区分作者自述（`author_claim`）与他人转述（`citation_report`）。
- **跨篇合并保守。** Method/Task/Metric/Researcher 的概念节点可在名称或别名匹配且属性无冲突时归一合并；Material 需候选裁决；Conclusion/Sample/Dataset/Condition/Value 跨篇同名**默认保持分离**——相同术语不代表同一物理样品、模型实例、数据集或实验条件。每个候选对的合并/不合并决策都记入 `merge_log`。
- **来源元数据隔离。** 根级 DOI/title/authors 只属于第一篇；第二篇只用它自己清单条目的元数据。

## 文件结构

```
SKILL.md                          # 薄接口：触发条件/输入识别/工作流/异常处理
README.md                         # 本说明
GITHUB_URL.txt                    # 作品 GitHub 公开链接（第一行）
scripts/
  kgutil.py                       # 共享工具：名称归一化、JSONL 读写、受控词表常量
  load_corpus.py                  # 语料发现与规范化 → corpus.json（元数据隔离检查）
  align_entities.py               # 归一化、自动合并、跨篇候选对生成 → alignment.json
  build_graph.py                  # 图组装、稳定 ID、merge_log/change_log/conflicts → graph.json
  verify_graph.py                 # 引文逐字核验、端点/类型/归属/留痕检查 → verification.json
  query_graph.py                  # 实体/关系/来源/冲突/统计查询
resources/
  entity-types.md                 # 10 类实体定义与跨篇合并性
  relation-vocabulary.md          # 10 类关系受控词表（方向/条件/source_role）
  merge-rules.md                  # 对齐与合并规则（自动合并/候选对裁决/增量更新）
  extraction-formats.md           # entities/relations/conflicts JSONL 严格格式
  output-contract.md              # result.json 契约
  edge-cases.md                   # 异常与边缘情况处置表
  kg.schema.json                  # graph.json 结构 schema（draft-07）
examples/
  minimal_example.md              # 最小调用示例（标注为示例，非正式案例结果）
  fixture/                        # 可独立运行的双篇合成语料、抽取、决策与 case.json
tests/
  test_graph_semantics.py         # 方向、对齐、W1 及现场核验/完整查询重放回归测试
```

## 依赖与安装

- Python 3.9+，**仅标准库**，无需安装任何第三方包。
- PDF 输入的降级路径使用评测沙箱自带的 `pdf-text-tool` / `ocr-tool`（见 resources/edge-cases.md）。

## 使用流程

```bash
# 1. 加载语料（0 次模型请求）
python scripts/load_corpus.py --input-dir /input --out /app/work/corpus.json

# 2. 模型分批阅读 corpus.json 段落，按 resources/extraction-formats.md 写
#    /app/work/entities.jsonl 与 /app/work/relations.jsonl（每批 15-25 段，即写即存）

# 3. 对齐（脚本生成候选，模型裁决写 decisions.jsonl）
python scripts/align_entities.py --entities /app/work/entities.jsonl --out /app/work/alignment.json

# 4. 组装图谱（增量更新加 --existing）
python scripts/build_graph.py --corpus /app/work/corpus.json \
  --entities /app/work/entities.jsonl --relations /app/work/relations.jsonl \
  --alignment /app/work/alignment.json --decisions /app/work/decisions.jsonl \
  --out /app/output/graph.json

# 5. 核验（0 次模型请求；失败回到第 2/3 步修复）
python scripts/verify_graph.py --graph /app/output/graph.json --corpus /app/work/corpus.json \
  --alignment /app/work/alignment.json --out /app/output/verification.json

# 6. 至少 3 个真实查询，结果存 /app/output/queries/
python scripts/query_graph.py --graph /app/output/graph.json --entity "<名称>" --out /app/output/queries/q1.json

# 7. 现场重新核验、重放全部查询，再组装并检查案例交付物
python scripts/assemble_result.py --case /input/case.json --output-dir /app/output \
  --corpus /app/work/corpus.json --alignment /app/work/alignment.json
python scripts/case_contract.py /input/case.json /app/output/result.json
```

## 限制与自查

- 开发期使用铜渣水泥和锐钛矿两篇真实 PDF 的局部节选。XRD 方法节点对齐为一个，两篇材料各自的应用关系保持独立。实际执行实体、关系和来源三种查询。将旧查询混入当前结果时，装配会降为部分完成。

- 引文必须逐字；核验 E1–E8 任一失败都需修复后才能宣称"已核对"，W4 表示方向尚未确认。
- 跨篇数值/条件合并会被脚本标记（W1 `cross-source evidence` 警告）。未处置的 W1 会使结果为 `partial`；人工核查后在图谱 `warning_adjudications` 记录 `code=W1`、`edge_id` 和非空 `rationale`，再重跑图谱核验及全部查询，不能只删除警告。
- 语料包不含图像像素、补充附件与底层数据；其中数值一律"未提供，未提取"。
- 自查：`PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tests`。

## 维护

受控词表（实体 10 类、关系 10 类）定义在 `scripts/kgutil.py` 与 `resources/` 对应文档中，两处需同步修改；新增类型后运行上述 unittest 回归。

## 可靠性、维护与复用

- **独立验收**：[最小示例](examples/minimal_example.md) 自带双篇合成语料、抽取 JSONL、人工分离决策和动态 case，可离线执行加载、对齐、建图、核验、三类查询及装配。`python examples/self_check.py` 一键执行 22 项自检步骤及过期查询、伪造查询 payload、伪造核验报告故障注入，生成 [自检报告](examples/self-check-report.json)。
- **重复运行**：核验报告和查询均绑定 `graph_sha256`，但哈希和 `status` 不是可信凭据。`assemble_result.py` 必须用 `--corpus` 指定当前语料，可用 `--alignment` 指定对齐报告；它调用 `verify_graph` 核心函数现场重验，并调用 `query_graph` 核心函数重放每个查询，比较排序键、紧凑分隔符的完整规范化 JSON payload。任何已保存报告或查询与现场结果不一致都会使结果至少降为 `partial`，伪造元数据不能得到 `success`。图谱改变后必须重跑核验与查询；输出父目录自动创建，无需依赖个人目录结构。
- **异常恢复**：候选对默认分离；人工合并必须有理由和有效证据段落。明确反向或否定关系为 E8，方向未定为 W4，不能用共现替代方向证据。自动合并前比较整个连通分量，空属性实体不得桥接版本冲突。
- **维护约束**：实体/关系词表、Schema、对齐规则、示例和测试须同步修改；`corpus-manifest.json` 的 case_id 会传入图谱，根元数据仍仅属于第一篇。
- **复用边界**：合成示例只验证接口。真实双篇任务必须逐篇保留 source_id、JATS 段落 ID、条件和冲突，不能把同名通用术语当作同一物理样品或模型实例。

## 创新证据（开发期消融）

运行 `python examples/ablation.py` 可复现 [消融报告](examples/ablation-report.json)。只做引文和同名合并的基线不标记反向/未决方向，并会合并跨篇同名 Sample 和 Material；当前方法标记 2/2 方向问题并阻止两类误合并，主动和被动两个正确方向均通过，通用 Method 仍合理合并。该结果证明方向片段和来源约束的增量价值，不是基础 Agent 对照。
