# 最小调用示例（自包含合成 PDF）

> 本示例只演示接口与验收流程，不是正式案例结果。PDF 由标准库脚本生成，无需下载论文，也无需模型请求。

## 输入与调用

从 Skill 根目录执行。`/tmp/reading01-demo` 可替换为一个不存在或可新建的工作目录。

```bash
python -m pip install -r requirements.txt

# 1) 生成一页合成论文：标题、章节、两段正文和一张 3×2 线框表
python examples/make_demo_pdf.py /tmp/reading01-demo/paper.pdf

# 2) 解析并独立校验；--out-dir 必须是新目录，防止覆盖旧结果
python scripts/parse_pdf.py /tmp/reading01-demo/paper.pdf \
  --out-dir /tmp/reading01-demo/run1
python scripts/validate_paper.py /tmp/reading01-demo/run1/paper.json

# 3) 按动态 output_contract 装配并检查
python scripts/map_result.py \
  --bundle /tmp/reading01-demo/run1/paper.json \
  --case examples/fixture/case.json \
  --output /tmp/reading01-demo/run1/result.json
python scripts/case_contract.py \
  examples/fixture/case.json /tmp/reading01-demo/run1/result.json
```

`examples/fixture/case.json` 声明 `document`、`sections`、`tables` 三个业务字段。真实案例需改用 `/input/case.json`；额外业务字段用 `--fields` 补齐。

## 已执行的示意结果

开发期实际执行得到：

- `paper.json` 为 `succeeded`，完整 Schema 和证据引用校验通过；
- 解析出 1 张 3 行、2 列表格，保留 `Mix／28 d／CS3／42.6／CS4／45.0` 单元格；
- `result.json` 为 `status=success`，含 9 条来源定位；
- 合成论文未提供作者和出版年份，因此保留两项元数据 `not_reported`，不猜测补全；
- 动态字段名称和类型检查通过。

## 重复运行与故障排查

再次验收时使用新的输出目录，例如 `run2`：

```bash
python scripts/parse_pdf.py /tmp/reading01-demo/paper.pdf \
  --out-dir /tmp/reading01-demo/run2
```

`parse_pdf.py` 拒绝覆盖已有 `--out-dir`，这是防误覆盖设计，不是解析失败。比较两次运行时应核对页数、区块角色、表格单元格、issue 和证据坐标；相同输入的文件内容哈希应一致，run_id 和时间戳可以不同。

- `OCR_REQUIRED`：文字层缺失，需要 OCR 或人工接管。
- `OCR_REGION_REVIEW_REQUIRED`：只复核指定图像区域，不要覆盖同页原生文本。
- `TABLE_STRUCTURE_UNCERTAIN`：保留可见文本并标为 `partial`，不要猜表格。
- 缺少依赖：先执行 `python -m pip install -r requirements.txt`，不要声称机检已运行。
