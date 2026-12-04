import copy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from validate_note import validate_note  # noqa: E402
from assemble_result import assemble  # noqa: E402
from test_note_semantics import valid_bundle  # noqa: E402


class AdversarialNoteTests(unittest.TestCase):
    def test_condition_value_swap_is_rejected(self):
        bundle = valid_bundle()
        quote = "At 7 d the test mortar reached 20.0 MPa; at 28 d it reached 42.6 MPa."
        bundle["evidence"][0]["excerpt"]["text"] = quote
        bundle["claims"][0]["statement"] = "At 7 d, the test mortar reached 42.6 MPa."
        bundle["claims"][0]["context"] = {}
        with self.assertRaisesRegex(ValueError, "condition-value mismatch"):
            validate_note(bundle)

    def test_statement_cannot_fabricate_source_attribution(self):
        bundle = valid_bundle()
        bundle["claims"][0].update({
            "statement": "The authors suggest that pozzolanic reaction causes strength development.",
            "epistemic_kind": "author_interpretation", "context": {}})
        bundle["evidence"][1]["excerpt"]["text"] = "Strength increased after the pozzolanic reaction."
        with self.assertRaisesRegex(ValueError, "statement wording alone"):
            validate_note(bundle)

    def test_check_files_rejects_changed_source_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp) / "fixture"
            shutil.copytree(ROOT / "examples/fixture", destination)
            (destination / "source.txt").write_text("Completely unrelated content.\n", encoding="utf-8")
            proc = subprocess.run([
                sys.executable, str(ROOT / "scripts/validate_note.py"),
                str(destination / "paper-note.json"), "--check-files"], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("declared hash", proc.stderr)

    def test_supplied_fields_cannot_replace_checked_claims(self):
        case = {"case_id": "demo", "output_contract": {"claims": "array"}}
        with self.assertRaisesRegex(ValueError, "cannot override"):
            assemble(case, valid_bundle(), {"claims": []})

    def test_assembly_rejects_missing_skill_and_changed_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "fixture"
            shutil.copytree(ROOT / "examples/fixture", work)
            note = work / "paper-note.json"
            original = note.read_text(encoding="utf-8")
            invalid = json.loads(original)
            del invalid["run"]["skill"]
            note.write_text(json.dumps(invalid), encoding="utf-8")
            output = work / "result.json"
            command = [sys.executable, str(ROOT / "scripts/assemble_result.py"),
                       str(work / "case.json"), str(note), str(output)]
            for problem in ("skill", "declared hash"):
                with self.subTest(problem=problem):
                    proc = subprocess.run(command, capture_output=True, text=True)
                    self.assertNotEqual(proc.returncode, 0)
                    self.assertIn(problem, proc.stderr)
                    self.assertFalse(output.exists())
                if problem == "skill":
                    note.write_text(original, encoding="utf-8")
                    (work / "source.txt").write_text("Unrelated text.\n", encoding="utf-8")


if __name__ == "__main__":
    unittest.main()
