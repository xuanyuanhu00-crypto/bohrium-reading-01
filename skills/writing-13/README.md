# LaTeX 写作与编译

本 Skill 用于让已有 LaTeX 稿件在指定模板和工具链中可重复编译。入口为 `SKILL.md`。交付保留可编辑源文件、实际编译出的 PDF 和 `build-report.json`。

依赖 Python 3 和可用的 TeX 工具链。优先使用任务指定的 TeX 发行版。使用 `biblatex` 与 Biber 的项目需要完整支持它们的发行版。部分项目可用 Tectonic 回退，实际引擎写入报告。

在原项目的工作副本中运行：

```bash
python3 scripts/texbuild.py --list --project /app/work/project
python3 scripts/texbuild.py --project /app/work/project --clean --report /app/work/build-report.json
```

如果入口不唯一，使用 `--main` 明确指定项目相对路径。检查报告中的编译命令、退出码、本轮 PDF、未解析引用和构建日志。缺少引擎或模板依赖时，按 `SKILL.md` 保留可继续编辑的材料及具体缺口。

见[最小编译示例](examples/minimal-build.md)和[日志诊断目录](references/error-catalog.md)。
