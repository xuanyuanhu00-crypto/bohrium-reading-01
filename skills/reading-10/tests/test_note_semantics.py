from pathlib import Path
import sys
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "validate_note.py"
sys.path.insert(0, str(SCRIPT.parent))
import validate_note
import assemble_result


def valid_bundle():
    return {
        "schema_version": "0.1.0",
        "bundle_id": "bundle-test",
        "run": {
            "run_id": "run-test", "skill": "structured-note-taking",
            "skill_version": "0.2.0", "started_at": "2026-12-02T00:00:00+00:00",
            "scope": "test", "status": "succeeded", "parent_bundle_ids": [],
        },
        "documents": [{
            "document_id": "doc-1", "kind": "literature", "metadata": {},
            "file": {"media_type": "application/pdf", "sha256": "a" * 64,
                     "page_count": 7},
        }],
        "evidence": [
            {
                "evidence_id": "ev-obs", "document_id": "doc-1",
                "created_by_run_id": "run-test",
                "locator": {"kind": "pdf_page", "page_index": 7},
                "excerpt": {"text": "The test mortar reached 42.6 MPa at 28 d.",
                            "method": "native_text"},
            },
            {
                "evidence_id": "ev-interp", "document_id": "doc-1",
                "created_by_run_id": "run-test",
                "locator": {"kind": "pdf_page", "page_index": 7},
                "excerpt": {"text": "This is attributed to the combined effect of cement hydration and pozzolanic reaction.",
                            "method": "native_text"},
            },
        ],
        "claims": [
            {
                "claim_id": "C-OBS", "created_by_run_id": "run-test",
                "statement": "At 28 d, the test mortar reached 42.6 MPa.",
                "kind": "author_reported", "epistemic_kind": "direct_observation",
                "evidence_links": [{"evidence_id": "ev-obs", "relation": "support"}],
                "review_status": "unreviewed",
                "context": {"condition": "28 d"},
            },
            {
                "claim_id": "C-INT", "created_by_run_id": "run-test",
                "statement": "The authors attribute strength development to the combined effect of cement hydration and pozzolanic reaction.",
                "kind": "author_reported", "epistemic_kind": "author_interpretation",
                "evidence_links": [{"evidence_id": "ev-interp", "relation": "support"}],
                "review_status": "unreviewed",
            },
        ],
        "artifacts": [
            {"artifact_id": "a-json", "created_by_run_id": "run-test",
             "media_type": "application/json", "path": "paper-note.json",
             "evidence_ids": ["ev-obs", "ev-interp"], "claim_ids": ["C-OBS", "C-INT"]},
            {"artifact_id": "a-md", "created_by_run_id": "run-test",
             "media_type": "text/markdown", "path": "paper-note.md",
             "evidence_ids": ["ev-obs", "ev-interp"], "claim_ids": ["C-OBS", "C-INT"]},
        ],
        "issues": [],
        "not_reported": [{
            "topic": "7 d relative strength as an exact reported percentage",
            "search_scope": "Full extracted text and Table 4; only an upper bound is stated",
            "document_ids": ["doc-1"], "evidence_ids": ["ev-obs"],
        }],
        "note": {"mode": "deep_reading", "sections": [{
            "title": "Results", "claim_ids": ["C-OBS", "C-INT"]
        }]},
    }


