# LaTeX error catalog: symptom → root cause → fix

Each entry: the log pattern (as classified by `texbuild.py`), the usual root cause, and the minimal fix. Always fix the **first** error in the log order within its category; later errors in the same pass are often cascades.

## 1. Infrastructure / files

| Symptom | Root cause | Fix |
|-|-|-|
| `File 'xxx.sty' not found` | Package not installed, or template ships its own `.sty` not on the path | Check the project dir for the file first; if the template ships it, keep the relative path. If it is a CTAN package, install via the distribution (tlmgr/MiKTeX console) or, if offline, vendor the `.sty` next to the main file and record it. Do not delete the `\usepackage` if the document needs the package. |
| `File 'xxx.cls' not found` | Template class file missing from the case materials | **Stop.** This is a material gap: report it in `result.json.uncertainties` and ask/flag for the missing file. Do not substitute a generic class (`article`) silently — that changes the template and breaks 模板适配. |
| `File 'fig.pdf' not found` / `Unknown graphics extension` | Wrong path, case mismatch (Linux is case-sensitive), missing extension, or `.eps` under pdflatex | Fix the path/case; add extension-agnostic `\includegraphics{fig}`; convert eps→pdf if the engine is pdflatex; record the conversion as a change. |
| `I can't find file 'xxx'` (for `\input`/`\include`) | Subfile path wrong, or `\subfix`/`\import` semantics | Correct relative path; prefer `\input{sections/intro}` relative to main file dir. |

## 2. Preamble and packages

| Symptom | Root cause | Fix |
|-|-|-|
| `Option clash for package xxx` | Class already loads `xxx`; preamble reloads with different options | Remove the duplicate `\usepackage`, or move its options to `\documentclass[...]` / `\PassOptionsToPackage`. Check the `.cls` source for what it already loads. |
| `Undefined control sequence` (preamble) | Command belongs to a package not loaded | Identify the providing package (`texdef`, CTAN, or the catalog below), add `\usepackage`, rebuild. If the class forbids the package (e.g. some classes forbid `geometry`, `titlesec`), use the class's own mechanism instead. |
| `Command \xxx already defined` | Two packages define the same macro (classic: `algorithmic` vs `algpseudocode`; `amsthm` vs class-defined theorems) | Drop one package; or load in the order the class expects; or `\let\old\relax` before redefinition only when semantics are identical. |
| Common providers | `\si`/`\SI`→`siunitx`; `\includegraphics`→`graphicx`; `\toprule`→`booktabs`; `\cref`→`cleveref` (load **last**); `\lstlisting`→`listings`; `\algorithm`→`algorithm`/`algorithm2e`; `\ce`→`mhchem`; `\mathbb`→`amssymb` | — |

## 3. Math

