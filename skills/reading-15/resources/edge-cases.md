# 异常与边缘情况处置

| 情况 | 识别 | 处置 |
|-|-|-|
| 输入是 PDF 而非 JSON 语料 | load_corpus 找不到 JSON 或段落数为 0 | 用 pdf-text-tool / pdftotext 提取全文，按段落切分并赋予自建 ID（`p-0001`…），在 result.json 注明"段落 ID 为自建，非原 PDF 页码"；扫描件先走 ocr-tool，仍无文本层 → `cannot_judge` |
| 段落 ID 缺失/重复 | load_corpus 警告 | 缺失由脚本生成 `Sx-auto-N` 并记警告；重复 ID 以首次出现为准并在 uncertainty 说明 |
| material.json 索引与 primary/secondary 段落数不符 | load_corpus 警告 | 以 primary/secondary 原文为准；差异写入 uncertainty |
| 只有汇总 material.json | 无 primary/secondary 文件 | 脚本按其内嵌 source 标签拆为 S1/S2；无标签时按出现顺序二分并在 uncertainty 明确标注该风险 |
| 根元数据错挂 | verify E6 | 根 DOI/title/authors 只属于 S1；S2 元数据只取清单中它自己的条目，没有则留空写"未报告" |
| 同名不同对象 | align 候选对 type_mismatch / 语义判断 | `keep_separate` 并写明区别依据 |
| 同对象不同名（别名未发现） | 两个节点语义相同但归一化名不同 | 不自动合并；模型确认后在 decisions.jsonl 显式 merge 并给原文依据；拿不准保持分离 |
| 关系证据冲突 | 两段引文对同一关系方向表述相反 | 保留双方：各建各的边或用 contradicts 连接两条 Conclusion，登记 conflicts.jsonl，不得抹平 |
| 跨篇数值/条件合并诱惑 | build 警告 cross_source_evidence | 删除或改写该边；数值结果按论文分别落在各自 Conclusion/Value 节点上 |
| 查询无结果 | query 返回 no_result | 如实写入 result.json；不补造答案 |
| 超长语料 | 段落 > 400 或字符 > 30 万 | 分批抽取（每批 15–25 段），每批落盘；预算紧张时优先摘要/方法/结果段落，并在 result.json 标明覆盖范围（`partial`） |
| 行内公式/上下标 | 语料已线性化（如 ZnI2、E = mc2） | 引文按线性化形式照抄；需要原始排版核对时查阅随附 publisher XML（若有），不得自行"还原"排版 |
| 图像/补充材料/底层数据 | 语料包明确不提供 | 不推断其中数值；相关内容写"未提供，未提取" |
| 增量更新旧节点对不上 | build --existing 无匹配 | 作为新节点编号；在 change_log 记 added_nodes；疑似同一对象时走候选对裁决而非静默新建 |

任何无法恢复的失败：状态记 `partial`/`cannot_judge`，写明失败点与可人工接管位置，并保留已完成的可用部分结果。
