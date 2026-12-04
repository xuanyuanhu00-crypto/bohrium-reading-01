---
name: latex-compile-rescue
description: Compile, diagnose, repair, and deliver LaTeX manuscript projects (journal/conference template adaptation, theses, drafts with formulas, tables, cross-references and .bib bibliographies). Use when the task supplies a .tex project or manuscript plus a template and asks to make it compile under a stated TeX distribution, fix compile errors/warnings, migrate a draft into a template, converge citations/references, or produce an auditable, reproducible build record. Do not use for pure prose drafting, Markdown/Office documents with no TeX source, or tasks whose deliverable is not an editable LaTeX artifact.
---

# LaTeX Compile–Fix–Deliver Loop

Produce an **editable .tex deliverable that compiles under the specified template and TeX distribution**, with every change traceable and the build reproducible by a third party. A PDF or screenshot alone is never the deliverable.

## Runtime contract (Harbor harness)

1. Read `/input/case.json` and `task.md` first. They define the materials, the target template/distribution, and the `output_contract` fields. The case files are the factual basis; never invent content that is not in them.
2. Work under `/app/work`. Copy the input project there before editing; keep the originals under `/input` untouched.
3. Deliver under `/app/output`: the full editable source tree (`.tex`, `.bib`, class/style files, figures), the compiled PDF as an inspection preview, `build-report.json`, and `result.json` containing `case_id` and **all fields required by the case's `output_contract`** (see `references/result-contract.md`).
4. Save an honest partial result early (status `partial`, with blockers listed) as soon as anything compiles, then improve incrementally within budget.

## Workflow

### 1. Inventory (before any edit)

- Locate the project root and every `.tex`, `.bib`, `.bst`, `.cls`, `.sty`, and figure file.
- Identify the main file: the one containing `\documentclass`. If several do, prefer the root-level file named `main|paper|manuscript|thesis.tex`, or the one `task.md` names. Record the choice in `result.json`.
- Run `python scripts/texbuild.py --list` in the project directory to get this inventory mechanically.
- Extract requirements from `task.md`: target template, required metadata fields, formatting constraints, deadline items. List them as a checklist you will verify one by one.

### 2. Environment record (for reproducibility)

Record: TeX distribution and version (`pdflatex --version` / `xelatex --version` first lines), engine choice, and the exact commands you will run. `texbuild.py --report` captures engine versions automatically. If the template ships its own build instructions (README, Makefile, latexmkrc), those instructions override defaults — record the deviation.

### 3. Baseline build

From the project root:

```
python scripts/texbuild.py --project . --report build-report.json
```

The script detects the main file and engine (xelatex for `fontspec`/`xeCJK`/`ctex`, lualatex for `luatex` packages, else pdflatex), prefers `latexmk` when installed, otherwise runs the correct multi-pass sequence including `biber`/`bibtex` when the preamble uses `biblatex` or `\bibliography`. If the detected engine binary is missing but `tectonic` is on PATH, the script falls back to a single tectonic invocation (internal multi-pass and bibtex; biber is not supported by tectonic, so biblatex/biber projects still need a full distribution) and records `engine_fallback: "tectonic"` in the report. Exit code 0 = clean build, 2 = LaTeX errors found, 1 = toolchain/infrastructure failure. The JSON report lists every error with file, line, message, and a category.

If the toolchain is missing (exit 1), stop dependent steps, state what is missing in `result.json`, and deliver the best static analysis possible — do not fabricate a build.

### 4. Diagnose with the log, not the first message

Read errors **from the parsed report and the `.log` file**, not only from the first console line. One root cause (missing brace, missing `$`, bad preamble line) routinely cascades into dozens of downstream errors. Use `references/error-catalog.md` to map each error category to its root cause and fix pattern. Fix order:

1. Preamble/package errors and missing files (they poison everything after).
2. First structural error in the body (unbalanced braces/environment, math-mode errors).
3. Remaining body errors, top to bottom.
4. Only after errors are zero: undefined references/citations and template-compliance warnings.

After each fix, rebuild. Never batch unrelated fixes without an intermediate build — you lose the causal link needed for the change record.

### 5. Repair policy (改得对)

- **Minimal edits.** Fix the construct, not the content. Never alter numbers, symbols, terminology, or claims in the manuscript; formula semantics must match the source. If the source formula itself looks wrong, fix the LaTeX so it renders as written and flag the scientific question in `uncertainties`.
- **Change records.** For every edit append to `changes`: file, line, before → after snippet, reason, and the error id from the build report it resolves.
- **Cross-references and citations.** Undefined `\ref`/`\cite` are usually fixed by completing the multi-pass sequence, not by editing text. Never invent a `.bib` entry: if a citation key has no entry in the supplied material, mark it `missing-bib-entry` in `uncertainties` and leave the key intact.
- **Tables and floats.** Repair overflow by fixing column specification/width (`tabularx`, `p{}` columns, `\small` only if the template allows); do not hide overflow with `\resizebox` on text. Keep three-line-table style (`booktabs`) if the template requires it.
- **Template compliance.** When migrating a draft into a journal/conference/thesis template, follow `references/template-checklist.md`: fill every required metadata field, keep the class's mandated package set and loading order, and remove packages the class forbids or already loads.

### 6. Convergence and verification (复现得了)

- Build until the log shows **no errors, no undefined references/citations, and stable pass count** (aux files unchanged between two runs). `texbuild.py` reruns until stable or 4 passes and reports the pass count.
- Then **clean-build verification**: delete all auxiliary files (or use `texbuild.py --clean`) and rebuild from scratch with the recorded commands. The deliverable is verified only if the clean build succeeds and produces the same PDF page count.
- For a nested entry point, the script builds from the directory containing the main source. Inspect the reported working directory, engine exit code, and current build log when checking the PDF.
- Record in `result.json.build`: engine + version, exact command sequence, pass count, and the one command a reviewer needs to reproduce (`latexmk -xelatex main.tex` or the explicit pass list).

### 7. Delivery (交得可用)

Copy to `/app/output`:

- the complete editable source tree that compiles (not fragments),
- the compiled PDF (inspection preview; for Office/diagram side-artifacts also render PNG previews),
- `build-report.json` (from `texbuild.py --report`),
- `changes.md` or the `changes` array in `result.json`,
- `result.json` with `case_id`, honest `status` (`success` / `partial` / `failed`), `sources` (file+line locations of facts you relied on), `uncertainties` (human-confirmation items, material gaps, unverifiable claims), and `changes`.

Distinguish clearly in `result.json`: material missing, judgment impossible, and execution failure are three different `status`/`blocker` reasons — do not merge them.

## What not to do

- Do not submit a PDF, screenshot, or uncompilable fragment as the main result.
- Do not stop at the first error message; always parse the full log.
- Do not add packages speculatively — each new package must resolve a diagnosed error and not conflict with the class (check the class's own loads first).
- Do not silence warnings by disabling them (`\hbadness`, draft mode) instead of fixing the cause.
- Do not fabricate package versions, benchmark scores, or a successful build state.
