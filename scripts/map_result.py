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
from contextlib import nullcontext
import datetime
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
import math
from pathlib import Path
import re

from case_contract import CORE, PARSED_FIELDS, complete, fields, load, matches
from query_table import audit_sources, lookup
from validate_paper import validate_bundle

WARNING_UNCERTAIN = {
    "FORMULA_REVIEW_REQUIRED", "NUMERIC_GLYPH_REVIEW_REQUIRED",
    "TABLE_STRUCTURE_UNCERTAIN", "TABLE_CONTINUATION_UNRESOLVED",
    "OCR_REGION_REVIEW_REQUIRED", "GLYPH_UNRESOLVED", "DOI_CONFLICT",
}
NOT_REPORTED_CODES = {"OCR_REQUIRED", "NO_TEXT", "PAGE_READ_FAILED", "METADATA_MISSING"}
STATUS_MAP = {"succeeded": "success", "partial": "partial", "failed": "failed"}
NUMBER_TOKEN = re.compile(
    r"(?<![\w.])[+-]?(?:(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?|\.[0-9]+)"
    r"(?:[eE][+-]?[0-9]+)?(?![0-9]|\.[0-9])"
)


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


def add_selected_sources(result, evidence_ids):
    evidence = {entry["evidence_id"]: entry for entry in result["evidence"]}
    existing = {source["block_id"] for source in result["sources"]}
    for evidence_id in evidence_ids:
        entry = evidence.get(evidence_id)
        if entry is None:
            raise ValueError(f"Unknown requested evidence ID: {evidence_id}")
        locator = entry["locator"]
        excerpt = entry.get("excerpt", {}).get("text", "")
        if "bbox" not in locator or not excerpt.strip():
            raise ValueError(f"Requested evidence requires a bounding box and quote: {evidence_id}")
        if evidence_id not in existing:
            result["sources"].append({"page": locator["page_index"], "bbox": locator["bbox"],
                                      "quote": excerpt, "block_id": evidence_id, "note": "selected evidence"})
            existing.add(evidence_id)


def bind_manual_sources(result, supplied, bindings, declared):
    if not isinstance(supplied, dict) or not isinstance(bindings, dict):
        raise ValueError("Expected JSON objects for case values and field evidence")
    invalid = (supplied.keys() - declared.keys()) | (supplied.keys() & (CORE.keys() | PARSED_FIELDS))
    if invalid:
        raise ValueError("Manual values require declared case-specific fields: " + ", ".join(sorted(invalid)))
    if bindings.keys() - supplied.keys():
        raise ValueError("Field evidence must refer to supplied case values")
    evidence = {record["evidence_id"]: record for record in result["evidence"]}
    table_evidence = {eid for table in result["tables"] for entry in (table, *table["cells"])
                      for eid in entry.get("evidence_ids", [])}
    for field, identifiers in bindings.items():
        if not isinstance(identifiers, list) or not identifiers or any(not isinstance(eid, str) for eid in identifiers):
            raise ValueError(f"Expected a nonempty list of evidence IDs for {field}")
        sources = []
        for eid in dict.fromkeys(identifiers):
            record = evidence.get(eid, {})
            locator = record.get("locator", {})
            quote = record.get("excerpt", {}).get("text", "")
            if locator.get("bbox") and quote.strip():
                sources.append({"field": field, "page": locator["page_index"], "bbox": locator["bbox"],
                                "quote": quote, "block_id": eid, "note": "case field quote"})
        value = supplied[field]
        reason = None
        if len(sources) != len(set(identifiers)):
            reason = "字段引用缺少有效的原页坐标或引文"
        elif type(value) in (int, float):
            text_sources = [source for source in sources if source["block_id"] not in table_evidence]
            tokens = {Decimal(token.replace(",", "")) for source in text_sources
                      for token in NUMBER_TOKEN.findall(source["quote"].replace("−", "-"))}
            if Decimal(str(value)) not in tokens:
                reason = "正文引文未直接报告该数值；表格值须按行列核对"
        if reason:
            result["uncertainty"].append({"fields": [field], "reason": reason})
        else:
            result["sources"].extend(sources)


def table_selector(raw):
    if not isinstance(raw, dict) or set(raw) - {
        "row", "column", "table_number", "page", "header_row", "row_key_column", "parent_headers"
    }:
        raise ValueError("Expected a table selector with recognized keys")
    options = {**raw}
    for name in ("row", "column", "table_number"):
        if name in options or name in {"row", "column"}:
            if not isinstance(options.get(name), str) or not options[name].strip():
                raise ValueError(f"{name} must be a nonempty string")
    for name in ("page", "header_row", "row_key_column"):
        if name in options and (type(options[name]) is not int or options[name] < 1):
            raise ValueError(f"{name} must be a positive integer")
    levels = options.get("parent_headers", {})
    if not isinstance(levels, dict) or any(not re.fullmatch(r"[1-9][0-9]*", level)
                                          or int(level) >= options.get("header_row", 1)
                                          or not isinstance(text, str) or not text.strip()
                                          for level, text in levels.items()):
        raise ValueError("parent_headers must map rows above header_row to nonempty labels")
    options["parent_headers"] = {int(level): text for level, text in levels.items()}
    return options


