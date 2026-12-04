import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class OutputSafetyTests(unittest.TestCase):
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
