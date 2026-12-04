# 实体类型定义（受控词表）

抽取实体时 `type` 只能取下列 10 类。拿不准时优先选更具体的类；都不适合则不抽取，不要硬归类。

| 类型 | 定义 | 例子 | 跨篇合并性 |
|-|-|-|-|
| Researcher | 论文作者或被提及的研究者/团队 | "Zhang et al."、"the authors" 具体化后的人名 | 可合并（同名需核对是否为同一人，拿不准保持分离） |
| Material | 材料/化学物种的概念类别 | graphite、LiFePO4、perovskite | 跨篇默认候选裁决（同名可能对应不同配方或物理样品） |
| Method | 方法、模型、算法、实验技术 | DFT、XRD、graph neural network | 概念级可合并（名称/别名匹配且属性无冲突；特定实现或模型实例另建节点） |
| Task | 研究任务/应用场景/ benchmark 任务 | oxygen evolution reaction、band-gap prediction | 可合并 |
| Metric | 评价指标 | overpotential at 10 mA/cm2、F1 score | 可合并（注意单位与定义一致性，写入 attributes） |
| Conclusion | 论文的论断/发现（含限定条件） | "X 在 Y 条件下优于 Z" | **不可跨篇合并**（结论绑定其论文语境；跨篇用 supports/contradicts 边连接） |
| Sample | 具体物理样品/试样 | "the as-prepared Zn-I2 cell S-3" | **不可跨篇合并**（同名≠同一样品） |
| Dataset | 具体数据集/语料 | Materials Project 某快照、自建 200 组数据 | **不可跨篇合并**（同名需证据才可合并，默认分离） |
| Condition | 实验/计算条件 | "1 M ZnSO4 电解液，25 °C" | **不可跨篇合并** |
| Value | 具体数值结果（含单位与不确定度） | "234 mAh g-1 after 500 cycles" | **不可跨篇合并** |

## 抽取规则

1. 实体必须真实出现在论文文本中，name 使用原文写法（首选用作 canonical 的最完整形式）；缩写、大小写变体、全简称写入 `aliases`。
2. 术语首次出现若原文给出"全称（缩写）"，全称作 name，缩写入 aliases，引文必须包含该定义句。
3. 关键属性写入 `attributes`（如 Metric 的单位、Value 的数值与单位、Condition 的温度/浓度），不同论文的同名实体属性冲突时**不得合并**。
4. 区分作者自述与他人转述：实体的引入语境影响关系边的 `source_role`；转述他人工作的结论实体在 `note` 中标注被转述。
5. 不抽取：泛化常识概念、未在文中出现的对象、仅出现在图表像素/补充材料中的内容（本语料包不提供，不得推断）。
