# 实体对齐与合并规则

目标：**既不产生重复节点，也不把不同对象错误合并。** `align_entities.py` 先做确定性归一化与分组，模型只对 `candidate_pairs` 做裁决。

## 归一化（脚本完成）

NFKC（含 Unicode 上下标数字折叠，如 ZnI₂→ZnI2）→ 小写 → 希腊字母拼写化（α→alpha）→ 连字符/下划线/空白统一 → 去多余标点 → 词尾单复数 s 粗处理。归一化仅用于**发现候选**，合并仍需类型与属性检查。

## 自动合并（脚本完成，记入 merge_log）

1. 同篇内：归一化名称或别名相等且类型相同 → 合并。
2. 跨篇：Researcher / Task / Metric / Method 在归一化名称或别名相等且共享属性无冲突时自动合并概念节点。Method 表示可复用方法概念，不表示某篇论文的特定实现或模型实例。
3. 跨篇 Material 不自动合并。相同材料名可能对应不同配方或物理样品，均生成候选对，默认分离，由模型依据原文裁决。

## 候选对裁决（模型完成，写 decisions.jsonl）

以下情况脚本**不自动合并**，生成候选对，默认 `keep_separate`：

- 类型属于 Conclusion / Sample / Dataset / Condition / Value（跨篇同名 ≠ 同一对象）；
- 跨篇 Material（同名可能是不同配方或物理实例）；
- 类型不一致；
- 共享 attributes 有冲突（如同名 Method 的版本号不同）；
- 同名不同对象（homonym，如 "Mercury" 元素 vs 行星；材料领域的 "TEM" 等缩写多义）。

裁决规则：

1. `merge` 必须在 `rationale` 中给出原文依据（如两篇都定义了同一缩写的同一全称），并在 `evidence_paragraph_ids` 列出支撑段落。
2. 拿不准一律 `keep_separate`；保持分离永远不是错误，错误合并才是。
3. 同名不同对象必须 `keep_separate` 并在 rationale 写明二者区别。
4. **不得强迫每个别名都合并**；也**不得把不同论文的条件、样本、数值结果合成一个结论**。相同通用方法/材料术语不代表两篇使用了相同物理样品、模型实例、数据集或实验条件。

## 合并落账

`build_graph.py` 把每个候选对的决策（含自动决策）写入 `graph.json` 的 `merge_log`：`pair / decision(merged|kept_separate) / rationale / auto / evidence_paragraph_ids`。智能体的 `keep_separate` 裁决**优先于自动合并**：被裁决分开的实体会从自动合并组中拆出，落账为 `kept_separate`（rationale 说明裁决覆盖自动候选），同名不同对象（homonym）不会被静默合并。`verify_graph.py` 检查每个候选对都有 merge_log 记录（E5），缺失即核验失败；同一对实体同时出现 `merged` 与 `kept_separate` 的矛盾记录同样判 E5 失败。

## 增量更新

新增论文（secondary）进入已有图谱时：

- 既有节点 ID 保留（按归一化名称+类型匹配复用）；新增实体顺序编号。
- `change_log` 记录 added_nodes / updated_nodes（新增证据或别名）/ merged / conflicts。
- 新增论文带来的跨篇候选对同样走"候选对裁决"流程；新发现的矛盾用 `contradicts` 边或 `conflicts.jsonl` 登记，不得静默覆盖旧结论。
