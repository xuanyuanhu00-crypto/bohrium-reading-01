# 科研断言抽取 Skill（nanopub-extract）

把真实科研论文中的关键结论拆成**原子断言、逐字证据、来源可溯**的可机器读取结构，面向"拆得细、对得上、追得回、读得懂"四个 Nanopublication 高频难点。

## 设计原则

- **确定性脚本做结构与校验，模型只做语义判断。** 分页提取、证据定位（页码＋字符偏移）、E1–E8 机检、契约组装全部由 Python 确定性完成（0 次模型请求）；模型只做读题、圈定结论区、拆解断言、定关系类型、判强度措辞、按机检修复、收口。
- **多 agent 兼容。** 智能在脚本里，不在某个 agent 的提示词格式里；SKILL.md 只写接口与契约，任何 agent 都能跑同一套脚本得到字节级一致的可核验结构。
- **机检兜底防编造。** 证据必须逐字命中所引页（E2）、断言数值必须出现在证据中（E3）、措辞强度必须与证据一致（E4）、DOI/年份/作者必须真实（E6）——机检未通过不得宣称已核验。

## 文件结构

```
SKILL.md                        # 薄接口：触发条件/输入输出/工作流/异常处理
README.md                       # 本说明
GITHUB_URL.txt                  # 作品 GitHub 公开链接（第一行）
scripts/
  extract_pages.py              # PDF → pages.json（分页文本 + 扫描件预警，pdftotext/pypdf 回退）
  locate_evidence.py            # 逐字引文 → 页码+字符偏移（连字/断行/空白归一化容错）
  validate_nanopubs.py          # 断言机检 E1–E8 + W1–W2 → report.json
  assemble_result.py            # 合并 → result.json（契约）+ nanopubs.json / nanopubs.md
resources/
  nanopublication.schema.json   # 断言条目 JSON Schema（draft 2020-12）
  nanopub-entry.template.json   # 断言条目模板
  field-dictionary.md           # 字段定义与填写规则
  assertion-rules.md            # 断言粒度判据、并列/因果拆解、强度分级、去重合并
  relation-vocabulary.md        # 关系类型受控词表（12 类）与方向约定
  evidence-criteria.md          # 证据最小充分性、direct/indirect、冲突处置
  output-contract.md            # result.json / nanopubs.json / nanopubs.md 契约
  edge-cases.md                 # 扫描件、加密、双栏、跨图表、元数据缺失等
examples/
  minimal_example.md            # 最小调用示例（含标注为"示例"的输出）
  build_assertion_set.py        # 可重复生成 20 条合成断言题集（非科学数据）
  assertion-set-20.json         # 20 条带逐字证据和偏移的合成断言
  assertion-pages.json          # 与题集对应的两页合成文本
  assertion-case.json           # 动态 output_contract 示例
  assertion-set-20.report.json  # 开发期机检结果：20 条、0 错误、0 警告
tests/
  test_semantic_validation.py     # 条件—数值对应、因果归因及强度回归测试
  test_adversarial_regressions.py # 否定因果、表格、来源及输入绑定回归测试
  test_assembly_validation.py     # 现场重验、伪造报告、状态边界与空断言回归测试
```

## 依赖与安装

- Python 3.9+；标准库即可运行全部四个脚本（`locate_evidence` 被 `validate_nanopubs` 同目录引用）。
- PDF 输入优先用系统 `pdftotext`（`-layout`），缺失时自动回退 `pypdf`/`PyPDF2`；两者都不可用时按 SKILL.md 降级：用 harness `pdf-text-tool` 取文本落成 `.txt`，再构造同构的 `pages.json`。
- 运行环境工具：`pdf-text-tool`、`pdf-render-tool`、`ocr-tool`（评测沙箱提供）。

## 使用流程

```bash
# 1. 提取（0 次模型请求）
python scripts/extract_pages.py <material.pdf> /app/work/pages.json

# 2. 模型圈定 Abstract/Conclusions 等关键结论区，拆解断言并逐字绑定证据 → nanopubs.json

# 3. 每条证据定位（0 次模型请求）
python scripts/locate_evidence.py /app/work/pages.json "<quote>"

# 4. 机检（0 次模型请求）
python scripts/validate_nanopubs.py /app/work/nanopubs.json /app/work/pages.json /app/work/report.json

# 5. 模型按未通过项修复 nanopubs.json，重跑 4 至 errors=0

# 6. 组装契约 + 人读版
python scripts/assemble_result.py /input/case.json /app/work/nanopubs.json /app/work/report.json /app/output/result.json --pages /app/work/pages.json
```

## 20 条合成断言题集

`examples/assertion-set-20.json` 覆盖数值测量、有序 `respectively` 对应、管道表格单元格、比较、因果、抑制、相关、类别、组成及一条明确标注的间接推论。所有文本均标为 `synthetic_fixture`，不代表真实科研数据。可从 Skill 根目录重建并复验：

```bash
python examples/build_assertion_set.py
python scripts/validate_nanopubs.py examples/assertion-set-20.json \
  examples/assertion-pages.json examples/assertion-set-20.report.json
python scripts/assemble_result.py examples/assertion-case.json \
  examples/assertion-set-20.json examples/assertion-set-20.report.json /tmp/assertion-result.json \
  --pages examples/assertion-pages.json
python scripts/case_contract.py examples/assertion-case.json /tmp/assertion-result.json
```

