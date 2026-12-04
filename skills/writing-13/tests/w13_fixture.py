"""Materialize the minimal LaTeX fixture used by test_texbuild.py.

The project contains a figure, a table, an equation, cross-references and
a .bib bibliography -- everything the SKILL workflow is supposed to handle.
Stdlib only; the PNG is generated procedurally so no extra dependency is
needed and the fixture is byte-deterministic.
"""
import os
import struct
import zlib

MAIN_TEX = r"""\documentclass{article}
\usepackage{graphicx}
\usepackage{amsmath}
\usepackage{booktabs}
\title{Minimal Build Fixture}
\author{Fixture Author}
\begin{document}
\maketitle
\section{Introduction}\label{sec:intro}
This fixture exercises Figure~\ref{fig:plot}, Table~\ref{tab:results}
and Equation~\eqref{eq:loss} together with
citations~\cite{smith2020,lee2021}.
Section~\ref{sec:method} describes the method.
\section{Method}\label{sec:method}
\begin{equation}\label{eq:loss}
\mathcal{L}(\theta) = \sum_{i=1}^{n} (y_i - f_\theta(x_i))^2
\end{equation}
\begin{figure}[ht]
\centering
\includegraphics[width=0.5\textwidth]{figs/plot.png}
\caption{Synthetic convergence plot.}\label{fig:plot}
\end{figure}
\begin{table}[ht]
\centering
\begin{tabular}{lrr}
\toprule
Model & Accuracy & Loss \\
\midrule
A & 0.91 & 0.12 \\
B & 0.94 & 0.09 \\
\bottomrule
\end{tabular}
\caption{Synthetic results.}\label{tab:results}
\end{table}
\bibliographystyle{plain}
\bibliography{refs}
\end{document}
"""

REFS_BIB = r"""@article{smith2020,
  author  = {Smith, Jane and Doe, John},
  title   = {A Synthetic Study of Convergence},
  journal = {Journal of Fixtures},
  year    = {2020},
  volume  = {12},
  pages   = {1--9}
}

@inproceedings{lee2021,
  author    = {Lee, Kim},
  title     = {Reference Convergence in Practice},
  booktitle = {Proceedings of the Test Conference},
  year      = {2021},
  pages     = {10--15}
}
"""


def _png_bytes(width=64, height=48):
    """A tiny truecolor PNG generated with stdlib only."""
    def chunk(tag, data):
        raw = struct.pack(">I", len(data)) + tag + data
        return raw + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    rows = b""
    for y in range(height):
        rows += b"\x00" + bytes(((x + y) * 3) % 256 for x in range(width * 3))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


MAIN_TEX_ZH = r"""\documentclass{ctexart}
\usepackage{graphicx}
\usepackage{booktabs}
\title{中文构建夹具}
\author{夹具作者}
\begin{document}
\maketitle
\section{引言}\label{sec:intro}
本夹具检验中文正文、图~\ref{fig:plot}、表~\ref{tab:results}
与文献引用~\cite{zhang2022} 的构建链路。
\section{方法}\label{sec:method}
实验在 85°C 湿热条件下进行，效率保持率为 91.2\%。
\begin{figure}[ht]
\centering
\includegraphics[width=0.5\textwidth]{figs/plot.png}
\caption{合成收敛曲线。}\label{fig:plot}
\end{figure}
\begin{table}[ht]
\centering
\begin{tabular}{lrr}
\toprule
模型 & 准确率 & 损失 \\
\midrule
甲 & 0.91 & 0.12 \\
乙 & 0.94 & 0.09 \\
\bottomrule
\end{tabular}
\caption{合成结果。}\label{tab:results}
\end{table}
\bibliographystyle{plain}
\bibliography{refs}
\end{document}
"""

REFS_BIB_ZH = r"""@article{zhang2022,
  author  = {Zhang, Wei and Li, Na},
  title   = {A Synthetic Chinese Fixture Reference},
  journal = {Journal of Fixtures},
  year    = {2022},
  volume  = {3},
  pages   = {20--28}
}
"""


def build_fixture(root, layout="flat", broken=False):
    """Create the fixture under ``root``; return the main .tex path.

    layout="flat"   -> main.tex + refs.bib + figs/plot.png at root
    layout="nested" -> main entry point in src/ (tests nested entry points)
    layout="zh"     -> Chinese ctexart project (UTF-8, CJK text, refs + figure)
    broken=True     -> injects an undefined control sequence
    """
    root = os.path.abspath(root)
    if layout == "nested":
        main_dir = os.path.join(root, "src")
    else:
        main_dir = root
    figs = os.path.join(main_dir, "figs")
    os.makedirs(figs, exist_ok=True)

    tex = MAIN_TEX_ZH if layout == "zh" else MAIN_TEX
    bib = REFS_BIB_ZH if layout == "zh" else REFS_BIB
    if broken:
        tex = tex.replace("\\section{Method}", "\\sectioon{Method}").replace(
            "\\section{方法}", "\\sectioon{方法}")
    main_path = os.path.join(main_dir, "main.tex")
    with open(main_path, "w", encoding="utf-8") as fh:
        fh.write(tex)
    with open(os.path.join(main_dir, "refs.bib"), "w", encoding="utf-8") as fh:
        fh.write(bib)
    with open(os.path.join(figs, "plot.png"), "wb") as fh:
        fh.write(_png_bytes())
    return main_path