| Symptom | Root cause | Fix |
|-|-|-|
| `Missing $ inserted` | `_`, `^`, or a math command in text mode | Wrap the math in `$...$`; for a literal underscore in text use `\_`; check URLs — use `\url{}`. |
| `Double subscript` / `Double superscript` | `x_i_j` | Disambiguate: `x_{i_j}` or `{x_i}_j` per intended meaning (preserve the source's meaning; if ambiguous, flag it). |
| `! Misplaced alignment tab character &` | `&` outside a table/align | Escape as `\&` in text. |
| Multi-line alignment broken | `eqnarray` (deprecated, bad spacing) | Convert to `amsmath` `align`/`split`, preserving equation numbers and `\label`s exactly. |
| `\tag` conflicts | Manual tags clash with `amsmath` numbering | Use one numbering scheme; keep the source's numbering. |

## 4. Structure / environments

| Symptom | Root cause | Fix |
|-|-|-|
| `\begin{x} ended by \end{y}` | Mismatched or missing `\end` | Match pairs from the reported line upward; the l.<n> line is where TeX *noticed*, not where the cause is. |
| `Runaway argument? ... File ended while scanning` | Unclosed `{` before end of file | Search backward for the unbalanced brace; a `%`-commented `}` is a classic cause. |
| `Extra }, or forgotten \endgroup` | Stray `}` or `\end{...}` without `\begin` | Remove the stray token; check copied snippets from other documents. |
| `Missing \end{document}` | Truncated file or earlier fatal | Ensure the file ends with `\end{document}`; fix the earlier error first. |
| Unicode errors (`Package inputenc Error: Unicode char ... not set up`) | Non-ASCII char under pdflatex+inputenc, or stray full-width punctuation in a Chinese draft | Replace full-width ，。（） with ASCII in math/code contexts, or switch engine to xelatex **only if the template permits it**; record the change. |

## 5. Tables and floats

| Symptom | Root cause | Fix |
|-|-|-|
| `Extra alignment tab has been changed to \cr` | More `&` than columns declared | Fix the column spec or the row; count `&` per row = columns − 1. |
| `Misplaced \noalign` / `\hline` errors | `\hline`/`\midrule` not at row start | Put rules directly after `\\`; prefer booktabs (`\toprule \midrule \bottomrule`) when the template wants three-line tables. |
| Overfull hbox in a table | Column too wide | Use `p{width}` or `tabularx` `X` columns; reduce to `\small`/`\footnotesize` only if template allows; never `\resizebox` body text. |
| `Float(s) lost` / floats piling up | `[h]` obsession blocking the queue | Use `[htbp]`, add `\clearpage` where acceptable, check `\usepackage{placeins}` + `\FloatBarrier`. |
| `Unknown float option H` | `float` package not loaded | Add `\usepackage{float}` (check class compatibility first). |

## 6. References and bibliography

| Symptom | Root cause | Fix |
|-|-|-|
| `Reference 'x' undefined` after ≥2 passes | `\label` missing or key typo | Add the missing `\label` at the captioned object, or fix the key. If the labeled object does not exist in the material, flag `uncertainties`. |
| `Citation 'x' undefined` | Key absent from `.bib`, or bib step not run | Run the bib pass (texbuild does this). If the key is truly absent, search the case material for the full reference; add it only if the material supplies it, else flag `missing-bib-entry`. |
| `I found no \citation commands` / `I found no \bibdata` | bibtex ran but aux has no citations — wrong bib tool (biblatex needs **biber**), or bib pass run in wrong directory | Use biber for biblatex; run in the main-file directory. |
| `Package biblatex Warning: Please (re)run Biber` | Normal mid-sequence state | Continue the pass sequence. |
| Multiply-defined labels | Same `\label` twice (often duplicated figure) | Rename the duplicate and update its `\ref`s; record the change. |
| Natbib/biblatex style mismatch | `\bibliographystyle` with biblatex, or `style=` option wrong for the template | Follow the template's documented bibliography setup exactly. |

## 7. Fonts and CJK

| Symptom | Root cause | Fix |
|-|-|-|
| `fontspec error: font-not-found` | Named font not installed in the evaluation image | Use the font-discovery tool / `fc-list` to pick an installed font; for Chinese drafts prefer the template's ctex defaults (`\documentclass[UTF8]{ctexart}` auto-selects Fandol). Record the substitution. |
| `Missing character: There is no X in font` | Glyph absent in current font | Engine/font mismatch; fix the font choice, never delete the character silently. |
| ctex + pdflatex | ctex requires xelatex for full function | The detector in texbuild already picks xelatex when ctex is present. |

## 8. Cascades and capacity

- `TeX capacity exceeded` is almost never a memory problem: it is a runaway macro caused by an earlier error. Fix the first error in the log.
- After any preamble fix, rebuild **twice** before judging: the first pass after a fix may still read stale `.aux`.
- If the same error count does not decrease after two fix attempts with the same strategy, stop and re-read the log from the top — the assumed root cause is wrong.
