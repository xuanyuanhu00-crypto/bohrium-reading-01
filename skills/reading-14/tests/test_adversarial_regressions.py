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


class AdversarialNanopubTests(unittest.TestCase):
    def validate(self, assertion, page_text):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            nanopubs, pages = root / "nanopubs.json", root / "pages.json"
            nanopubs.write_text(json.dumps({"assertions": [assertion]}), encoding="utf-8")
            pages.write_text(json.dumps({"pages": [{"page": 7, "text": page_text}]}), encoding="utf-8")
            proc = subprocess.run([sys.executable, str(ROOT / "scripts/validate_nanopubs.py"),
                                   str(nanopubs), str(pages)], capture_output=True, text=True)
            self.assertIn(proc.returncode, (0, 1), proc.stderr)
            return proc.returncode, json.loads(proc.stdout)

    def causal(self, statement, quote):
        assertion = copy.deepcopy(BASE)
        assertion.update({"statement": statement, "relation": "causes",
                          "object": {"text": "strength development", "value": None, "unit": None},
                          "qualifiers": {}, "strength": {"level": "established", "source_wording": ""},
                          "evidence": [{"quote": quote, "page": 7, "support": "direct"}]})
        return assertion

    def test_negated_cause_is_not_positive_support(self):
        quote = "Pozzolanic reaction does not cause strength development."
        code, report = self.validate(self.causal(
            "Pozzolanic reaction causes strength development.", quote), quote)
        self.assertEqual(code, 1)
        self.assertTrue(any(error["code"] == "E8_NEGATED_CAUSAL_EVIDENCE" for error in report["errors"]))

    def test_alone_is_exclusion_and_conflicts_with_combined_effect(self):
        quote = "This is attributed to the combined effect of cement hydration and pozzolanic reaction."
        code, report = self.validate(self.causal(
            "Pozzolanic reaction alone causes strength development.", quote), quote)
        self.assertEqual(code, 1)
        self.assertTrue(any(error["code"] == "E8_UNSUPPORTED_SOLE_CAUSE" for error in report["errors"]))

    def test_exact_table_row_and_header_unit(self):
        table = "| Mix | 28 d (MPa) |\n| CS30 | 99.0 |\n| CS3 | 42.6 |"
        assertion = copy.deepcopy(BASE)
        assertion.update({"statement": "At 28 d, CS3 reached 42.6 MPa.",
                          "subject": {"text": "CS3", "type": "material"},
                          "object": {"text": "strength", "value": 42.6, "unit": "MPa"},
                          "qualifiers": {"conditions": "28 d"},
                          "evidence": [{"quote": table, "page": 7, "support": "direct"}]})
        code, report = self.validate(assertion, table)
        self.assertEqual(code, 0, report)
        assertion["statement"] = "At 28 d, CS3 reached 42.6 GPa."
        assertion["object"]["unit"] = "GPa"
        code, report = self.validate(assertion, table)
        self.assertEqual(code, 1)
        self.assertTrue(any(error["code"] == "E7_TABLE_UNIT_MISMATCH" for error in report["errors"]))

    def test_reversed_causal_direction_rejected(self):
        """证据写 'agglomeration inhibits particle dispersion'，断言倒过来说
        'particle dispersion inhibits agglomeration' 必须被拒。"""
        quote = "Particle agglomeration inhibits particle dispersion in the matrix."
        assertion = copy.deepcopy(BASE)
        assertion.update({
            "statement": "Particle dispersion inhibits particle agglomeration.",
            "relation": "inhibits",
            "subject": {"text": "particle dispersion", "type": "concept"},
            "object": {"text": "particle agglomeration", "value": None, "unit": None},
            "qualifiers": {},
            "evidence": [{"quote": quote, "page": 7, "support": "direct"}]})
        code, report = self.validate(assertion, quote)
        self.assertEqual(code, 1)
        self.assertTrue(any(error["code"] == "E8_CAUSAL_DIRECTION_REVERSED"
                            for error in report["errors"]))
        # 方向一致时通过
        assertion["statement"] = "Particle agglomeration inhibits particle dispersion."
        assertion["subject"] = {"text": "particle agglomeration", "type": "concept"}
        assertion["object"] = {"text": "particle dispersion", "value": None, "unit": None}
        code, report = self.validate(assertion, quote)
        self.assertEqual(code, 0, report)

    def test_comparative_statement_needs_comparison_group(self):
        """比较级断言必须保留证据中的比较组；缺失或错配比较组均拒绝。"""
        quote = ("The hybrid coating showed higher corrosion resistance than "
                 "the uncoated substrate in salt spray tests.")
        assertion = copy.deepcopy(BASE)
        assertion.update({
            "statement": "The hybrid coating showed higher corrosion resistance.",
            "relation": "outperforms",
            "object": {"text": "corrosion resistance", "value": None, "unit": None},
            "qualifiers": {},
            "evidence": [{"quote": quote, "page": 7, "support": "direct"}]})
        code, report = self.validate(assertion, quote)
        self.assertEqual(code, 1)
        self.assertTrue(any(error["code"] == "E9_COMPARISON_GROUP_MISSING"
                            for error in report["errors"]))
        # 错配比较组
        assertion["statement"] = ("The hybrid coating showed higher corrosion "
                                  "resistance than the epoxy control.")
        code, report = self.validate(assertion, quote)
        self.assertEqual(code, 1)
        self.assertTrue(any(error["code"] == "E9_COMPARISON_GROUP_MISMATCH"
                            for error in report["errors"]))
        # 比较组记录在 qualifiers 中即可通过
        assertion["statement"] = "The hybrid coating showed higher corrosion resistance."
        assertion["qualifiers"] = {"comparison_group": "the uncoated substrate"}
        code, report = self.validate(assertion, quote)
        self.assertEqual(code, 0, report)

    def test_authors_must_be_string_array(self):
        assertion = copy.deepcopy(BASE)
        assertion["provenance"]["authors"] = "Author"
        code, report = self.validate(assertion, assertion["evidence"][0]["quote"])
        self.assertEqual(code, 1)
        self.assertTrue(any(error["code"] == "E6" for error in report["errors"]))

    def test_assembly_requires_assertion_and_pages_binding(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            nanopubs = root / "nanopubs.json"
            pages = root / "pages.json"
            report = root / "report.json"
            case = root / "case.json"
            nanopubs.write_text(json.dumps({"assertions": [BASE], "run_status": "success"}), encoding="utf-8")
            pages.write_text(json.dumps({"pages": [{"page": 7, "text": BASE["evidence"][0]["quote"]}]}), encoding="utf-8")
            case.write_text(json.dumps({"case_id": "bind", "output_contract": {"assertions": "array"}}), encoding="utf-8")
            proc = subprocess.run([sys.executable, str(ROOT / "scripts/validate_nanopubs.py"),
                                   str(nanopubs), str(pages), str(report)], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            output = root / "result.json"
            command = [sys.executable, str(ROOT / "scripts/assemble_result.py"),
                       str(case), str(nanopubs), str(report), str(output), "--pages", str(pages)]
            proc = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(json.loads(output.read_text(encoding="utf-8"))["status"], "success")
            pages.write_text(json.dumps({"pages": [{"page": 7, "text": "Unrelated replacement text."}]}), encoding="utf-8")
            subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(json.loads(output.read_text(encoding="utf-8"))["status"], "partial")
            report.write_text(json.dumps({"passed": True, "n_errors": 0}), encoding="utf-8")
            subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(json.loads(output.read_text(encoding="utf-8"))["status"], "partial")


if __name__ == "__main__":
    unittest.main()
