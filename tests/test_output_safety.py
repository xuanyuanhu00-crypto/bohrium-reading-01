import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from case_contract import complete, validate


class OutputSafetyTests(unittest.TestCase):
    def test_closed_contract_projects_nested_fields_and_flags_extras(self):
        case = {"case_id": "closed", "output_contract": {"type": "object", "additionalProperties": False,
                "required": ["document"], "properties": {"optional": {"type": "integer"},
                "document": {"type": "object", "additionalProperties": False, "required": ["title"],
                             "properties": {"title": {"type": "string"}}}}}}
        core = {"case_id": "closed", "status": "success", "status_reason": "", "sources": [],
                "uncertainty": [], "not_reported": [], "change_records": []}
        raw = {**core, "document": {"title": "Paper", "doi": "10.1/demo"}, "sections": []}
        result = complete(case, raw)
        self.assertEqual(result, {**core, "document": {"title": "Paper"}})
        self.assertEqual(validate(case, result), [])
        self.assertEqual(validate(case, raw), ["unexpected field: sections",
                                               "field value does not match the declared type or enum: document"])

    def test_unresolved_nonnullable_field_is_checked_as_partial_only(self):
        case = {"case_id": "incomplete", "output_contract": {"strength": "number", "optional_value": ["integer", "null"]}}
        core = {"case_id": "incomplete", "status": "success", "status_reason": "", "sources": [],
                "uncertainty": [], "not_reported": [], "change_records": []}
        result = complete(case, core, {"strength": 42.6})
        self.assertEqual(result["status"], "partial")
        self.assertNotIn("strength", result)
        self.assertIsNone(result["optional_value"])
        self.assertEqual(validate(case, result), ["missing field: strength"])
        self.assertEqual(validate(case, result, allow_partial=True), [])
        self.assertIn("field has no original-source evidence: strength",
                      validate(case, result | {"strength": 42.6}, allow_partial=True))
        self.assertIn("successful result has an unanswered field: optional_value",
                      validate(case, result | {"status": "success"}, allow_partial=True))

    def test_manual_values_require_matching_body_evidence_per_field(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf, out = root / "paper.pdf", root / "bundle"
            subprocess.run([sys.executable, str(ROOT / "examples/make_demo_pdf.py"), str(pdf)],
                           check=True, capture_output=True, text=True)
            subprocess.run([sys.executable, str(ROOT / "scripts/parse_pdf.py"), str(pdf),
                            "--out-dir", str(out)], check=True, capture_output=True, text=True)
            bundle = out / "paper.json"
            evidence = {row["evidence_id"]: row.get("excerpt", {}).get("text", "")
                        for row in json.loads(bundle.read_text(encoding="utf-8"))["evidence"]}
            paragraph = next(eid for eid, quote in evidence.items() if "Sample A reached" in quote)
            wrong_cell = next(eid for eid, quote in evidence.items() if quote == "45.0")
            case, values, bindings = (root / name for name in ("case.json", "values.json", "bindings.json"))
            case.write_text(json.dumps({"case_id": "body", "output_contract": {"type": "object",
                           "additionalProperties": False, "required": ["strength"],
                           "properties": {"strength": {"type": "number"}}}}), encoding="utf-8")
            command = [sys.executable, str(ROOT / "scripts/map_result.py"), "--bundle", str(bundle),
                       "--case", str(case), "--fields", str(values)]
            for label, value, evidence_id in [("matching", 42.6, paragraph), ("unbound", 42.6, None),
                                               ("wrong-value", 45.0, paragraph), ("table-decoy", 45.0, wrong_cell)]:
                with self.subTest(label=label):
                    output = root / f"{label}.json"
                    values.write_text(json.dumps({"strength": value}), encoding="utf-8")
                    bindings.write_text(json.dumps({"strength": [evidence_id]}), encoding="utf-8")
                    flags = ["--field-evidence", str(bindings)] if evidence_id else ["--source-evidence", paragraph]
                    subprocess.run([*command, *flags, "--output", str(output)], check=True, capture_output=True, text=True)
                    result = json.loads(output.read_text(encoding="utf-8"))
                    self.assertNotIn("tables", result)
                    self.assertEqual(result["status"], "success" if label == "matching" else "partial")
                    self.assertEqual(result.get("strength"), 42.6 if label == "matching" else None)
                    self.assertEqual(validate(json.loads(case.read_text(encoding="utf-8")), result, allow_partial=True), [])

    def test_table_fields_use_current_value_and_leave_missing_field_partial(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf, out = root / "paper.pdf", root / "bundle"
            subprocess.run([sys.executable, str(ROOT / "examples/make_demo_pdf.py"), str(pdf)],
                           check=True, capture_output=True, text=True)
            subprocess.run([sys.executable, str(ROOT / "scripts/parse_pdf.py"), str(pdf),
                            "--out-dir", str(out)], check=True, capture_output=True, text=True)
            case, selectors, manual = (root / name for name in ("case.json", "selectors.json", "manual.json"))
            case.write_text(json.dumps({"case_id": "table-fields", "output_contract": {
                "strength_28d": "number", "not_located": {"type": ["number", "null"]},
            }}), encoding="utf-8")
            query = {"table_number": "1", "row": "CS3", "column": "28 d", "page": 1}
            selectors.write_text(json.dumps({"strength_28d": query, "not_located": query | {"row": "other"}}),
                                 encoding="utf-8")
            command = [sys.executable, str(ROOT / "scripts/map_result.py"), "--bundle", str(out / "paper.json"),
                       "--case", str(case), "--table-fields", str(selectors)]
            result = root / "result.json"
            subprocess.run([*command, "--output", str(result)], check=True, capture_output=True, text=True)
            payload = json.loads(result.read_text(encoding="utf-8"))
            self.assertEqual(payload["status"], "partial")
            self.assertEqual(payload["strength_28d"], 42.6)
            self.assertIsNone(payload["not_located"])
            self.assertEqual([item["quote"] for item in payload["sources"] if item.get("field") == "strength_28d"],
                             ["CS3", "28 d", "42.6"])
            manual.write_text('{"strength_28d":45.0}', encoding="utf-8")
            conflicting = root / "conflicting.json"
            proc = subprocess.run([*command, "--output", str(conflicting), "--fields", str(manual)],
                                  capture_output=True, text=True)
            self.assertEqual(proc.returncode, 1)
            self.assertFalse(conflicting.exists())

    def test_mapping_cannot_overwrite_source_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf, out = root / "paper.pdf", root / "bundle"
            subprocess.run([sys.executable, str(ROOT / "examples/make_demo_pdf.py"), str(pdf)],
                           check=True, capture_output=True, text=True)
            subprocess.run([sys.executable, str(ROOT / "scripts/parse_pdf.py"), str(pdf),
                            "--out-dir", str(out)], check=True, capture_output=True, text=True)
            bundle = out / "paper.json"
            original = bundle.read_bytes()
            proc = subprocess.run([sys.executable, str(ROOT / "scripts/map_result.py"),
                                   "--bundle", str(bundle), "--case-id", "collision",
                                   "--output", str(bundle)], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(bundle.read_bytes(), original)

    def test_mapping_rejects_success_bundle_without_run_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf, out = root / "paper.pdf", root / "bundle"
            subprocess.run([sys.executable, str(ROOT / "examples/make_demo_pdf.py"), str(pdf)],
                           check=True, capture_output=True, text=True)
            subprocess.run([sys.executable, str(ROOT / "scripts/parse_pdf.py"), str(pdf),
                            "--out-dir", str(out)], check=True, capture_output=True, text=True)
            bundle = out / "paper.json"
            data = json.loads(bundle.read_text(encoding="utf-8"))
            self.assertEqual(data["run"]["status"], "succeeded")
            del data["run"]["run_id"]
            bundle.write_text(json.dumps(data), encoding="utf-8")
            result = root / "result.json"
            proc = subprocess.run([sys.executable, str(ROOT / "scripts/map_result.py"),
                                   "--bundle", str(bundle), "--case-id", "invalid",
                                   "--output", str(result)], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertIn("run_id", proc.stderr)
            self.assertFalse(result.exists())


if __name__ == "__main__":
    unittest.main()
