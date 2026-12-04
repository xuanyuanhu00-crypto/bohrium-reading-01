# result.json contract

`/app/output/result.json` is the machine-readable summary of the case run. It must contain the case's `case_id` and **every field listed in the case's `output_contract`** (read it from `/input/case.json` — the contract wins over this document where they differ). The fields below are the stable core the grader expects; map them onto the case's own field names when the contract specifies them.

## Core fields

```json
{
  "case_id": "<copy from case.json>",
  "status": "success | partial | failed",
  "summary": "one paragraph: what was delivered and its verified state",
  "artifacts": [
    {"path": "main.tex", "role": "main-source"},
    {"path": "main.pdf", "role": "compiled-preview"},
    {"path": "build-report.json", "role": "build-report"}
  ],
  "build": {
    "main_file": "main.tex",
    "engine": "xelatex",
    "engine_version": "XeTeX 3.141592653-2.6-0.999996 (TeX Live 2024)",
    "bib_tool": "biber",
    "commands": [["xelatex", "-interaction=nonstopmode", "main.tex"], ["biber", "main"], ["xelatex", "..."], ["xelatex", "..."]],
    "passes": 4,
    "clean_build_verified": true,
    "reproduce": "latexmk -xelatex main.tex"
  },
  "fixes": [
    {"id": 1, "file": "main.tex", "line": 42,
     "before": "\\includegraphics{Fig1.pdf}",
     "after": "\\includegraphics{fig1.pdf}",
     "reason": "Linux case-sensitive FS; resolves file-not-found error #1 in build pass 1",
     "verified_by": "build pass 2 exit 0"}
  ],
  "sources": [
    {"fact": "journal requires anonymous review option", "location": "task.md, section 格式约束"},
    {"fact": "template class file version", "location": "journal.cls line 3"}
  ],
  "uncertainties": [
    {"kind": "missing-bib-entry", "detail": "\\cite{zhang2023} has no entry in refs.bib and the case material does not supply the reference; left as-is pending human confirmation"},
    {"kind": "needs-human-check", "detail": "author affiliation order differs between draft and task description"}
  ],
  "blockers": []
}
```

## Status rules

- `success`: clean build from scratch (no errors, no undefined refs/citations), every task requirement ticked or consciously flagged.
- `partial`: a compilable deliverable exists but some requirements are unmet; `blockers` names each unmet item and whether it is *material missing*, *judgment impossible*, or *execution failure*.
- `failed`: no compilable deliverable; `blockers` explains why and what is missing (e.g. "no TeX distribution in the runtime").

## Honesty rules

- Never claim `clean_build_verified: true` without having actually deleted aux files and rebuilt successfully.
- Every `fixes` entry must correspond to a real edit with a real before/after; the count must match the diff.
- `uncertainties` is not a defect — unflagged uncertainty is. List: missing source material, conflicts between sources, anything a human must confirm.
- `sources` must point to file+line/section in the supplied case material, so each fact can be traced back. Facts not in the material must not appear in the deliverable.
- Do not record benchmark scores or model metadata; the platform records those.
