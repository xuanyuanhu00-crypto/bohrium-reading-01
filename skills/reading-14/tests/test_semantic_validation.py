import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "validate_nanopubs.py"
QUOTE = (
    "The compressive strengths for test mortars at 28 d and\n"
    "90 d are acquired as 87% and 91% of that for the control mortars, respectively."
)
BASE = {
    "id": "NP-test-A001",
    "statement": "At 28 d, the test mortar reached 87% of the compressive strength of its corresponding control mortar.",
    "statement_lang": "en",
    "subject": {"text": "test mortar", "type": "material"},
    "relation": "measured_as",
    "object": {"text": "relative compressive strength", "value": 87, "unit": "%"},
    "qualifiers": {"conditions": "At 28 d relative to the corresponding control mortar."},
    "strength": {"level": "established", "source_wording": "are acquired"},
    "confidence": {"level": "high", "basis": "Direct text"},
    "provenance": {
        "paper_title": "Fixture", "authors": ["Author"], "year": 2019,
        "doi": None, "source_file": "fixture.pdf",
    },
    "evidence": [{"quote": QUOTE, "page": 7, "support": "direct"}],
}


class SemanticValidationTests(unittest.TestCase):
    def validate(self, assertion, page_text=None):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            nanopubs = root / "nanopubs.json"
            pages = root / "pages.json"
            nanopubs.write_text(json.dumps({"assertions": [assertion]}), encoding="utf-8")
            pages.write_text(json.dumps({"pages": [
                {"page": 7, "text": page_text or QUOTE}
            ]}), encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, str(SCRIPT), str(nanopubs), str(pages)],
                capture_output=True, text=True)
            self.assertIn(proc.returncode, (0, 1), proc.stderr)
            return proc.returncode, json.loads(proc.stdout)

    def test_original_counterexample_fails_and_correct_mapping_passes(self):
        swapped = copy.deepcopy(BASE)
        swapped["statement"] = swapped["statement"].replace("87%", "91%")
        swapped["object"]["value"] = 91
        code, report = self.validate(swapped)
        self.assertEqual(code, 1)
        self.assertFalse(report["passed"])
        self.assertIn("E7_CONDITION_VALUE_MISMATCH", {e["code"] for e in report["errors"]})
        code, report = self.validate(BASE)
        self.assertEqual(code, 0)
        self.assertTrue(report["passed"])

    def test_combined_effect_does_not_support_sole_cause(self):
        assertion = copy.deepcopy(BASE)
        assertion["statement"] = "Pozzolanic reaction is the sole cause of strength development."
        assertion["subject"] = {"text": "pozzolanic reaction", "type": "concept"}
        assertion["relation"] = "causes"
        assertion["object"] = {"text": "strength development", "value": None, "unit": None}
        assertion["qualifiers"] = {}
        assertion["strength"] = {"level": "established", "source_wording": "is attributed"}
        quote = "This is attributed to the combined effect of cement hydration and pozzolanic reaction."
        assertion["evidence"] = [{"quote": quote, "page": 7, "support": "direct"}]
        code, report = self.validate(assertion, quote)
        self.assertEqual(code, 1)
        self.assertIn("E8_UNSUPPORTED_SOLE_CAUSE", {e["code"] for e in report["errors"]})

    def test_table_row_column_mismatch_fails(self):
        table = (
            "| Mix | 7 d (MPa) | 28 d (MPa) |\n"
            "| PLC | 46.8 | 48.9 |\n"
            "| CS3 | 26.7 | 42.6 |"
        )
        assertion = copy.deepcopy(BASE)
        assertion["statement"] = "At 28 d, CS3 had a compressive strength of 26.7 MPa."
        assertion["subject"] = {"text": "CS3", "type": "material"}
        assertion["object"] = {"text": "compressive strength", "value": 26.7, "unit": "MPa"}
        assertion["qualifiers"] = {"conditions": "At 28 d."}
        assertion["strength"] = {"level": "established", "source_wording": ""}
        assertion["evidence"] = [{"quote": table, "page": 7, "support": "direct"}]
        code, report = self.validate(assertion, table)
        self.assertEqual(code, 1)
        self.assertIn("E7_TABLE_CELL_MISMATCH", {e["code"] for e in report["errors"]})
        assertion["statement"] = assertion["statement"].replace("26.7", "42.6")
        assertion["object"]["value"] = 42.6
        code, report = self.validate(assertion, table)
        self.assertEqual(code, 0, report)

    def test_indirect_causal_inference_is_not_direct_evidence_error(self):
        assertion = copy.deepcopy(BASE)
        assertion["statement"] = "Pozzolanic reaction causes strength development."
        assertion["subject"] = {"text": "pozzolanic reaction", "type": "concept"}
        assertion["relation"] = "causes"
        assertion["object"] = {"text": "strength development", "value": None, "unit": None}
        assertion["qualifiers"] = {}
        assertion["strength"] = {"level": "suggestive", "source_wording": ""}
        assertion["confidence"] = {"level": "low", "basis": "Explicit indirect inference"}
        quote = "The pozzolanic reaction and strength development increased."
        assertion["evidence"] = [{
            "quote": quote, "page": 7, "support": "indirect",
            "note": "Inference from co-occurrence; the source does not directly state causation."
        }]
        code, report = self.validate(assertion, quote)
        self.assertEqual(code, 0, report)
        self.assertNotIn("E8_UNSUPPORTED_CAUSAL_WORDING", {e["code"] for e in report["errors"]})


if __name__ == "__main__":
    unittest.main()
