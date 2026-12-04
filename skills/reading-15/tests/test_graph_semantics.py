import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT_DIR = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPT_DIR))
from assemble_result import assemble  # noqa: E402
from case_contract import matches, validate as validate_contract  # noqa: E402
from kgutil import dump_json, file_digest  # noqa: E402
from query_graph import query_graph  # noqa: E402
from verify_graph import verify_graph  # noqa: E402


def ev(source, paragraph, quote, **spans):
    return {"source_id": source, "paragraph_id": paragraph, "quote": quote, **spans}


def graph_fixture(quote):
    subject, object_ = "N0001", "N0002"
    return {
        "case_id": "direction-test",
        "sources": [{"source_id": "S1", "role": "primary"}],
        "root_metadata": {"assigned_to": "S1"},
        "nodes": [
            {"node_id": "N0001", "name": "Method A", "type": "Method", "aliases": [],
             "attributes": {}, "sources": ["S1"], "evidence": [ev("S1", "p1", "Method A")]},
            {"node_id": "N0002", "name": "Method B", "type": "Method", "aliases": [],
             "attributes": {}, "sources": ["S1"], "evidence": [ev("S1", "p1", "Method B")]},
        ],
        "edges": [{
            "edge_id": "E0001", "type": "outperforms", "subject": subject,
            "object": object_, "conditions": "identical conditions",
            "source_role": "author_claim", "evidence": [ev("S1", "p1", quote)],
            "sources": ["S1"],
        }],
        "merge_log": [], "conflicts": [], "stats": {},
    }


def assembly_fixture():
    quote = "Method A outperforms Method B under identical conditions."
    graph = graph_fixture(quote)
    graph["case_id"] = "assembly-test"
    graph["sources"].append({"source_id": "S2", "role": "secondary"})
    corpus = {
        "sources": [{"source_id": "S1", "role": "primary"},
                    {"source_id": "S2", "role": "secondary"}],
        "paragraphs": [{"source_id": "S1", "paragraph_id": "p1", "text": quote},
                       {"source_id": "S2", "paragraph_id": "p2", "text": "Secondary source."}],
    }
    selectors = [{"kind": "entity", "value": "Method A"},
                 {"kind": "relation", "value": "outperforms"},
                 {"kind": "source", "value": "S1"}]
    return graph, corpus, selectors


def write_assembly_artifacts(root, graph, corpus, selectors, alignment=None):
    """Write current artifacts through the same callable cores used by assembly."""
    dump_json(graph, root / "graph.json")
    dump_json(corpus, root / "corpus.json")
    if alignment is not None:
        dump_json(alignment, root / "alignment.json")
    digest = file_digest(root / "graph.json")
    dump_json(verify_graph(graph, corpus, alignment, digest), root / "verification.json")
    for index, selector in enumerate(selectors, 1):
        dump_json(query_graph(graph, selector, digest), root / "queries" / f"q{index}.json")


