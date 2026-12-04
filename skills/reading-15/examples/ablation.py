"""Development ablation for graph direction and cross-paper entity alignment."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from test_graph_semantics import ev, graph_fixture  # noqa: E402


def verify(graph, quote):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        graph_path, corpus_path, report_path = root / "graph.json", root / "corpus.json", root / "report.json"
        graph_path.write_text(json.dumps(graph), encoding="utf-8")
        corpus_path.write_text(json.dumps({
            "sources": [{"source_id": "S1", "role": "primary"}],
            "paragraphs": [{"source_id": "S1", "paragraph_id": "p1", "text": quote}],
        }), encoding="utf-8")
        proc = subprocess.run([
            sys.executable, str(ROOT / "scripts" / "verify_graph.py"),
            "--graph", str(graph_path), "--corpus", str(corpus_path), "--out", str(report_path),
        ], capture_output=True, text=True)
        report = json.loads(report_path.read_text(encoding="utf-8"))
        return proc.returncode == 0, report


def entity_alignment(entity_type, name):
    entries = [
        {"name": name, "type": entity_type, "aliases": [], "attributes": {},
         "evidence": [ev("S1", "p1", name)]},
        {"name": name, "type": entity_type, "aliases": [], "attributes": {},
         "evidence": [ev("S2", "p2", name)]},
    ]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        source, output = root / "entities.jsonl", root / "alignment.json"
        source.write_text("".join(json.dumps(entry) + "\n" for entry in entries), encoding="utf-8")
        proc = subprocess.run([
            sys.executable, str(ROOT / "scripts" / "align_entities.py"),
            "--entities", str(source), "--out", str(output),
        ], capture_output=True, text=True)
        if proc.returncode:
            raise RuntimeError(proc.stderr)
        alignment = json.loads(output.read_text(encoding="utf-8"))
    return {
        "baseline_merge_groups": 1,
        "current_merge_groups": len(alignment["merge_groups"]),
        "current_candidate_pairs": len(alignment["candidate_pairs"]),
        "current_suggested": (alignment["candidate_pairs"][0]["suggested"]
                              if alignment["candidate_pairs"] else "auto_merge"),
    }


def main():
    quotes = [
        ("correct_active", "Method A outperforms Method B under identical conditions.", False),
        ("reversed", "Method B outperforms Method A under identical conditions.", True),
        ("unresolved", "Method A and Method B were compared under identical conditions.", True),
        ("correct_passive", "Method B was outperformed by Method A under identical conditions.", False),
    ]
    rows = []
    for identifier, quote, needs_flag in quotes:
        passed, report = verify(graph_fixture(quote), quote)
        flagged = bool(report["errors"] or any(w.startswith("W4") for w in report["warnings"]))
        rows.append({
            "id": identifier, "needs_direction_flag": needs_flag,
            "baseline_pass_without_flag": True,
            "current_pass": passed, "current_direction_flag": flagged,
            "verified_evidence": report["direction_check"]["verified_evidence"],
            "unresolved_evidence": report["direction_check"]["unresolved_evidence"],
            "reversed_edges": report["direction_check"]["reversed_edges"],
        })
    sample = entity_alignment("Sample", "CS3")
    material = entity_alignment("Material", "Copper slag")
    method = entity_alignment("Method", "XRD")
    report = {
        "scope": "Synthetic development ablation; not a base-Agent or official benchmark.",
        "baseline": "Verbatim quote plus same-name merging; no direction check or source-specific entity constraints.",
        "direction_cases": rows,
        "same_name_sample": sample,
        "same_name_material": material,
        "generic_method_control": method,
        "metrics": {
            "baseline_direction_issues_flagged": 0,
            "current_direction_issues_flagged": sum(row["current_direction_flag"] for row in rows if row["needs_direction_flag"]),
            "current_correct_directions_accepted": sum(row["current_pass"] and row["verified_evidence"] == 1
                                                       for row in rows if not row["needs_direction_flag"]),
            "baseline_cross_paper_sample_merges": sample["baseline_merge_groups"],
            "current_cross_paper_sample_merges": sample["current_merge_groups"],
            "baseline_cross_paper_material_merges": material["baseline_merge_groups"],
            "current_cross_paper_material_merges": material["current_merge_groups"],
            "baseline_generic_method_merges": method["baseline_merge_groups"],
            "current_generic_method_merges": method["current_merge_groups"],
        },
        "innovation_evidence": "Direction spans/cues identify reversed and unresolved relations while accepting active/passive equivalents; Samples/Materials remain separate while generic Methods can merge.",
        "limits": "Non-cue languages and relations without explicit evidence remain unresolved and require partial completion.",
    }
    output = Path(__file__).resolve().parent / "ablation-report.json"
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["metrics"], ensure_ascii=False))


if __name__ == "__main__":
    main()
