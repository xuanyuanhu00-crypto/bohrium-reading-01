"""map_result.py — v0.1.1 paper.json(bundle) -> 竞赛 result.json（接口草案 v0.2）。

薄映射，确定性，无模型调用。用法：
    python map_result.py --bundle paper.json --case /input/case.json --output result.json

映射规则（每步记入 change_records）：
  run.status:  succeeded->success, partial->partial, failed->failed
  动态字段:    document / sections / tables / blocks / evidence 透传（字段名待真实
               output_contract 确认后对齐，见 接口草案-文献文档解析.md §3）
  sources:     元数据字段与标题/图注/表注的证据（page+bbox+quote）
  uncertainty: severity in {warning, info} 的 issues
  not_reported: OCR_REQUIRED / NO_TEXT / PAGE_READ_FAILED / METADATA_MISSING
"""

from __future__ import annotations

import argparse
import datetime
import json
from pathlib import Path

from case_contract import complete, load
from validate_paper import validate_bundle
from validate_paper import validate_bundle

WARNING_UNCERTAIN = {
    "FORMULA_REVIEW_REQUIRED", "NUMERIC_GLYPH_REVIEW_REQUIRED",
    "TABLE_STRUCTURE_UNCERTAIN", "TABLE_CONTINUATION_UNRESOLVED",
    "OCR_REGION_REVIEW_REQUIRED", "GLYPH_UNRESOLVED", "DOI_CONFLICT",
}
NOT_REPORTED_CODES = {"OCR_REQUIRED", "NO_TEXT", "PAGE_READ_FAILED", "METADATA_MISSING"}
STATUS_MAP = {"succeeded": "success", "partial": "partial", "failed": "failed"}


def loc(issue_or_ev):
    l = issue_or_ev.get("locator") or {}
    return l.get("page_index"), l.get("bbox")


def build_sections(blocks):
    """v0.1.1 blocks(array 顺序即阅读顺序) -> 章节树（浅层，按 heading_level）。"""
    sections, stack = [], []
    for i, blk in enumerate(blocks):
        role = blk.get("role")
        if role == "heading":
            level = blk.get("heading_level", 1)
            while stack and stack[-1][0] >= level:
                stack.pop()
            sec = {
                "id": f"sec-{len(sections) + 1}", "level": level,
                "parent": stack[-1][1]["id"] if stack else None,
                "children": [], "block_indices": [], "evidence_ids": blk.get("evidence_ids", []),
            }
            if sec["parent"]:
                next(s for s in sections if s["id"] == sec["parent"])["children"].append(sec["id"])
            sections.append(sec)
            stack.append((level, sec))
        elif stack and role != "other":
            stack[-1][1]["block_indices"].append(i)
    return sections


