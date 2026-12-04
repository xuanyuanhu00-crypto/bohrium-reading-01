---
name: literature-knowledge-graph
description: 从一批真实论文（JATS 段落 JSON 或 PDF 全文）构建带逐字证据的文献知识图谱：实体识别与跨篇对齐、有证据才建边的关系抽取、来源绑定（source_id + 段落 ID + 逐字引文）、增量更新与真实查询。当用户要求对论文集做实体/关系抽取、文献知识图谱构建、跨论文实体对齐或别名归一、证据绑定与溯源、图谱查询或增量更新时使用。不适用于：凭常识补全论文中不存在的实体或关系、把不同论文的样品/条件/数值合并为单一结论、脱离原文引文的自由问答。
---

# literature-knowledge-graph：带证据的文献知识图谱构建

把一组真实论文转化为一个**可机检的知识图谱**（`graph.json`）：每个实体节点和每条关系边都绑定 `source_id + paragraph_id + 逐字引文`，跨篇同名概念的对齐/不合并决策全部留痕，支持至少 3 类真实查询与增量更新。设计目标对应四个问题：**抽得准**（实体必须真实出现在文中）、**连得对**（关系类型/方向/条件与原文一致）、**对得齐**（别名归一有依据，不错并不误并）、**查得到、回得去**（每条结论可回到原文段落）。

## 原则

- **确定性脚本做结构与校验，模型只做抽取与对齐决策。** 语料加载、名称归一化、候选对生成、图组装、引文逐字核验、查询全部由 `scripts/` 下 Python 完成；模型只做读段落、写抽取 JSONL、裁决候选合并、修复核验失败项。
- **只建有证据的边。** 无逐字引文的节点/边不得进入图谱；共现、综述转述、推测不得写成直接证据。区分 `author_claim`（作者自述）与 `citation_report`（转述他人工作）。
- **跨篇合并保守。** Researcher/Task/Metric 及无属性冲突的通用 Method 概念可在名称或别名匹配时自动合并；Material 跨篇同名必须人工裁决；样品、数据集、实验条件、数值结果、结论**跨篇一律默认不合并**。相同术语不代表同一物理对象或模型实例。
- **来源元数据隔离。** 根级 DOI/title/authors 只属于第一篇（primary）；第二篇的元数据只来自它自己的清单条目，不得套用第一篇。

## 输入识别（第 0 步，必做）

1. 读任务说明（Harbor：`/input/task.md` 与 `/input/case.json`；交互使用：用户给定材料与要求）。若 `case.json` 含 `output_contract`，其全部字段必须原样出现在最终 `result.json` 中，并附 `case_id`。
2. 定位语料文件：`corpus-manifest.json`（DOI/作者/来源哈希/许可）、`material.json`（两篇正文段落汇总索引）、`primary-material.json`（原论文）、`secondary-material.json`（新增论文）。**以实际文件内容为准，不凭文件名或领域标签假设内容。**
3. 位置标识是组织方的 JATS 段落 ID，**不是 PDF 页码**；不得把自建页码称为原 PDF 页。若输入是 PDF 而非 JSON 语料，按 `resources/edge-cases.md` 降级处理。

## 工作流程（必须按序执行）

### 1. 加载语料（0 次模型请求）

```bash
python scripts/load_corpus.py --input-dir /input --out /app/work/corpus.json
```

- 产出 `corpus.json`：sources 注册表（S1=primary，S2=secondary，各自元数据）、全部段落（source_id + paragraph_id + text）、根元数据归属记录、警告。
- 检查统计与警告：段落数明显不符、ID 缺失、文本为空时，先人工查看原文件结构再继续；无法解析 → 状态记 `partial`/`cannot_judge` 并说明。

### 2. 分批抽取（模型，分批落盘）

按 `resources/extraction-formats.md` 的严格格式，分批阅读段落并写出：

