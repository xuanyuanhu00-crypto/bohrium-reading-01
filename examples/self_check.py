"""One-command offline acceptance check for reading-01."""
import importlib.util
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile
from hashlib import sha256


ROOT = Path(__file__).resolve().parents[1]
REPORT = Path(__file__).resolve().parent / "self-check-report.json"
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
CHECKS = []


def run(name, command, expected=0):
    proc = subprocess.run([sys.executable, *map(str, command)], cwd=ROOT,
                          capture_output=True, text=True)
    CHECKS.append({"name": name, "passed": proc.returncode == expected,
                   "returncode": proc.returncode})
    if proc.returncode != expected:
        raise RuntimeError(f"{name}: {proc.stderr[-1000:]}")
    return proc


def source_digest():
    digest = sha256()
    paths = [path for pattern in ("scripts/*.py", "tests/*.py", "examples/*.py",
                                  "resources/*.json", "references/*.json")
             for path in ROOT.glob(pattern)]
    for path in sorted(paths):
        digest.update(path.relative_to(ROOT).as_posix().encode("utf-8"))
        digest.update(path.read_bytes())
    return digest.hexdigest()


def main():
    missing = [name for name in ("pdfplumber", "pdfminer", "jsonschema")
               if importlib.util.find_spec(name) is None]
    CHECKS.append({"name": "dependencies", "passed": not missing, "missing": missing})
    if missing:
        raise RuntimeError(f"Missing dependencies: {missing}")
    tests = run("unit_tests", ["-m", "unittest", "discover", "-s", "tests"])
    match = re.search(r"Ran (\d+) tests?", tests.stderr)
    CHECKS.append({"name": "unit_test_count", "passed": bool(match and int(match.group(1)) >= 10),
                   "minimum": 10, "observed": int(match.group(1)) if match else None})
    run("layout_self_test", ["scripts/pdf_layout.py"])
    run("innovation_ablation", ["examples/ablation.py"])
    ablation = json.loads((ROOT / "examples/ablation-report.json").read_text(encoding="utf-8"))
    CHECKS.append({"name": "ablation_metrics", "passed":
                   ablation["metrics"]["current_errors_detected"] == 2 and
                   ablation["metrics"]["current_correct_cases_accepted"] == 2})
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        pdf = work / "paper.pdf"
        out = work / "run"
        result = out / "result.json"
        run("generate_synthetic_pdf", ["examples/make_demo_pdf.py", pdf])
        run("parse_pdf", ["scripts/parse_pdf.py", pdf, "--out-dir", out])
        run("validate_bundle", ["scripts/validate_paper.py", out / "paper.json"])
        run("assemble_result", ["scripts/map_result.py", "--bundle", out / "paper.json",
                                "--case", "examples/fixture/case.json", "--output", result])
        run("dynamic_contract", ["scripts/case_contract.py", "examples/fixture/case.json", result])
        data = json.loads(result.read_text(encoding="utf-8"))
        passed = (data["status"] == "success" and len(data["tables"]) == 1 and
                  data["tables"][0]["row_count"] == 3 and len(data["sources"]) == 9)
        CHECKS.append({"name": "end_to_end_content", "passed": passed})
        if not passed:
            raise RuntimeError("Unexpected synthetic PDF result")
        run("existing_output_rejected", ["scripts/parse_pdf.py", pdf, "--out-dir", out], expected=2)
    files = [path for path in ROOT.rglob("*") if path.is_file()]
    package_ok = (len(files) <= 50 and sum(path.stat().st_size for path in files) <= 2_000_000
                  and all(path.stat().st_size <= 500_000 for path in files)
                  and not any(path.is_symlink() for path in ROOT.rglob("*")))
    CHECKS.append({"name": "package_limits", "passed": package_ok})
    return package_ok and all(check["passed"] for check in CHECKS)


if __name__ == "__main__":
    passed = False
    try:
        passed = main()
    except Exception as error:
        CHECKS.append({"name": "unhandled_failure", "passed": False, "message": str(error)})
    report = {"scope": "Offline synthetic development self-check; no model or network calls.",
              "source_sha256": source_digest(), "passed": passed, "checks": CHECKS}
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"passed": passed, "checks": len(CHECKS)}, ensure_ascii=False))
    raise SystemExit(0 if passed else 1)
