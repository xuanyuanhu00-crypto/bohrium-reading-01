# 文献总结与结构化笔记

参赛 Skill 从真实材料生成按论文原章节组织的笔记。JSON 按 ID 关联主张、页码或段落和逐字证据，Markdown 用于阅读和核查。原文报告、作者解释和模型推断在笔记中有独立类型。

## 调用与自查

1. 参照 `SKILL.md` 读取案例及材料，按 `references/paper-note-template.md` 保存 `paper-note.json` 和 `paper-note.md`，文件放在同一输出目录。
2. 安装依赖并执行机检与装配。

```sh
python -m pip install -r requirements.txt
python scripts/validate_note.py /app/output/paper-note.json --check-files
python scripts/assemble_result.py /input/case.json /app/output/paper-note.json /app/output/result.json
python scripts/case_contract.py /input/case.json /app/output/result.json
```

案例字段与默认字段不同或需要进一步归纳时，把按原文补齐的业务字段写入 `case-fields.json`，用 `--fields` 参数重跑装配。核对案例定义的字段类型、状态与出处。自查流程见 [最小示例](examples/README.md)。

## 适用范围

输入可以是可读取的论文 PDF、附真实段落定位的文本或兼容的解析 JSON。PDF 读取依赖环境工具。扫描件、缺页及无法归属的图表需回看原页或标为不确定。机检覆盖 Schema、断开的引用、被引证据的逐字摘录、直接观测数值/条件与引文的一致性、作者解释的归因措辞及 `not_reported` 出处；引文是否真正支持完整语义仍需回查材料。

笔记 Schema 与校验器沿用已有 Scientific Reading Partner，参赛包新增案例入口和 `result.json` 装配器。

开发期复验保留了原论文笔记及其父包证据。删除节级归属、把直接观测的支撑证据改成只有背景关系，两种变更都会被发现。最终 `sources` 同时列出证据锚点和对应主张 ID。新增回归还覆盖缺失逐字摘录、观测数值不在支持引文、作者归因混入直接观测、解释缺少归因措辞及结构化未报告项的装配保留。运行 `PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tests` 自查。

## 可靠性、维护与复用

- **独立验收**：[最小示例](examples/README.md) 提供完整 `paper-note.json/.md`、源文本和动态 case，可离线复核证据、未报告项及最终 `result.json`。`python examples/self_check.py` 一键执行 11 项自检步骤和无支持数值故障注入，生成 [自检报告](examples/self-check-report.json)。
- **重复运行**：每次修改后同步更新 JSON、Markdown 和证据链接，再运行 `--check-files`。该模式会核对产物非空及 `documents[].file` 指向源文件的实际 SHA-256，因此源文件须位于笔记目录下的相对路径。机器状态保持 `unreviewed`，只有研究者实际核对后才记录 `verified`。
- **故障定位**：Schema/ID 错误、缺少逐字摘录、数值条件不符、作者归因混用及未报告项越界分别报错；依赖不可用时须明确记录未机检，不得跳过校验后宣称通过。
- **维护约束**：修改字段时同步更新 Schema、模板、校验器和示例；个人见解文件仅在收到并确认真实研究者输入后创建，不用任务条件冒充个人认知。
- **复用边界**：模板和 ID 结构可迁移到其他论文，但原章节标题、条件、证据和未报告范围必须从当前材料重建。

## 创新证据（开发期消融）

运行 `python examples/ablation.py` 可复现 [消融报告](examples/ablation-report.json)。仅做 JSON Schema 校验的基线接受全部四类语义错误；当前校验检出 4/4：无支持数值、作者归因混入直接观测、缺失逐字摘录、未报告项引用未知文档，同时接受正确观测和有效作者解释共 2/2。该结果说明跨记录证据语义的增量价值，不代表完整科学语义已自动证明。