- `/app/work/entities.jsonl`：每行一个实体候选（name、type、aliases、attributes、evidence[]）。
- `/app/work/relations.jsonl`：每行一条关系候选（type、subject、object、conditions、source_role、evidence[]）。

规则：

- 实体类型只用 `resources/entity-types.md` 的定义；关系类型只用 `resources/relation-vocabulary.md` 的受控词表。
- 每条 evidence 的 `quote` 必须**逐字复制**自 corpus.json 对应段落，不得改写；行内公式/上下标按语料中的线性化形式引用。
- 每批 15–25 个段落，写完一批立即落盘再读下一批，防止上下文溢出；两篇论文都可在同一批抽取，但 evidence 的 source_id 不得张冠李戴。
- 论文未报告的内容不抽取、不推测；图像像素、补充附件、底层数据未提供时，不得推断其中数值（edge-cases.md）。

### 3. 实体对齐（脚本生成候选，模型裁决）

```bash
python scripts/align_entities.py --entities /app/work/entities.jsonl --out /app/work/alignment.json
```

- 脚本按归一化名称分组：同篇重复自动合并；跨篇仅 `Researcher/Task/Metric/Method` 同名或别名匹配且共享属性无冲突时自动合并概念节点；`Material` 跨篇同名生成候选对，默认保持分离，由模型结合配方和物理实例证据裁决；`Sample/Dataset/Condition/Value/Conclusion` 跨篇同名只生成候选对，默认保持分离。
- 模型逐个审阅 `candidate_pairs`，写 `/app/work/decisions.jsonl`（每行：`{"a":..., "b":..., "decision":"merge|keep_separate", "rationale":"...", "evidence_paragraph_ids":[...]}`）。合并必须给出原文依据和有效证据段落；同名不同对象（同名冲突）必须 `keep_separate` 并写明理由。`keep_separate` 裁决优先于自动合并组：被裁决分开的实体会从自动合并组拆出，不会被静默合并，merge_log 落账为 `kept_separate`；同一对实体出现 merged 与 kept_separate 并存的矛盾记录时核验判失败。规则详见 `resources/merge-rules.md`。

### 4. 组装图谱（含增量更新）

```bash
python scripts/build_graph.py --corpus /app/work/corpus.json \
  --entities /app/work/entities.jsonl --relations /app/work/relations.jsonl \
  --alignment /app/work/alignment.json --decisions /app/work/decisions.jsonl \
  --conflicts /app/work/conflicts.jsonl \
  --out /app/output/graph.json
# 增量更新：加 --existing <已有graph.json>，既有节点ID保留，新增/合并/冲突写入 change_log
```

- 节点 ID 稳定（N0001…），边 ID 稳定（E0001…）；merge_log 记录每个候选对的决策与依据；`contradicts` 边自动生成 conflicts 条目；跨 source 证据的边标记待人工确认（不得把两篇的条件/样本/数值合成一个结论）。
- `conflicts.jsonl` 可选，模型用于登记源内/源间冲突（每行：`{"topic":..., "refs":["Nxxxx"|"Exxxx"...], "note":..., "sources":["S1","S2"]}`）；未报告项与冲突必须保留，不得抹平。

### 5. 机检核验（0 次模型请求）

```bash
python scripts/verify_graph.py --graph /app/output/graph.json --corpus /app/work/corpus.json \
  --alignment /app/work/alignment.json --out /app/output/verification.json
```

- 错误项（必须修复）：引文非逐字、source_id/paragraph_id 不存在、边端点缺失、类型越出词表、候选对缺 merge_log 记录、人工合并缺原文依据、跨篇 Material 自动合并、根 DOI 错挂到 S2、方向片段无效或证据明确表达反向关系。
- 警告项（人工确认）：跨 source 证据边、孤立节点、低覆盖类型、无法从明确片段或 `A-relation-B` 语序判定的关系方向。方向存疑不得标为已核验；局部否定不能作为正向证据，含转折/多分句时按边条件选择子句。未处置 W1 使结果为 `partial`；确认跨篇证据无混淆后，在 `graph.warning_adjudications` 记录 `code=W1`、`edge_id` 和非空 `rationale`，再重跑核验和查询。
- 退出码非 0 → 回到第 2/3 步修复，直至错误清零；实在无法修复的条目删除并在 result.json 的 uncertainty 中说明。

