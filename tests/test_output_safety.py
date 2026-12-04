import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class OutputSafetyTests(unittest.TestCase):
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