class GraphSemanticTests(unittest.TestCase):
    def verify(self, graph, quote):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            graph_path = root / "graph.json"
            corpus_path = root / "corpus.json"
            report_path = root / "report.json"
            graph_path.write_text(json.dumps(graph), encoding="utf-8")
            corpus_path.write_text(json.dumps({
                "sources": [{"source_id": "S1", "role": "primary"}],
                "paragraphs": [{"source_id": "S1", "paragraph_id": "p1", "text": quote}],
            }), encoding="utf-8")
            proc = subprocess.run([
                sys.executable, str(SCRIPT_DIR / "verify_graph.py"),
                "--graph", str(graph_path), "--corpus", str(corpus_path),
                "--out", str(report_path),
            ], capture_output=True, text=True)
            self.assertIn(proc.returncode, (0, 1), proc.stderr)
            return proc.returncode, json.loads(report_path.read_text(encoding="utf-8"))

    def test_reversed_outperforms_edge_fails(self):
        quote = "Method B outperforms Method A under identical conditions."
        code, report = self.verify(graph_fixture(quote), quote)
        self.assertEqual(code, 1)
        self.assertTrue(any("E8" in error and "reverse" in error for error in report["errors"]))
        self.assertEqual(report["direction_check"]["reversed_edges"], 1)

    def test_correct_direction_and_explicit_spans_pass(self):
        quote = "Method A outperforms Method B under identical conditions."
        graph = graph_fixture(quote)
        code, report = self.verify(graph, quote)
        self.assertEqual(code, 0, report)
        self.assertEqual(report["direction_check"]["verified_evidence"], 1)
        graph["edges"][0]["evidence"][0].update({
            "subject_span": "Method A", "relation_span": "outperforms",
            "object_span": "Method B",
        })
        code, report = self.verify(graph, quote)
        self.assertEqual(code, 0, report)
        self.assertEqual(report["direction_check"]["verified_evidence"], 1)

    def test_cross_paper_sample_and_material_require_adjudication_but_method_aligns(self):
        entries = [
            {"name": "CS3", "type": "Sample", "aliases": [], "attributes": {},
             "evidence": [ev("S1", "p1", "CS3")]},
            {"name": "CS3", "type": "Sample", "aliases": [], "attributes": {},
             "evidence": [ev("S2", "p2", "CS3")]},
            {"name": "UGCS", "type": "Material", "aliases": [], "attributes": {},
             "evidence": [ev("S1", "p1", "UGCS")]},
            {"name": "UGCS", "type": "Material", "aliases": [], "attributes": {},
             "evidence": [ev("S2", "p2", "UGCS")]},
            {"name": "XRD", "type": "Method", "aliases": [], "attributes": {},
             "evidence": [ev("S1", "p1", "XRD")]},
            {"name": "XRD", "type": "Method", "aliases": [], "attributes": {},
             "evidence": [ev("S2", "p2", "XRD")]},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "entities.jsonl"
            output = root / "alignment.json"
            source.write_text("".join(json.dumps(entry) + "\n" for entry in entries), encoding="utf-8")
            proc = subprocess.run([
                sys.executable, str(SCRIPT_DIR / "align_entities.py"),
                "--entities", str(source), "--out", str(output),
            ], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(len(report["merge_groups"]), 1)
        self.assertEqual(report["merge_groups"][0]["survivor"], "XRD")
        self.assertEqual(len(report["candidate_pairs"]), 2)
        self.assertTrue(all(pair["suggested"] == "keep_separate" for pair in report["candidate_pairs"]))

    def test_passive_comparison_preserves_semantic_direction(self):
        quote = "Method B was outperformed by Method A under identical conditions."
        code, report = self.verify(graph_fixture(quote), quote)
        self.assertEqual(code, 0, report)
        self.assertEqual(report["direction_check"]["verified_evidence"], 1)

    def test_unresolved_direction_is_warning_not_verified(self):
        quote = "Method A and Method B were compared under identical conditions."
        code, report = self.verify(graph_fixture(quote), quote)
        self.assertEqual(code, 0, report)
        self.assertEqual(report["direction_check"]["unresolved_evidence"], 1)
        self.assertTrue(any(warning.startswith("W4") for warning in report["warnings"]))

    def test_build_rejects_manual_merge_without_evidence(self):
        entities = [
            {"name": "UGCS", "type": "Material", "aliases": [], "attributes": {},
             "evidence": [ev("S1", "p1", "UGCS")]},
            {"name": "UGCS", "type": "Material", "aliases": [], "attributes": {},
             "evidence": [ev("S2", "p2", "UGCS")]},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, payload in {
                "corpus.json": {"sources": [{"source_id": "S1", "role": "primary"},
                                              {"source_id": "S2", "role": "secondary"}],
                                 "paragraphs": [{"source_id": "S1", "paragraph_id": "p1", "text": "UGCS"},
                                                 {"source_id": "S2", "paragraph_id": "p2", "text": "UGCS"}]},
                "alignment.json": {"merge_groups": [], "candidate_pairs": []},
                "decisions.jsonl": "{\"a\":\"UGCS\",\"b\":\"UGCS#2\",\"decision\":\"merge\",\"rationale\":\"same material\",\"evidence_paragraph_ids\":[]}\n",
            }.items():
                (root / name).write_text(json.dumps(payload) if not name.endswith("jsonl") else payload,
                                         encoding="utf-8")
            (root / "entities.jsonl").write_text(
                "".join(json.dumps(entry) + "\n" for entry in entities), encoding="utf-8")
            (root / "relations.jsonl").write_text("", encoding="utf-8")
            proc = subprocess.run([
                sys.executable, str(SCRIPT_DIR / "build_graph.py"),
                "--corpus", str(root / "corpus.json"), "--entities", str(root / "entities.jsonl"),
                "--relations", str(root / "relations.jsonl"), "--alignment", str(root / "alignment.json"),
                "--decisions", str(root / "decisions.jsonl"), "--out", str(root / "graph.json"),
            ], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("requires textual rationale and evidence_paragraph_ids", proc.stdout)

    def test_load_corpus_preserves_case_id_and_creates_output_parent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inputs = root / "input"
            inputs.mkdir()
            (inputs / "corpus-manifest.json").write_text(json.dumps({
                "case_id": "case-preserved", "title": "Synthetic primary"
            }), encoding="utf-8")
            for role in ("primary", "secondary"):
                (inputs / f"{role}-material.json").write_text(json.dumps({
                    "paragraphs": [{"id": f"{role}-p1", "text": "Synthetic text"}]
                }), encoding="utf-8")
            output = root / "new" / "nested" / "corpus.json"
            proc = subprocess.run([
                sys.executable, str(SCRIPT_DIR / "load_corpus.py"),
                "--input-dir", str(inputs), "--out", str(output),
            ], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            corpus = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(corpus["case_id"], "case-preserved")

    def test_manual_merge_requires_evidence_paragraphs(self):
        quote = "Method A outperforms Method B under identical conditions."
        graph = graph_fixture(quote)
        graph["merge_log"] = [{"pair": ["Method A", "Method B"], "decision": "merged",
                               "rationale": "same method", "auto": False}]
        code, report = self.verify(graph, quote)
        self.assertEqual(code, 1)
        self.assertTrue(any("manual merge" in error for error in report["errors"]))

    def test_negated_and_wrong_condition_directions_fail(self):
        for quote, condition in (
            ("Method A does not outperform Method B under identical conditions.", "identical conditions"),
            ("Method A outperforms Method B on Task X, but Method B outperforms Method A on Task Y.", "Task Y"),
        ):
            graph = graph_fixture(quote)
            graph["edges"][0]["conditions"] = condition
            code, report = self.verify(graph, quote)
            self.assertEqual(code, 1, report)
            self.assertTrue(any("E8" in error for error in report["errors"]))

    def test_empty_attribute_cannot_bridge_conflicting_components(self):
        entries = [
            {"name": "X", "type": "Method", "aliases": [], "attributes": {"version": "1"},
             "evidence": [ev("S1", "p1", "X")]},
            {"name": "X", "type": "Method", "aliases": [], "attributes": {},
             "evidence": [ev("S1", "p2", "X")]},
            {"name": "X", "type": "Method", "aliases": [], "attributes": {"version": "2"},
             "evidence": [ev("S2", "p3", "X")]},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, output = root / "entities.jsonl", root / "alignment.json"
            source.write_text("".join(json.dumps(entry) + "\n" for entry in entries), encoding="utf-8")
            proc = subprocess.run([sys.executable, str(SCRIPT_DIR / "align_entities.py"),
                                   "--entities", str(source), "--out", str(output)],
                                  capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            alignment = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(alignment["merge_groups"][0]["member_uids"], ["X", "X#2"])
        self.assertFalse(any("X#3" in group["member_uids"] for group in alignment["merge_groups"]))

    def test_unresolved_w1_makes_result_partial_until_adjudicated(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            graph, corpus, selectors = assembly_fixture()
            graph["case_id"] = "w1"
            quote = corpus["paragraphs"][0]["text"]
            corpus["paragraphs"][1]["text"] = quote
            graph["edges"][0]["evidence"].append(ev("S2", "p2", quote))
            graph["edges"][0]["sources"] = ["S1", "S2"]
            write_assembly_artifacts(root, graph, corpus, selectors)
            case = {"case_id": "w1", "output_contract": {}}
            result = assemble(case, root, {}, root / "corpus.json")
            self.assertEqual(result["status"], "partial")
            self.assertIn("W1", result["status_reason"] + " ".join(result["uncertainty"]))

            graph["warning_adjudications"] = [{"code": "W1", "edge_id": "E0001",
                                               "rationale": "Reviewer checked both conditions."}]
            write_assembly_artifacts(root, graph, corpus, selectors)
            final = assemble(case, root, {}, root / "corpus.json")
            self.assertEqual(final["status"], "success", final["status_reason"])

    def test_forged_pass_verification_cannot_hide_current_graph_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            graph, corpus, selectors = assembly_fixture()
            graph["edges"][0]["evidence"][0]["quote"] = "not a verbatim quote"
            write_assembly_artifacts(root, graph, corpus, selectors)
            digest = file_digest(root / "graph.json")
            dump_json({"status": "pass", "graph_sha256": digest, "errors": [], "warnings": []},
                      root / "verification.json")
            case = {"case_id": "assembly-test", "output_contract": {}}
            result = assemble(case, root, {}, root / "corpus.json")
            self.assertEqual(result["status"], "partial")
            self.assertEqual(result["verification"]["status"], "fail")
            self.assertTrue(any("E1" in error for error in result["verification"]["errors"]))
            self.assertEqual(len(result["queries"]), 3)

    def test_saved_verification_mismatch_is_partial_even_when_fresh_check_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            graph, corpus, selectors = assembly_fixture()
            write_assembly_artifacts(root, graph, corpus, selectors)
            verification = json.loads((root / "verification.json").read_text(encoding="utf-8"))
            verification["warnings"] = ["W1 forged metadata"]
            dump_json(verification, root / "verification.json")
            case = {"case_id": "assembly-test", "output_contract": {}}
            result = assemble(case, root, {}, root / "corpus.json")
            self.assertEqual(result["status"], "partial")
            self.assertEqual(result["verification"]["status"], "pass")
            self.assertEqual(result["verification"]["warnings"], [])
            self.assertEqual(len(result["queries"]), 3)

    def test_query_replay_compares_complete_payload_not_only_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            graph, corpus, selectors = assembly_fixture()
            write_assembly_artifacts(root, graph, corpus, selectors)
            query_path = root / "queries" / "q1.json"
            record = json.loads(query_path.read_text(encoding="utf-8"))
            original_hash = record["graph_sha256"]
            record["matched_nodes"][0]["name"] = "Forged node name"
            dump_json(record, query_path)
            self.assertEqual(record["graph_sha256"], original_hash)
            case = {"case_id": "assembly-test", "output_contract": {}}
            result = assemble(case, root, {}, root / "corpus.json")
            self.assertEqual(result["status"], "partial")
            self.assertEqual(result["verification"]["status"], "pass")
            self.assertEqual(len(result["queries"]), 2)
            self.assertIn("完整规范化结果不一致", result["status_reason"])

    def test_assemble_cli_requires_corpus(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            case_path = root / "case.json"
            dump_json({"case_id": "assembly-test", "output_contract": {}}, case_path)
            proc = subprocess.run([
                sys.executable, str(SCRIPT_DIR / "assemble_result.py"),
                "--case", str(case_path), "--output-dir", str(root),
            ], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 2)
            self.assertIn("--corpus", proc.stderr)

    def test_unrelated_paragraph_cannot_support_manual_merge(self):
        quote = "Completely unrelated sentence without the entity names."
        graph = graph_fixture(quote)
        graph["merge_log"] = [{"pair": ["Method A", "Method B"], "pair_uids": ["Method A", "Method B"],
                               "decision": "merged", "rationale": "same method", "auto": False,
                               "evidence_paragraph_ids": ["p1"]}]
        code, report = self.verify(graph, quote)
        self.assertEqual(code, 1)
        self.assertTrue(any("must mention the entities" in error for error in report["errors"]))

    def test_nested_contract_and_unknown_types_are_strict(self):
        spec = {"type": "object", "required": ["value"],
                "properties": {"value": {"type": "string"}}}
        self.assertFalse(matches({}, spec))
        self.assertTrue(matches({"value": "ok"}, spec))
        self.assertFalse(matches(-1, {"type": "number", "minimum": 0}))
        with self.assertRaisesRegex(ValueError, "Unknown declared type"):
            matches(123, {"type": "strnig"})
        case = {"case_id": "nested", "output_contract": {"answer": spec}}
        self.assertTrue(validate_contract(case, {"answer": {}}))


if __name__ == "__main__":
    unittest.main()