class NoteSemanticTests(unittest.TestCase):
    def assert_invalid(self, bundle, text):
        with self.assertRaisesRegex(ValueError, text):
            validate_note.validate_note(bundle)

    def test_valid_observation_interpretation_and_not_reported(self):
        validate_note.validate_note(valid_bundle())

    def test_observation_number_must_be_in_support_quote(self):
        bundle = valid_bundle()
        bundle["claims"][0]["statement"] = "At 28 d, the test mortar reached 45.0 MPa."
        self.assert_invalid(bundle, "numeric values/conditions absent")

    def test_observation_cannot_absorb_author_attribution(self):
        bundle = valid_bundle()
        bundle["claims"][0]["epistemic_kind"] = "direct_observation"
        bundle["claims"][0]["statement"] = "The strength gain is attributed to pozzolanic reaction."
        bundle["claims"][0]["context"] = {}
        bundle["claims"][0]["evidence_links"] = [{"evidence_id": "ev-interp", "relation": "support"}]
        self.assert_invalid(bundle, "contains attribution")

    def test_author_interpretation_requires_attribution_cue(self):
        bundle = valid_bundle()
        bundle["claims"][1]["statement"] = "Cement hydration and pozzolanic reaction jointly increase strength."
        bundle["evidence"][1]["excerpt"]["text"] = "Cement hydration and pozzolanic reaction jointly increase strength."
        self.assert_invalid(bundle, "needs explicit attribution")

    def test_linked_evidence_requires_excerpt(self):
        bundle = valid_bundle()
        del bundle["evidence"][0]["excerpt"]
        self.assert_invalid(bundle, "lacks a verbatim excerpt")

    def test_not_reported_references_are_checked(self):
        bundle = valid_bundle()
        bundle["not_reported"][0]["document_ids"] = ["doc-unknown"]
        self.assert_invalid(bundle, "unknown IDs")

    def test_assembly_preserves_structured_not_reported(self):
        result = assemble_result.assemble(
            {"case_id": "case-test", "output_contract": {}}, valid_bundle(), {})
        self.assertEqual(result["not_reported"][0]["document_ids"], ["doc-1"])

    # ---- 边界条件保真（时间/温度等边界不得丢失或错配） ----

    def test_value_without_condition_rejected_when_support_pairs_one(self):
        """陈述只写数值、删去 25 °C 边界，而支持引文把数值与条件绑定 -> 拒绝。"""
        bundle = valid_bundle()
        bundle["evidence"][0]["excerpt"]["text"] = (
            "At 25 °C the measured voltage was 2.0 V.")
        bundle["claims"] = [{
            "claim_id": "C-OBS", "created_by_run_id": "run-test",
            "statement": "The measured voltage was 2.0 V.",
            "kind": "author_reported", "epistemic_kind": "direct_observation",
            "evidence_links": [{"evidence_id": "ev-obs", "relation": "support"}],
            "review_status": "unreviewed",
        }]
        bundle["note"] = {"mode": "deep_reading",
                          "sections": [{"title": "Results", "claim_ids": ["C-OBS"]}]}
        self.assert_invalid(bundle, "boundary condition omitted")

    def test_temperature_condition_value_mismatch_rejected(self):
        """7 d 条件被换成错配数值（时间边界之外，温度边界同样受检）。"""
        bundle = valid_bundle()
        bundle["evidence"][0]["excerpt"]["text"] = (
            "At 25 °C the measured voltage was 2.0 V; at 60 °C it was 1.5 V.")
        bundle["claims"] = [{
            "claim_id": "C-OBS", "created_by_run_id": "run-test",
            "statement": "At 60 °C, the measured voltage was 2.0 V.",
            "kind": "author_reported", "epistemic_kind": "direct_observation",
            "evidence_links": [{"evidence_id": "ev-obs", "relation": "support"}],
            "review_status": "unreviewed",
            "context": {"condition": "60 °C"},
        }]
        bundle["note"] = {"mode": "deep_reading",
                          "sections": [{"title": "Results", "claim_ids": ["C-OBS"]}]}
        self.assert_invalid(bundle, "condition-value mismatch")

    # ---- 负结果与局限 ----

    def test_limitation_cue_evidence_requires_entry(self):
        """成功笔记的证据含局限线索但 limitations/not_reported 均无记录 -> 拒绝。"""
        bundle = valid_bundle()
        bundle["evidence"][1]["excerpt"]["text"] = (
            "This is attributed to the combined effect of cement hydration and "
            "pozzolanic reaction. However, the stability under damp heat was "
            "not evaluated in this work.")
        bundle["not_reported"] = []
        self.assert_invalid(bundle, "limitation")

    def test_limitation_entry_satisfies_cue_and_references_checked(self):
        bundle = valid_bundle()
        bundle["evidence"][1]["excerpt"]["text"] = (
            "This is attributed to the combined effect of cement hydration and "
            "pozzolanic reaction. However, the stability under damp heat was "
            "not evaluated in this work.")
        bundle["not_reported"] = []
        bundle["limitations"] = [{
            "statement": "Stability under damp heat was not evaluated.",
            "scope": "authors' stated limitation",
            "claim_ids": ["C-INT"], "evidence_ids": ["ev-interp"],
            "document_ids": ["doc-1"],
        }]
        validate_note.validate_note(bundle)
        bad = valid_bundle()
        bad["limitations"] = [{
            "statement": "x", "claim_ids": ["C-UNKNOWN"],
            "document_ids": ["doc-1"],
        }]
        self.assert_invalid(bad, "unknown IDs")

    def test_neutral_wording_causal_misclassification_rejected(self):
        """措辞中性的因果断言（caused）不得登记为直接观测。"""
        bundle = valid_bundle()
        bundle["evidence"][0]["excerpt"]["text"] = (
            "Contact resistance caused the measured voltage of 2.0 V.")
        bundle["claims"][0]["statement"] = (
            "Contact resistance caused the measured voltage of 2.0 V.")
        bundle["claims"][0]["context"] = {}
        self.assert_invalid(bundle, "contains attribution")


if __name__ == "__main__":
    unittest.main()