def map_bundle(bundle: dict, case_id: str) -> dict:
    validate_bundle(bundle)
    changes = []

    def record(field, old, new, reason):
        changes.append({"at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
                        "field": field, "from": old, "to": new, "reason": reason})

    run = bundle.get("run", {})
    old_status = run.get("status", "failed")
    status = STATUS_MAP.get(old_status, "failed")
    record("status", old_status, status, "v0.1.1 run.status → contract status 枚举映射")

    doc = (bundle.get("documents") or [{}])[0]
    issues = bundle.get("issues", [])
    errors = [i for i in issues if i.get("severity") == "error"]
    warnings_ = [i for i in issues if i.get("severity") in {"warning", "info"}]

    status_reason = {
        "success": "解析完成，无 error/warning 诊断。",
        "partial": f"{len(errors)} 个 error、{len(warnings_)} 个 warning/info 诊断，详见 uncertainty/not_reported。",
        "failed": (errors[0]["message"] if errors else "解析失败，无正文产出。"),
    }[status]

    # 证据索引
    evidence = bundle.get("evidence", [])
    ev_by_id = {e["evidence_id"]: e for e in evidence}

    # Sources point to existing evidence excerpts or explicit metadata observations.
    sources = []
    md = doc.get("metadata", {})
    for fname, finfo in (md.get("field_sources") or {}).items():
        l = finfo.get("locator") or {}
        if l.get("page_index"):
            source = next((e for e in evidence if e.get("locator", {}).get("page_index") == l["page_index"]
                           and e["locator"].get("bbox") == l.get("bbox")
                           and (e.get("excerpt") or {}).get("text")), None)
            sources.append({"page": l["page_index"], "bbox": l.get("bbox"),
                            "quote": source["excerpt"]["text"][:200] if source else "",
                            "block_id": source["evidence_id"] if source else None,
                            "note": f"metadata.{fname}: {finfo.get('source', '')}"})
    doi = md.get("doi") or {}
    for obs in doi.get("observations", []) or []:
        l = obs.get("locator") or {}
        if l.get("page_index"):
            sources.append({"page": l["page_index"], "bbox": l.get("bbox"),
                            "quote": obs.get("raw_value", "")[:200], "block_id": None,
                            "note": f"metadata.doi: {obs.get('source', '')} ({doi.get('status')})"})
    for blk in doc.get("blocks", []):
        if blk.get("role") in {"heading", "title", "paragraph", "figure_caption", "table_caption", "table"}:
            for eid in blk.get("evidence_ids", []):
                e = ev_by_id.get(eid)
                if not e:
                    continue
                l = e.get("locator") or {}
                sources.append({"page": l.get("page_index"), "bbox": l.get("bbox"),
                                "quote": (e.get("excerpt") or {}).get("text", "")[:200],
                                "block_id": eid, "note": blk["role"]})

    uncertainty, not_reported = [], []
    for issue in issues:
        page, bbox = loc(issue)
        entry = {"page": page, "bbox": bbox, "quote": "", "block_id": None,
                 "note": f"{issue.get('code')}: {issue.get('message', '')}"}
        if issue.get("code") in NOT_REPORTED_CODES:
            not_reported.append(entry)
        elif issue.get("code") in WARNING_UNCERTAIN or issue.get("severity") == "warning":
            uncertainty.append(entry)

    blocks = doc.get("blocks", [])
    sections = build_sections(blocks)
    tables = [b["table"] | {"evidence_ids": b.get("evidence_ids", [])}
              for b in blocks if b.get("role") == "table" and "table" in b]
    record("sections", None, f"{len(sections)} sections",
           "由 blocks 中 heading/heading_level 派生章节树（浅层）")

    return {
        "case_id": case_id,
        # Default business fields; project onto the actual contract when supplied.
        "document": {"metadata": md, "file": doc.get("file", {})},
        "sections": sections,
        "tables": tables,
        "blocks": blocks,
        "evidence": evidence,
        # ---- 契约固定字段 ----
        "status": status,
        "status_reason": status_reason,
        "sources": sources,
        "uncertainty": uncertainty,
        "not_reported": not_reported,
        "change_records": changes,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--bundle", required=True, type=Path)
    case_args = ap.add_mutually_exclusive_group(required=True)
    case_args.add_argument("--case-id")
    case_args.add_argument("--case", type=Path)
    ap.add_argument("--fields", type=Path, help="JSON object with evidence-backed case values")
    ap.add_argument("--output", required=True, type=Path)
    args = ap.parse_args(argv)

    if args.fields and not args.case:
        ap.error("--fields requires --case")
    inputs = [path for path in (args.bundle, args.case, args.fields) if path is not None]
    output_key = str(args.output.resolve()).casefold()
    if any(str(path.resolve()).casefold() == output_key for path in inputs):
        ap.error("--output must differ from every input file")
    try:
        bundle = load(args.bundle)
        validate_bundle(bundle)
        case = load(args.case) if args.case else None
        result = map_bundle(bundle, case["case_id"] if case is not None else args.case_id)
        if case is not None:
            result = complete(case, result, load(args.fields) if args.fields else None)
    except (OSError, ValueError, TypeError, KeyError) as error:
        ap.exit(1, f"Could not map paper bundle: {error}\n")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    r = result
    print(f"status={r['status']} | sources={len(r['sources'])} uncertainty={len(r['uncertainty'])} "
          f"not_reported={len(r['not_reported'])} sections={len(r['sections'])} tables={len(r['tables'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
