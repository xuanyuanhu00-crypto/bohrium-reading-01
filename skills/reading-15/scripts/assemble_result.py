"""Reverify the current graph, replay queries, and assemble the case result."""

import argparse
import json
from pathlib import Path

from case_contract import complete, load
from kgutil import dump_json, file_digest
from query_graph import QUERY_KINDS, query_graph
from verify_graph import verify_graph


def canonical_payload(payload):
    """Canonical JSON used to compare every field, not selected metadata."""
    return json.dumps(payload, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)


def assemble(case, output_dir, extra, corpus_path, alignment_path=None):
    """Assemble a result after fresh verification and full query replay.

    Saved verification and query files are claims to be checked, never the
    source of truth. Any disagreement with freshly computed payloads makes the
    result incomplete even when status and graph_sha256 look valid.
    """
    output_dir = Path(output_dir)
    graph_path = output_dir / "graph.json"
    graph = load(graph_path)
    digest = file_digest(graph_path)
    corpus = load(corpus_path)
    alignment_data = load(alignment_path) if alignment_path else None
    verification = verify_graph(graph, corpus, alignment_data, digest)

    notes = []
    verification_path = output_dir / "verification.json"
    try:
        saved_verification = load(verification_path)
    except (OSError, ValueError, TypeError) as error:
        notes.append(f"已保存核验报告不可读取，已执行现场核验：{error}")
    else:
        if canonical_payload(saved_verification) != canonical_payload(verification):
            notes.append("已保存核验报告与当前图谱/语料/对齐的现场核验结果不一致")
    if verification.get("status") != "pass":
        notes.append("当前图谱现场核验未通过")
    if graph.get("case_id") not in (None, case["case_id"]):
        notes.append("图谱 case_id 与输入不符")

    queries, seen = [], set()
    for path in sorted((output_dir / "queries").glob("*.json")):
        try:
            record = load(path)
            if not isinstance(record, dict) or not isinstance(record.get("query"), dict):
                raise ValueError("query selector must be an object")
            selector = record["query"]
            if selector.get("kind") not in QUERY_KINDS:
                raise ValueError("unsupported query kind")
            expected = query_graph(graph, selector, digest)
            if canonical_payload(record) != canonical_payload(expected):
                notes.append(f"查询 {path.name} 与当前图谱重新执行的完整规范化结果不一致")
                continue
        except (OSError, ValueError, KeyError, TypeError) as error:
            notes.append(f"查询 {path.name} 无法对当前图谱重新执行：{error}")
            continue
        key = canonical_payload(expected["query"])
        if key not in seen:
            queries.append({"query": expected["query"], "status": expected["status"],
                            "result_path": path.relative_to(output_dir).as_posix()})
            seen.add(key)
    if len(queries) < 3:
        notes.append(f"当前图谱只有 {len(queries)} 个不同的有效查询")

    nodes, edges = graph.get("nodes", []), graph.get("edges", [])
    if len({item["source_id"] for item in graph.get("sources", [])}) < 2:
        notes.append("图谱来源未覆盖两篇材料")
    if not edges:
        notes.append("当前图谱没有可交付的关系边")
    warnings = verification.get("warnings", [])
    if any(str(warning).startswith("W4") for warning in warnings):
        notes.append("存在方向未能从原文确认的关系边")

    # W1 remains an adjudication gate: only a non-empty reviewer rationale for
    # the exact edge can close that warning. Recomputing verification must not
    # bypass this human decision.
    adjudicated = {(item.get("code"), item.get("edge_id"))
                   for item in graph.get("warning_adjudications", [])
                   if str(item.get("rationale", "")).strip()}
    open_w1 = []
    for warning in warnings:
        parts = str(warning).split()
        edge_id = parts[2].rstrip(":") if len(parts) > 2 else ""
        if str(warning).startswith("W1") and ("W1", edge_id) not in adjudicated:
            open_w1.append(warning)
    if open_w1:
        notes.append("存在尚未记录人工处置理由的跨篇证据警告")

    source_keys = dict.fromkeys((item["source_id"], item["paragraph_id"], item["quote"])
                               for element in nodes + edges for item in element.get("evidence", []))
    decisions = graph.get("merge_log", [])
    result = {
        "case_id": case["case_id"],
        "status": "cannot_judge" if not nodes else ("partial" if notes else "success"),
        "status_reason": "。".join(notes),
        "graph": {"path": "graph.json", "stats": graph.get("stats", {})},
        "queries": queries,
        "alignment": {
            "n_auto_merged": sum(row.get("auto") and row.get("decision") == "merged" for row in decisions),
            "n_kept_separate": sum(row.get("decision") == "kept_separate" for row in decisions),
            "notable_decisions": [row["rationale"] for row in decisions if row.get("rationale")],
        },
        "conflicts": graph.get("conflicts", []),
        "verification": verification,
        "sources": [{"source_id": sid, "paragraph_id": pid, "quote": quote} for sid, pid, quote in source_keys],
        "uncertainty": [*notes, *verification.get("errors", []), *warnings, *extra.get("uncertainty", [])],
        "not_reported": extra.get("not_reported", []),
        "change_records": [graph.get("change_log", {}), *extra.get("change_records", [])],
    }
    protected = {"graph", "queries", "alignment", "conflicts", "verification", "sources"}
    overridden = protected & extra.keys()
    if overridden:
        raise ValueError("supplied fields cannot override verified graph content: " +
                         ", ".join(sorted(overridden)))
    supplied = {name: value for name, value in extra.items()
                if name not in {"uncertainty", "not_reported", "change_records"}}
    return complete(case, result, supplied)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--alignment", type=Path)
    parser.add_argument("--fields", type=Path)
    args = parser.parse_args()
    try:
        result_path = args.output_dir / "result.json"
        if str(result_path.resolve()).casefold() == str(args.case.resolve()).casefold():
            raise ValueError("result.json must differ from the case input")
        result = assemble(load(args.case), args.output_dir, load(args.fields) if args.fields else {},
                          args.corpus, args.alignment)
        dump_json(result, result_path)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(2, f"Could not assemble graph result: {error}\n")
    print(f"status={result['status']} | queries={len(result['queries'])} | sources={len(result['sources'])}")


if __name__ == "__main__":
    main()
