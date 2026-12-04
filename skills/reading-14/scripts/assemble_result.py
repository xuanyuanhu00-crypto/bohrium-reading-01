# -*- coding: utf-8 -*-
"""assemble_result.py - Assemble result.json from case.json + nanopubs + report.

The supplied report is audit evidence only.  When --pages is given, the
validator core is rerun against the current nanopubs/pages bytes and that new
report alone determines validation success.  The supplied report must match
the rerun before the result can be successful.

Guarantees: every field named by case.json's output_contract appears in the
final result.json (value filled from the mapping below when possible, else
null and listed under `not_reported`); case_id is always echoed.

Usage:
  python assemble_result.py <case.json> <nanopubs.json> <report.json> <result.json> --pages <pages.json>
Exit 0 ok; 2 usage/io. Stdlib only.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path

from case_contract import complete, fields, load, matches
from validate_nanopubs import validate as validate_current

# field-name (lowercased, substring) -> path into our working data
FIELD_MAP = [
    ("assertion",      lambda n, r: n.get("assertions")),
    ("nanopub",        lambda n, r: n.get("assertions")),
    ("claim",          lambda n, r: n.get("assertions")),
    ("evidence",       lambda n, r: [e for a in n.get("assertions", [])
                                     for e in a.get("evidence", [])]),
    ("source",         lambda n, r: [a.get("provenance")
                                     for a in n.get("assertions", [])]),
    ("provenance",     lambda n, r: [a.get("provenance")
                                     for a in n.get("assertions", [])]),
    ("verification",   lambda n, r: r),
    ("uncertaint",     lambda n, r: n.get("uncertainty", [])),
    ("status",         lambda n, r: n.get("run_status")),
    ("answer",         lambda n, r: n.get("answers")),
    ("result",         lambda n, r: n.get("assertions")),
]

REPORT_FIELDS = (
    "assertions_sha256", "pages_sha256", "n_assertions", "n_errors",
    "n_warnings", "errors", "warnings", "passed",
)
RUN_STATUSES = {"in_progress", "success", "partial", "cannot_judge", "refused"}


def fill(contract, nanopubs, report):
    """Return (filled_dict, missing_list)."""
    if isinstance(contract, dict):
        properties = contract.get("properties")
        keys = list(properties if isinstance(properties, dict) else contract)
    elif isinstance(contract, list):
        keys = [k if isinstance(k, str) else k.get("name", str(k))
                for k in contract]
    else:
        return {}, []
    out, missing = {}, []
    for key in keys:
        lk = str(key).lower()
        val = None
        for pat, fn in FIELD_MAP:
            if pat in lk:
                try:
                    val = fn(nanopubs, report)
                except Exception:
                    val = None
                break
        if isinstance(contract, dict) and not matches(val, contract.get(key)):
            val = None
        if val is None:
            missing.append(key)
        out[key] = val
    return out, missing


def audit_report(supplied, current, validation_ran):
    """Compare every validator-owned field; ignore only foreign metadata."""
    if not validation_ran or not isinstance(supplied, dict):
        return False, list(REPORT_FIELDS)

    def canonical(value):
        # JSON serialization keeps booleans distinct from integers (unlike ==).
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))

    mismatched = [name for name in REPORT_FIELDS
                  if canonical(supplied.get(name)) != canonical(current.get(name))]
    return not mismatched, mismatched


def unavailable_report(nanopubs, assertions_digest):
    """Explicitly represent that no current validation could be performed."""
    assertions = nanopubs.get("assertions", [])
    return {
        "assertions_sha256": assertions_digest,
        "pages_sha256": None,
        "n_assertions": len(assertions) if isinstance(assertions, list) else None,
        "n_errors": None,
        "n_warnings": None,
        "errors": [],
        "warnings": [],
        "passed": False,
        "note": "pages.json not supplied; current validation was not run",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("case", "nanopubs", "report", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--fields", type=Path)
    parser.add_argument("--pages", type=Path,
                        help="current pages.json; required to rerun validation and permit success")
    args = parser.parse_args()
    inputs = [path for path in (args.case, args.nanopubs, args.report, args.fields, args.pages) if path]
    if str(args.output.resolve()).casefold() in {str(path.resolve()).casefold() for path in inputs}:
        parser.error("output must differ from every input file")
    case = load(args.case)
    nanopubs = load(args.nanopubs)
    try:
        supplied_report = load(args.report)
    except OSError:
        supplied_report = {"passed": None, "note": "validator report not supplied"}

    assertions_digest = sha256(args.nanopubs.read_bytes()).hexdigest()
    pages_digest = sha256(args.pages.read_bytes()).hexdigest() if args.pages else None
    current_report = (validate_current(args.nanopubs, args.pages) if args.pages
                      else unavailable_report(nanopubs, assertions_digest))
    report_consistent, mismatched_fields = audit_report(
        supplied_report, current_report, bool(args.pages))
    supplied_hashes = (supplied_report.get("assertions_sha256"),
                       supplied_report.get("pages_sha256")) if isinstance(supplied_report, dict) else (None, None)
    stale = supplied_hashes != (assertions_digest, pages_digest)
    unbound = not all(isinstance(value, str) and len(value) == 64
                      for value in (*supplied_hashes, pages_digest))

    supplied = load(args.fields) if args.fields else {}
    protected = {"assertions", "nanopublications", "claims", "evidence", "sources", "verification"}
    overridden = protected & supplied.keys()
    if overridden:
        raise ValueError("--fields cannot override validated evidence fields: " +
                         ", ".join(sorted(overridden)))
    filled, _ = fill(fields(case), nanopubs, current_report)
    errors = current_report.get("n_errors") if type(current_report.get("n_errors")) is int else -1
    assertions = nanopubs.get("assertions", [])
    current_passed = bool(args.pages) and current_report.get("passed") is True and errors == 0
    success_eligible = current_passed and report_consistent and bool(assertions)
    result = {
        **filled,
        "case_id": case.get("case_id") or case.get("id"),
        "nanopublications": assertions,
        "sources": [
            {**evidence, "assertion_id": assertion["id"],
             "source_file": assertion.get("provenance", {}).get("source_file")}
            for assertion in assertions
            for evidence in assertion.get("evidence", [])
        ],
        "verification": {
            "passed": current_report.get("passed"),
            "n_errors": current_report.get("n_errors"),
            "n_warnings": current_report.get("n_warnings"),
            "details": current_report,
            "supplied_report": supplied_report,
            "report_matches_current": report_consistent,
            "report_mismatched_fields": mismatched_fields,
            "validation_rerun": bool(args.pages),
        },
        "uncertainty": [*nanopubs.get("uncertainty", []), *supplied.get("uncertainty", [])],
        "change_records": nanopubs.get("change_records", nanopubs.get("change_log", [])),
        "change_log": nanopubs.get("change_log", []),
    }

    issues = []
    requested_status = nanopubs.get("run_status")
    if requested_status is None:
        status = "success"
    elif requested_status == "in_progress":
        status = "partial"
        issues.append("run_status=in_progress，不能作为完成状态")
    elif isinstance(requested_status, str) and requested_status in RUN_STATUSES:
        status = requested_status
    else:
        status = "partial"
        issues.append("run_status 非法，已降为 partial：%r" % (requested_status,))

    if not args.pages:
        issues.append("未提供 pages.json，未对当前输入现场重跑校验")
    elif not current_passed:
        issues.append(f"当前现场验证未通过（{errors} 项错误）")
    if args.pages and not report_consistent:
        issues.append("外部校验报告与当前现场重跑结果不一致（字段：%s）" %
                      ", ".join(mismatched_fields))
    if stale:
        issues.append("外部校验报告的输入哈希与当前文件不一致")
    if unbound:
        issues.append("外部校验报告未完整绑定断言和页面文本")
    if status == "success" and not success_eligible:
        status = "partial"
        if requested_status == "success":
            issues.append("run_status=success 不能提升现场验证或报告审计结果")
    if status in {"success", "partial"} and not assertions:
        status = "cannot_judge"
        issues.append("当前断言为空，不能标记 success")

    raw_reason = nanopubs.get("status_reason", "")
    reason = raw_reason if isinstance(raw_reason, str) else json.dumps(raw_reason, ensure_ascii=False)
    result["status"] = status
    result["status_reason"] = "。".join(part for part in [reason, *issues] if part)
    result["not_reported"] = [*nanopubs.get("not_reported", []), *supplied.get("not_reported", [])]
    remaining = {name: value for name, value in supplied.items()
                 if name not in {"uncertainty", "not_reported"}}
    result = complete(case, result, remaining)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=1)
    print("OK status=%s contract_fields=%d errors=%d -> %s"
          % (result["status"], len(filled), errors, args.output))


if __name__ == "__main__":
    main()
