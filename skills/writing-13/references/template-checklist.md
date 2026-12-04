# Template adaptation checklist

Use when the task migrates an existing draft into a journal / conference / thesis template, or must satisfy a stated template's constraints. Verify each item and tick it off in the change record; unverifiable items go to `result.json.uncertainties`.

## 1. Read the template before touching the draft

- Open the `.cls`/`.sty` and the template's own example `.tex` / README. They define the contract: required commands, allowed options, forbidden packages.
- Extract the **required metadata fields**: e.g. `\title`, `\author`/`\affiliation`, `\abstract`, `\keywords`, `\thanks`, `\corref`, ORCID, `\received`/`\accepted` dates, funding, `\graphicspath`.
- Note the **class options** the venue requires (review vs final, anonymous, two-column, line numbers) and set exactly those in `\documentclass[...]`.

## 2. Package discipline

- Keep the class's own package loads; do not reload them (option clash).
- Do not load packages the class forbids (common: `geometry`, `titlesec`, `caption`, `fullpage`, font packages under publisher classes). Use the class's interface instead.
- Loading order rules that prevent the classic "add one package, break another":
  1. `amsmath`/`amsthm` before anything defining theorems;
  2. `hyperref` after almost everything;
  3. `cleveref` strictly last;
  4. class-provided bibliographic packages before `\bibliographystyle`/`style=`.
- Every package added during repair must be justified by a diagnosed error and recorded in `changes`.

## 3. Content migration mapping

- Map sectioning: draft `\section*` vs template's numbered scheme; preserve the draft's hierarchy and numbering intent.
- Abstract/keywords: move into the template's environment (`\begin{abstract}...\end{abstract}`), not plain text.
- Author block: split names/affiliations/e-mails into the template's command structure; never flatten into one line if the class has per-author commands.
- Acknowledgments/funding: use the class's environment (`\begin{acknowledgments}`, `\funding`, ...).
- Theorems: if the class pre-defines `theorem`/`lemma`/`proof`, delete the draft's own `\newtheorem` block and reuse the class's environments — keep labels unchanged.
- Appendix: use `\appendix` or the class's appendix environment.

## 4. Figures, tables, floats

- Copy every referenced figure file into the output tree; keep relative paths; check case sensitivity.
- Respect the class's figure/table width conventions (`\columnwidth` vs `\textwidth` in two-column layouts; `figure*`/`table*` for spanning floats).
- Captions: template may require caption-above for tables and caption-below for figures — match it.
- Preserve `\label` names so no cross-reference breaks.

## 5. Bibliography

- Use the template's shipped `.bst` / biblatex `style=` and its citation command set (`\citep`/`\citet` for natbib classes, `\parencite` for biblatex classes). Convert `\cite` variants accordingly, one-for-one, and record the mapping.
- Do not edit `.bib` entry content; add entries only from supplied material.

## 6. Final compliance pass

- Compile with the **exact engine** the template documents (publisher templates often assume pdflatex; ctex templates assume xelatex).
- Zero errors; zero undefined refs/citations; check the PDF page count and that the title page shows every required field filled — empty required fields are a defect, fill them from the draft or flag them.
- Verify no leftover `\todo`, `???`, `[?]` markers in the PDF text.
- Record any template requirement you could not satisfy, with the reason, in `uncertainties`.
