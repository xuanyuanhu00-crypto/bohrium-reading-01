import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from test_semantic_validation import BASE  # noqa: E402


class AssemblyValidationTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        self.nanopubs = self.root / "nanopubs.json"
        self.pages = self.root / "pages.json"
        self.report = self.root / "report.json"
        self.case = self.root / "case.json"
        self.output = self.root / "result.json"
        self.case.write_text(json.dumps({
            "case_id": "assembly-regression",
            "output_contract": {"assertions": "array"},
        }), encoding="utf-8")

    def tearDown(self):
        self.tempdir.cleanup()

    def write_inputs(self, assertions, run_status="success"):
        self.nanopubs.write_text(json.dumps({
            "assertions": assertions,
            "run_status": run_status,
        }), encoding="utf-8")
        self.pages.write_text(json.dumps({"pages": [
            {"page": 7, "text": BASE["evidence"][0]["quote"]},
        ]}), encoding="utf-8")

    def validate(self, expected):
        proc = subprocess.run([
            sys.executable, str(ROOT / "scripts/validate_nanopubs.py"),
            str(self.nanopubs), str(self.pages), str(self.report),
        ], capture_output=True, text=True)
        self.assertEqual(proc.returncode, expected, proc.stderr)
        return json.loads(self.report.read_text(encoding="utf-8"))

    def assemble(self):
        proc = subprocess.run([
            sys.executable, str(ROOT / "scripts/assemble_result.py"),
            str(self.case), str(self.nanopubs), str(self.report), str(self.output),
            "--pages", str(self.pages),
        ], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(self.output.read_text(encoding="utf-8"))

    def test_forged_pass_report_with_correct_hashes_cannot_hide_current_errors(self):
        invalid = copy.deepcopy(BASE)
        invalid["statement"] += " Deliberately unsupported value 999."
        invalid["object"]["value"] = 999
        self.write_inputs([invalid])
        actual = self.validate(expected=1)
        forged = {**actual, "passed": True, "n_errors": 0,
                  "n_warnings": 0, "errors": [], "warnings": []}
        self.report.write_text(json.dumps(forged), encoding="utf-8")

        result = self.assemble()
        verification = result["verification"]
        self.assertEqual(result["status"], "partial")
        self.assertFalse(verification["passed"])
        self.assertEqual(verification["n_errors"], actual["n_errors"])
        self.assertGreater(verification["n_errors"], 0)
        self.assertEqual(verification["details"]["errors"], actual["errors"])
        self.assertEqual(verification["details"]["assertions_sha256"], forged["assertions_sha256"])
        self.assertEqual(verification["details"]["pages_sha256"], forged["pages_sha256"])
        self.assertTrue(verification["supplied_report"]["passed"])
        self.assertFalse(verification["report_matches_current"])

    def test_any_supplied_report_mismatch_blocks_success_and_is_audited(self):
        self.write_inputs([BASE])
        actual = self.validate(expected=0)
        mismatched = copy.deepcopy(actual)
        mismatched["n_warnings"] += 1
        mismatched["warnings"].append({"assertion": "forged", "code": "W?", "message": "extra"})
        self.report.write_text(json.dumps(mismatched), encoding="utf-8")

        result = self.assemble()
        verification = result["verification"]
        self.assertEqual(result["status"], "partial")
        self.assertTrue(verification["passed"])
        self.assertEqual(verification["n_errors"], 0)
        self.assertFalse(verification["report_matches_current"])
        self.assertEqual(set(verification["report_mismatched_fields"]), {"n_warnings", "warnings"})
        self.assertEqual(verification["supplied_report"], mismatched)

        wrong_type = {**actual, "n_errors": False}
        self.report.write_text(json.dumps(wrong_type), encoding="utf-8")
        verification = self.assemble()["verification"]
        self.assertFalse(verification["report_matches_current"])
        self.assertEqual(verification["report_mismatched_fields"], ["n_errors"])

    def test_run_status_is_legal_and_cannot_elevate_clean_validation(self):
        expectations = {
            "success": "success",
            "partial": "partial",
            "in_progress": "partial",
            "cannot_judge": "cannot_judge",
            "refused": "refused",
            "not-a-status": "partial",
        }
        for requested, expected in expectations.items():
            with self.subTest(run_status=requested):
                self.write_inputs([BASE], run_status=requested)
                self.validate(expected=0)
                result = self.assemble()
                self.assertEqual(result["status"], expected)
                self.assertIn(result["status"], {"success", "partial", "cannot_judge", "refused"})
        with self.subTest(run_status="unhashable JSON object"):
            self.write_inputs([BASE], run_status={"invalid": "object"})
            self.validate(expected=0)
            self.assertEqual(self.assemble()["status"], "partial")

    def test_empty_assertions_cannot_succeed_even_with_matching_clean_report(self):
        self.write_inputs([])
        actual = self.validate(expected=0)
        self.assertTrue(actual["passed"])

        result = self.assemble()
        self.assertEqual(result["status"], "cannot_judge")
        self.assertTrue(result["verification"]["passed"])
        self.assertTrue(result["verification"]["report_matches_current"])
        self.assertEqual(result["verification"]["n_errors"], 0)


if __name__ == "__main__":
    unittest.main()