开发期实际复验为 20 条断言、0 个错误、0 个警告；正式固定案例仍须重新抽取和核验，不得直接套用示例断言。

## 输入要求

- `/input/case.json`：含 `case_id` 与材料路径；`/input/task.md`：含任务要求与 `output_contract` 字段名。
- 材料：论文 PDF（优先）或全文文本。**读实际文件内容**，不凭标签猜测。

## 断言条目格式

见 `resources/field-dictionary.md` 与 `resources/nanopublication.schema.json`。每条断言：`id`（`NP-<case>-A000`）、`statement`（单一可判真假命题）、`subject`/`relation`/`object`（12 类受控词表，方向不可颠倒）、`qualifiers`（条件与限定范围）、`strength`（established/suggestive/speculative ＋ 原文措辞）、`evidence[]`（逐字 `quote` + `page` + `locator` 偏移 + `direct`/`indirect`）、`provenance`（标题/作者/年份/DOI/版本）、`confidence`。

## 证据绑定约定

- `locator` 的 `start`/`end` 一律由 `locate_evidence.py` 生成，指回 `pages.json` 原始页文本，不手填；
- quote 保留 PDF 提取文本的原始断行与缩进，归一化（连字 `ﬁ/ﬂ`、断行连字符、空白折叠）只做匹配容错，**不得人工改写**；
- 一条断言可由多个 evidence 条目支撑（摘要主张＋正文数据），重复命题合并为一条、多处片段并列。

## 未绑定标注规则

- 找不到支撑片段：移出 `assertions`，列入 `not_reported`，不得充数；
- 证据仅在图形像素中：`support=indirect` + `confidence=low` + `figure_only_evidence`；
- 材料内部冲突：并置双方 + `conflict_with_<A00X>`，不调和。

## 限制（诚实声明）

开发期用含 PDF 连字、同页重复引文及带符号小数的样本核验。定位能回到第二次出现的原始位置，并能识别由负值改为正值、或以数字子串冒充原值。引文是否支持正确的主体、关系方向、适用条件和因果强度仍需语义复核。

- 断言拆解、关系类型选择、强度分级为模型语义判断，机检覆盖 E1–E8：字段与词表、逐字锚点、数值、强度、重复、元数据、条件—数值对应及因果归因，**但语义忠实度（如 subtle 的限定丢失）仍需人工复核**；
- 双栏论文中夹入邻栏文字的引文可能定位失败，需缩短片段或拆多段绑定；
- 扫描件依赖 OCR 质量；纯图形数据无法逐字核验时一律降级，不当作 direct 证据。

## 维护

- 版本：v1.0（2026-12）；受控词表扩展须同步 `resources/relation-vocabulary.md`、`nanopublication.schema.json` 与 `validate_nanopubs.py`。
- 复用：`field-dictionary.md` / `relation-vocabulary.md` / `evidence-criteria.md` 可直接迁移到其它学科的断言抽取任务。
- 自测：`PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tests`（合成样例，含正/反两例）。

## 可靠性、维护与复用

- **独立验收**：最小示例和二十条题集均可离线运行。题集生成器只使用标准库，校验报告通过 `assertions_sha256` 和 `pages_sha256` 绑定当前断言及页面文本。装配传入 `--pages` 时会调用同一 `validate_nanopubs.validate` 核心对当前输入现场重验；外部 report 仅用于比对/审计，其 `passed`、`n_errors`、`errors` 不作为验证事实。外部报告与现场结果任一校验字段不一致、缺失 pages 或输入哈希变化均不能 `success`。`python examples/self_check.py` 一键执行 14 项自检步骤及语义错误、伪造通过报告故障注入，生成 [自检报告](examples/self-check-report.json)。
- **重复运行**：比较断言数、错误/警告、证据页码与偏移及报告哈希，不要求结果文件路径相同。`verification.details` 永远来自现场重验，`verification.supplied_report` 保留外部报告，`report_mismatched_fields` 列出差异。`run_status` 只接受 `in_progress/success/partial/cannot_judge/refused`，其中 `in_progress` 输出为 `partial`，非法值降为 `partial`；声明状态不能把失败的现场验证或不一致报告提升为成功，空断言也不能成功。
- **异常恢复**：引文定位失败、数值不符、条件错配、因果证据不足分别按 E2/E3/E7/E8 修复；无法修复的断言移入未报告或降级，不删除错误记录充数。
- **维护约束**：关系词表、Schema、字段字典、校验器和二十条题集须同步更新。题集全部标记 `synthetic_fixture`，真实案例必须重新抽取，不能直接提交示例断言。
- **复用边界**：十二类关系、定位器和校验规则可迁移到其他学科；语义原子性、证据最小充分性及作者归因仍需逐条人工抽查。

## 创新证据（开发期消融）

运行 `python examples/ablation.py` 可复现 [消融报告](examples/ablation-report.json)。只核对逐字引文和数字的基线接受条件—数值错配、表格错配、无排他证据的唯一因果及把共现写成直接因果；E7/E8 检出 4/4，且普通观测、有直接证据的因果及间接假设性因果共 3/3 通过。该消融证明新增对应与归因规则相对基础锚点检查的价值，不是基础 Agent 对照。
