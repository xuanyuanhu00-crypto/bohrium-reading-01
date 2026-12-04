# 最小编译示例

在空工作目录 `demo` 下保存 `main.tex`，使用以下示例内容。

```tex
\documentclass{article}
\begin{document}
\section{Example}\label{sec:example}
See Section~\ref{sec:example}.
\end{document}
```

从 Skill 目录运行 `python3 scripts/texbuild.py --project /app/work/demo --clean --report /app/work/demo/build-report.json`。具备所需引擎时，预期产出可打开的 `main.pdf`、实际日志与报告。确认报告中的 `success` 为 `true`，且 `undefined_references` 和 `undefined_citations` 都为空。这是接口示例，评测案例使用各自的原始材料。
