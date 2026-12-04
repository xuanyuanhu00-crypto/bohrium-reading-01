# 边缘情况与异常处理

## 扫描版 PDF（无文本层）
- 判据：extract_pages.py 报告的 low_text_pages 超过总页数 1/3。
- 处置：环境有 OCR 工具时，对低文本页渲染成图后 OCR，将结果按页补入 pages.json（extractor 记 `ocr+<原提取器>`，该操作写入 change_log）；无 OCR 工具 → status=partial，仅对已提取页出断言，uncertainty 说明"第 x–y 页无文本层，未覆盖"。
- 禁止：凭论文标题猜测内容补断言。

## 加密/权限受限
- extract_pages.py 退出码 2 且报 encrypted → status=cannot_judge，result.json 照常产出（nanopublications 为空数组），说明原因。

## 双栏/跨栏断行
- pdftotext -layout 下双栏引文可能夹入邻栏文字，导致 locate_evidence.py 找不到。
- 处置：缩短 quote 到单栏内连续片段（半句也可，≥12 归一化字符）；或对同一句用两个 evidence 条目分别绑定。不得为匹配而改写文字。

## 证据跨图表
- 表内数字：pdftotext 通常保留数字本体，直接引用该行文本；E3 只检查数字是否出现，E7 进一步检查可解析表格的行标签、列条件与 object.value。列错位导致行列无法恢复时，不得仅凭数字齐全判为对应正确，应标人工复核。
- 图注（Figure N. ...）：可作为 direct 证据引用。
- 仅图形像素：见 evidence-criteria.md §4，标 figure_only_evidence、降 confidence。

## 断言找不到支撑片段
- 见 evidence-criteria.md §6。移出 assertions，列入 not_reported 或降级，不得保留为"事实"。

## 断言与证据冲突 / 材料内部冲突
- 并置双方，flags 加 conflict_with_<A00X>，uncertainty 写明位置与差异，不调和。

## 元数据缺失
- 首页无 DOI/期刊信息（预印本常见）→ 对应字段 null，version=preprint，flags 加 unverified_metadata；不得凭记忆补 DOI。
- 作者列表被首页截断（"et al."）→ 按可见部分著录并在 uncertainty 注明。

## 超长论文（>40 页或 >20 万字符）
- 分批：摘要＋结论 → 结果各节末段 → 讨论。每批断言即时追加写入 work/nanopubs.json 落盘。
- 预算不足时优先保证摘要与结论区断言的完整机检，其余标 partial。

## 非英文/非论文材料
- 非英文论文：照常抽取，statement_lang 记实际语言，locate/validate 脚本语言无关。
- 材料不是论文（专利、网页、报告）：仍按断言-证据-来源结构抽取，provenance.journal 填 null、version=unknown，uncertainty 注明材料类型。

## 运行预算耗尽风险
- 每完成一个阶段立即落盘（pages.json → nanopubs.json → report.json → result.json 骨架）；
- 最后 1/4 预算时：停止新增断言，跑 validate_nanopubs.py 修复 errors，跑 assemble_result.py 保底输出 result.json，再视余量改进。
