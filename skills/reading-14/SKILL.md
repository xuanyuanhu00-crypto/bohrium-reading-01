---
name: nanopub-extract
description: >
  Decompose a scientific paper's key conclusions into atomic, individually
  falsifiable assertions with bound verbatim evidence spans and full source
  provenance, and export a machine-readable nanopublication structure that
  passes deterministic anchor/number/correspondence/strength/attribution checks. Use when a task requires
  extracting claims or key conclusions from a paper (PDF or text), structuring
  assertions with subjects, relations and evidence locations, verifying that
  each claim is really supported by the cited passage, or producing
  traceable, downstream-parsable knowledge units. Do not use for free-form
  summarization, translation, question answering from memory, or writing
  review text; this skill decomposes what the source actually states, it does
  not reinterpret it.
---

# 科研断言抽取（原子断言、逐字证据、来源可溯、机检可过）

把真实科研论文中的关键结论拆成**一条条可独立判断真假的科研断言**（Nanopublication 风格知识单元），为每条断言绑定**逐字证据片段＋页码＋字符偏移**，记录**来源元数据**（标题/作者/年份/DOI/版本），并输出**通过机检的可机器读取 JSON**。确定性工作（提取、定位、机检、组装）全部由脚本完成（0 次模型请求）；模型只做"读题、选段、拆断言、定关系、判强度、修复"四类语义判断。

## 何时使用

- 任务要求从论文中抽取关键结论、亮点、结论段，输出断言级知识结构；
- 要求每条断言绑定证据片段与原文位置（页码/段落/偏移），可逐条回查；
- 要求断言主体、关系、限定条件、强度措辞忠实于原文，未报告的内容明确标注。

**不要**用于：整段摘要式概括、翻译、脱离原文的问答、对结论科学正确性的背书。本 Skill 抽取的是原文实际陈述的内容。

## 输入

- `/input/case.json`：含 `case_id` 与材料路径；
- `/input/task.md`：含任务要求与 `output_contract` 字段名；
- 实际材料：论文 PDF（或 `.txt`/`.md` 全文文本）。**读实际文件**，不要凭材料标签猜测内容。

## 输出

- `/app/output/result.json`：契约输出（含 `output_contract` 全部字段 + `case_id` + 状态/证据/不确定性/变更记录）；
- `/app/output/nanopubs.json`：完整断言结构（机器可读取主产物）；
- `/app/output/nanopubs.md`：人读版交付物（逐条：断言、证据引文、页码、来源，供人工检查）。

## 工作流（按顺序执行，确定性步骤先做）

> **路径约定**：下文 `scripts/...` 指本 Skill 安装目录下的脚本（评测环境通常为 `/skills/weekly-skill/scripts/...`）。请用该**绝对路径**调用（如 `python /skills/weekly-skill/scripts/extract_pages.py ...`），不要依赖当前工作目录。

1. **读题**：读 `/input/case.json` 与 `task.md`，取得 `case_id`、材料路径、`output_contract` 字段名；圈定任务要求的断言数量与范围。**不要凭文件名或领域标签假设内容**，以实际提取的文本为准。
2. **提取**（0 次模型请求）：
   ```bash
   python scripts/extract_pages.py <material.pdf> /app/work/pages.json
   ```
   得到分页文本（每页 `page`/`chars`/`text`）与 `low_text_pages` 预警。加密/无法提取 → 状态记 `cannot_judge`，写明原因，不编造；低文本页超过 1/3 → 疑似扫描件，转 OCR（见"异常处理"）。
3. **圈定关键结论区**（模型）：在 `pages.json` 中定位摘要（Abstract）、结论（Conclusions）、结果与讨论各节末段、Highlights——关键结论的高密度区。每案例抽取 10–30 条断言；正文过长时按"摘要＋结论 → 结果各节末段"分批，每批即时落盘。
4. **断言拆解**（模型）：按 `resources/assertion-rules.md` 与 `resources/relation-vocabulary.md` 执行：
   - 一条断言 = 一个可独立判真假的命题；并列句、因果链拆成多条（机制断言与结果断言分开）；
   - 条件与限定范围（温度、浓度、体系、方法、数据集）保留在 `qualifiers`，不得丢弃导致断言过宽；
   - 主体—关系—客体按 12 类受控词表填写，**关系方向**（谁作用于谁）不得颠倒；
   - 强度措辞沿用原文层级（证实/表明/初步表明/有望），记入 `strength`；
   - 字段定义见 `resources/field-dictionary.md`，条目模板见 `resources/nanopub-entry.template.json`。写入 `/app/work/nanopubs.json`。
5. **证据定位**（0 次模型请求）：对每条断言，从 `pages.json` **逐字复制**支撑该断言的最小充分片段（判据见 `resources/evidence-criteria.md`），运行：
   ```bash
   python scripts/locate_evidence.py /app/work/pages.json "<quote>"
   ```
   取返回的 `page`/`start`/`end` 填入 `evidence.locator`（引文较长时用 `@文件` 传入）。区分 `direct`/`indirect`（indirect 必须在 `note` 写推论链）；找不到支撑片段的断言不得写成事实——降级或移入 `not_reported`。
