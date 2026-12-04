# 关系类型受控词表

`relation` 字段只能取下列值。方向约定：**subject 是关系的发出方，object 是承受方**。选不出时取 `other` 并在 statement 中保留原义，不得为套词表扭曲语义。

| relation | 含义 | 方向示例（subject → object） | 典型原文措辞 |
|---|---|---|---|
| has_property | 主体具有某性质/属性值 | catalyst X → high conductivity | exhibits, shows, has, 具有 |
| measured_as | 主体某指标被测得某数值（object 须带 value+unit） | overpotential → 320 mV | of 320 mV, reached 95%, 为…… |
| improves_over | 主体相对基线/对照有改进 | doped sample → pristine sample | enhanced vs, higher than, 优于 |
| outperforms | 主体性能超过另一具体方法/材料 | our device → state-of-the-art | outperforms, surpasses, 超过 |
| causes | 主体导致客体变化 | oxygen vacancies → band narrowing | leads to, results in, 导致 |
| enables | 主体使客体成为可能 | porous structure → fast ion transport | enables, allows, 实现了 |
| inhibits | 主体抑制客体 | coating → dendrite growth | suppresses, inhibits, 抑制 |
| requires | 主体依赖客体条件 | synthesis → inert atmosphere | requires, 需要 |
| correlates_with | 主客体相关（因果未证） | defect density → activity | correlates, associated with, 相关 |
| is_a | 类别归属 | MXene → 2D material | is a kind of, 属于 |
| part_of | 组成关系 | carbon layer → composite | consists of, 包含 |
| other | 以上均不适用（须在 statement 保留原义） | — | — |

## 映射注意事项

1. **方向不可颠倒**："A 抑制 B"是 `A -inhibits-> B`，写成 `B -inhibits-> A` 属关系方向错误（评分点明确扣）。
2. 数值断言优先 `measured_as`；含明确对照对象时用 `improves_over`/`outperforms`，object.text 写对照名，提升幅度写入 statement 与 object.value。
3. `correlates_with` 与 `causes` 的区分以原文措辞为准：原文只说 associated/correlated 就不得标 causes。
4. 机制链（A enables B, B causes C）分两条断言，不用一条复合关系。