def cell_value(text, spec):
    if matches(text, spec):
        return text
    cleaned = text.strip().replace("−", "-").rstrip("*†‡").rstrip()
    if re.fullmatch(r"[+-]?[0-9]+", cleaned):
        typed = int(cleaned)
    elif re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", cleaned):
        typed = float(cleaned)
        if not math.isfinite(typed):
            return None
    else:
        return None
    return typed if matches(typed, spec) else None


def apply_table_fields(bundle, case, result, supplied, selectors, pdf=None):
    if not isinstance(selectors, dict) or not isinstance(supplied, dict):
        raise ValueError("Expected JSON objects for case fields and table selectors")
    declared = fields(case)
    for field, raw in selectors.items():
        if field not in declared or field in CORE or field in result or field in supplied:
            raise ValueError(f"Table field must be a declared answer without a manual value: {field}")
        outcome = lookup(bundle, **table_selector(raw))
        status = outcome["status"]
        value = cell_value(outcome["value"], declared[field]) if status == "found" else None
        if value is None:
            if status == "found":
                status = "value_does_not_match_contract"
            result["uncertainty"].append({"fields": [field], "reason": f"表格查询 {status}"})
            continue
        if pdf is not None and (issue := audit_sources(pdf.pages, outcome["sources"])):
            result["uncertainty"].append({"fields": [field], "reason": issue})
            continue
        supplied[field] = value
        result["sources"].extend({**source, "field": field} for source in outcome["sources"])
        result["change_records"].append({"field": field, "from": None, "to": value,
                                         "reason": ("按表号、行名和列名取值，并回查原始 PDF"
                                                    if pdf is not None else "按当前解析包中的表号、行名和列名取值")})


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--bundle", required=True, type=Path)
    case_args = ap.add_mutually_exclusive_group(required=True)
    case_args.add_argument("--case-id")
    case_args.add_argument("--case", type=Path)
    ap.add_argument("--fields", type=Path, help="JSON object with case values")
    ap.add_argument("--field-evidence", type=Path, help="JSON object mapping each manual field to evidence IDs")
    ap.add_argument("--table-fields", type=Path, help="JSON object mapping case fields to table queries")
    ap.add_argument("--source-pdf", type=Path, help="re-read evidence boxes against the original PDF for table queries")
    ap.add_argument("--source-evidence", action="append", default=[], metavar="ID",
                    help="include an existing evidence quote and its PDF location; repeat for multiple IDs")
    ap.add_argument("--output", required=True, type=Path)
    args = ap.parse_args(argv)

    if (args.fields or args.table_fields) and not args.case:
        ap.error("--fields and --table-fields require --case")
    if args.field_evidence and not args.fields:
        ap.error("--field-evidence requires --fields")
    if args.source_pdf and not args.table_fields:
        ap.error("--source-pdf requires --table-fields")
    inputs = [path for path in (args.bundle, args.case, args.fields, args.field_evidence, args.table_fields, args.source_pdf)
              if path is not None]
    output_key = str(args.output.resolve()).casefold()
    if any(str(path.resolve()).casefold() == output_key for path in inputs):
        ap.error("--output must differ from every input file")
    try:
        bundle = load(args.bundle)
        case = load(args.case) if args.case else None
        result = map_bundle(bundle, case["case_id"] if case is not None else args.case_id)
        if args.source_evidence:
            add_selected_sources(result, args.source_evidence)
        if case is not None:
            supplied = load(args.fields) if args.fields else {}
            bindings = load(args.field_evidence) if args.field_evidence else {}
            bind_manual_sources(result, supplied, bindings, fields(case))
            if args.table_fields:
                opened = nullcontext()
                if args.source_pdf:
                    import pdfplumber

                    data = args.source_pdf.read_bytes()
                    if [document["file"]["sha256"] for document in bundle["documents"]] != [sha256(data).hexdigest()]:
                        raise ValueError("--source-pdf must match the single document in the parsed bundle")
                    opened = pdfplumber.open(BytesIO(data))
                with opened as pdf:
                    apply_table_fields(bundle, case, result, supplied, load(args.table_fields), pdf)
            result = complete(case, result, supplied)
    except (OSError, ValueError, TypeError, KeyError) as error:
        ap.exit(1, f"Could not map paper bundle: {error}\n")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    r = result
    print(f"status={r['status']} | sources={len(r['sources'])} uncertainty={len(r['uncertainty'])} "
          f"not_reported={len(r['not_reported'])} sections={len(r.get('sections') or [])} "
          f"tables={len(r.get('tables') or [])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