6. **机检**（0 次模型请求）：
   ```bash
   python scripts/validate_nanopubs.py /app/work/nanopubs.json /app/work/pages.json /app/work/report.json
   ```
   六类基础检查：E1 字段/嵌套类型/受控词表；E2 每条证据引文逐字命中所引页（含 locator 偏移复核）；E3 断言、object.value 和 qualifiers 中的数值必须出现在其证据引文中；E4 措辞强度一致性；E5 疑似重复断言；E6 来源元数据（DOI 格式/年份区间/标题、作者数组和来源文件）。另执行 E7 条件—数值对应（`respectively` 有序列表及可解析表格的精确行、条件列和单位）、E8 因果归因（因果关系的证据措辞、局部否定、唯一因果的排他性证据，以及因果方向：证据中主体在因果提示词之前、客体在其后时不得反向断言，`E8_CAUSAL_DIRECTION_REVERSED`）和 E9 比较组（比较级断言必须保留证据中的比较基准，缺失记 `E9_COMPARISON_GROUP_MISSING`，与证据不同的记 `E9_COMPARISON_GROUP_MISMATCH`；比较组可写入断言或 `qualifiers.comparison_group`）。产出同时绑定断言与 pages SHA-256 的 `report.json`。
7. **修复**（模型）：逐项修复 errors——引文未命中 → 回步骤 5 逐字复制；数值不在证据 → 补短证据或收窄断言；条件—数值错配 → 按 `respectively` 顺序或表格行列改正断言，不得只补入含全部数字的引文；唯一因果无排他性证据 → 删除「唯一/仅由/sole cause」，或改为原文明确列出的共同因素；强度失配 → 降级；来源缺失 → 补录或 `null`。重跑步骤 6 至 errors=0。warnings（证据过长/疑似重复/间接缺注）尽量修复，无法修复的在 `uncertainty` 说明。退出码非 0 时不得宣称"已核验"。
8. **组装**：
   ```bash
   python scripts/assemble_result.py /input/case.json /app/work/nanopubs.json /app/work/report.json /app/output/result.json --pages /app/work/pages.json
   ```
   案例业务字段待补或类型不符时，脚本会列出缺口。把有证据的值写入 JSON 对象，通过 `--fields` 重跑，再用 `python scripts/case_contract.py /input/case.json /app/output/result.json` 检查。装配脚本会对当前 nanopubs/pages 现场调用 `validate_nanopubs.validate` 重跑全部机检；输入 report 只用于比对/审计，绝不直接采信其 `passed/n_errors/errors`。`verification.details` 是现场结果，`supplied_report` 和 `report_mismatched_fields` 保留审计信息；外部报告与现场结果不一致时至少降为 `partial`，即使伪造报告填了正确哈希也不能成功。缺少 `--pages` 同样不能成功。`run_status` 仅接受 `in_progress/success/partial/cannot_judge/refused`，不能提升验证或审计结果；非法值和 `in_progress` 输出为 `partial`，空断言不得为 `success`。通过机检后逐条反问原文是否真的支持该主体、方向、条件和强度，尤其是摘要中的机制推测和图表中的对照；对 `causes/enables/inhibits/requires` 另问证据是否只是观测或相关，对「唯一/仅由/sole cause」另问原文是否明确排除了其他因素。无法由当前确定性规则覆盖者列入人工复核，不得因 errors=0 推断全部语义均已证明。`--fields` 不得覆盖已验证的 assertions、sources 或 verification。另保存 `nanopubs.json` 与 `nanopubs.md`（见 `resources/output-contract.md`）。

## 异常处理

| 情况 | 处置 |
|---|---|
| 扫描件/无文字层 | 有 OCR 工具：渲染低文本页并识别，结果补入 `pages.json`（`extractor` 记 `ocr+...`，写入 `change_log`）；无 OCR：`status=partial`，仅覆盖已提取页并在 `uncertainty` 说明 |
| 加密/权限受限 | 提取失败 → `status=cannot_judge`，产出空结构的 `result.json`，不编造 |
| 双栏错行导致引文夹入邻栏 | 缩短 `quote` 到单栏内连续片段（半句也可，≥12 归一化字符），或用多个 evidence 条目分别绑定；不得为匹配改写文字 |
| 证据仅在图/表像素中 | `support=indirect`，`note` 说明，`confidence=low`，`flags` 加 `figure_only_evidence`；表内数字/图注文本可直接引用 |
| 断言找不到支撑片段 | 全文关键词检索确认后，移出 `assertions`，列入 `not_reported` 或降级，不得充数 |
| 材料内部冲突（两处数值/结论不一致） | 并置双方，`flags` 加 `conflict_with_<A00X>`，`uncertainty` 写明位置与差异，不调和；该断言 `confidence` 降为 `medium` 及以下 |
| 元数据缺失（预印本无 DOI/期刊） | 对应字段 `null`，`version=preprint`，`flags` 加 `unverified_metadata`；不得凭记忆补 DOI |
| 超长论文（>40 页或 >20 万字符） | 分批处理并即时落盘；预算不足时优先保证摘要与结论区断言的完整机检，其余标 `partial` |

## 约束

- 资源 ≤50 个 UTF-8 文本文件、单文件 ≤500KB、总量 ≤2MB、无符号链接；
- 预算每案例 64 次模型请求 / 900 秒 / 单次 16384 tokens（含推理）。确定性提取、定位、机检、组装 0 次请求；模型只做读题、选段、拆解、定关系、判强度、修复、收口；
- 不写死机器绝对路径、不调用特定模型接口、无模型专属命令（多 agent 兼容）；
- 不编造：未报告、无法判断、材料冲突分别如实标注；示意输出必须标"示例"；机检未通过的锚点不得宣称"已核对"。