### 6. 真实查询（至少 3 个，结果入 result.json）

```bash
python scripts/query_graph.py --graph /app/output/graph.json --entity "<名称>"        # 实体中心子图+证据
python scripts/query_graph.py --graph /app/output/graph.json --relation outperforms  # 某类关系全部边+证据
python scripts/query_graph.py --graph /app/output/graph.json --source S2             # 某论文贡献的节点与边
python scripts/query_graph.py --graph /app/output/graph.json --conflicts             # 冲突/未合并/未决清单
```

- 至少执行 3 个查询（建议覆盖：实体、关系、冲突三类），把每个查询的选择器、完整结果子图、证据分别存入 `/app/output/queries/*.json`（`--out` 参数）。
- 查询无结果也是合法结果，如实记录，不得补造。

### 7. 输出 result.json

```bash
python scripts/assemble_result.py --case /input/case.json --output-dir /app/output \
  --corpus /app/work/corpus.json --alignment /app/work/alignment.json
python scripts/case_contract.py /input/case.json /app/output/result.json
```

`--corpus` 必填，`--alignment` 可选；装配脚本调用 `verify_graph` 核心函数对当前 graph/corpus/alignment 现场重新核验，并调用 `query_graph` 核心函数重新执行 `queries/*.json` 的每个选择器。它比较已保存核验报告与现场报告，也比较每个查询的**完整规范化 JSON payload**（字典排序、数组保序，包含结果和证据），不得只信 `verification.status` 或 `graph_sha256`。伪造元数据、嵌套结果被篡改或任何报告/查询不一致均不得为 `success`，有图内容时至少降为 `partial`；`result.verification` 使用现场报告。补充任务特定的业务字段时传 `--fields`。保留已有证据的部分图谱并标明缺口；W1 仍须按第 5 步记录人工 adjudication，现场重验不会自动关闭它。

## 诚实性硬规则

1. 实体与关系必须真实出自原文；未报告写"未报告"，无法判断写明原因，材料冲突并置双方及出处——三者不得写成事实。
2. 引文必须逐字；机检未通过的条目不得宣称"已核对"。
3. 不得把不同论文的条件、样本、数值结果合并为单一结论；不得强迫每个别名都合并；通用术语相同不代表同一物理样品/模型实例/数据集/实验条件。
4. 不编造软件状态、文献元数据、数值或 benchmark 分数。

## 异常处理速查

PDF 输入、扫描件、段落 ID 缺失、同名实体、关系证据冲突、查询无结果、超长语料、增量更新时旧节点对不上：见 `resources/edge-cases.md`。

## 资源清单

- `scripts/load_corpus.py`：语料发现与规范化（manifest/material/primary/secondary → corpus.json，元数据隔离检查）。
- `scripts/align_entities.py`：名称归一化、自动合并、跨篇候选对生成。
- `scripts/build_graph.py`：图组装、稳定 ID、merge_log/change_log/conflicts、增量更新。
- `scripts/verify_graph.py`：引文逐字核验、端点/类型/归属/合并留痕检查。
- `scripts/query_graph.py`：实体/关系/来源/冲突四类查询。
- `scripts/kgutil.py`：共享工具（归一化、JSONL 读写）。
- `resources/`：实体类型、关系词表、合并规则、抽取格式、输出契约、边缘情况、kg.schema.json。
- `examples/minimal_example.md`：最小调用示例（标注为示例，非正式案例结果）。
- `tests/`：合成语料端到端自测（开发用）。
