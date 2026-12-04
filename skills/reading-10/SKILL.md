---
name: structured-note-taking
description: Create section-aligned research-paper notes with traceable evidence, preserving reported values, measurement conditions, author interpretations, limitations, and explicitly scoped not-reported records. Use when a case asks for a reusable paper summary, structured notes, or evidence-linked answers. Do not use for translation alone, PDF layout reconstruction, or knowledge-graph construction.
---

# 文献总结与结构化笔记

1. 读取 `/input/case.json`、`/input/task.md` 和实际材料。以案例的任务、语言、范围及 `output_contract` 为准。保留来源文件标识和原文标题，不从文件名推断学科、结论或 DOI。
2. 先记录原文的章节路径和物理页码、图表编号或段落标识。用环境中的 PDF 文本、渲染或 OCR 工具取材。多栏错序、图表或单位影响结论时，回查原页。无法可靠读取的段落记录位置、原因和影响。
3. 按原文章节写笔记。覆盖研究问题、数据与样品、方法及测量条件、主要发现、作者结论和限制。每条关键笔记保留原单位、条件、限定语，并绑定支持它的逐字摘录和定位。按 [笔记模板](references/paper-note-template.md) 区分原文报告、作者解释和模型推断：`direct_observation` 只写测量/图表/直接观察，`author_interpretation` 必须保留作者的归因或解释措辞，`ai_inference` 明示为模型推论。原文未报告、材料冲突和当前无法判断分别记录；任务要求但文中未报告的结果写入顶层 `not_reported`，记录检索范围、文档及所查证据，不得用推算值冒充原文报告值。原文的负结果与局限（作者自述限制、未评估项、无显著差异等）写入顶层 `limitations` 数组（`statement`/`scope`/`claim_ids`/`evidence_ids`/`document_ids`），逐条回链证据；成功笔记中证据含局限线索而 `limitations` 与 `not_reported` 均为空的，校验不通过。优先保存有证据的部分，再扩展覆盖范围。
4. 按 [Schema](references/paper-note.schema.json) 保存 `/app/output/paper-note.json` 和 `/app/output/paper-note.md`。`note.sections` 沿用论文的顺序与标题，通过 `claim_ids` 引用主张。`run.skill` 使用 `structured-note-taking`。作者结论仅按原文强度表述，机器校验通过也不用人工已核验状态。仅在实际收到研究者确认时才记录个人见解。
5. 从本 Skill 目录运行 `python scripts/validate_note.py /app/output/paper-note.json --check-files`。如使用兼容的上游解析包，加 `--source-bundle` 核对原证据和警告。`documents[].file.path` 必须是笔记目录下的可移植相对路径；该模式会重新读取源文件并核对声明的 SHA-256，源文件缺失或变更均不得通过。机检覆盖结构、引用、文件、被引证据的逐字摘录、直接观测数值/条件与引文的一致性（含时间、温度等边界条件：支持引文把数值与条件绑定时，陈述删去边界或错配条件均判失败）、作者解释的归因措辞（含 `caused/导致` 等中性因果措辞，不得登记为直接观测）、`not_reported` 出处引用及 `limitations` 负结果/局限登记。作者解释的归因措辞必须实际存在于支持引文，不能仅写在生成的主张中。机检不能证明全部语义正确，仍须回查原文。
6. 运行 `python scripts/assemble_result.py /input/case.json /app/output/paper-note.json /app/output/result.json`。装配会重新校验当前笔记、声明的源文件哈希及产物。若用上游解析包定位证据，装配时也传 `--source-bundle`。其他业务字段按题意从证据补齐，写成 JSON 对象并以 `--fields /app/work/case-fields.json` 重跑。用 `python scripts/case_contract.py /input/case.json /app/output/result.json` 检查案例字段、类型和状态。逐条回查比较对象、数值条件、样本范围及作者归因，正文、图表和限制至少各复核一条。

Python 校验依赖见 `requirements.txt`。环境无法安装依赖时，保存已完成的产物，并在案例 `result.json` 中如实标注部分完成和机检限制。完全无法读取材料时仍写出案例契约要求的 `result.json`，说明原因和可接管位置。
