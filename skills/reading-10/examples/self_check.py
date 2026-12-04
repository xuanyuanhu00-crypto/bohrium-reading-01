"""One-command offline acceptance check for reading-10."""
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
    available = importlib.util.find_spec("jsonschema") is not None
    CHECKS.append({"name": "dependencies", "passed": available, "jsonschema": available})
    if not available:
        raise RuntimeError("jsonschema is required")
    tests = run("unit_tests", ["-m", "unittest", "discover", "-s", "tests"])
    match = re.search(r"Ran (\d+) tests?", tests.stderr)
    CHECKS.append({"name": "unit_test_count", "passed": bool(match and int(match.group(1)) >= 12),
                   "minimum": 12, "observed": int(match.group(1)) if match else None})
    run("innovation_ablation", ["examples/ablation.py"])
    ablation = json.loads((ROOT / "examples/ablation-report.json").read_text(encoding="utf-8"))
    CHECKS.append({"name": "ablation_metrics", "passed":
                   ablation["metrics"]["current_errors_detected"] == 4 and
                   ablation["metrics"]["current_correct_accepted"] == 2})
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        note = ROOT / "examples/fixture/paper-note.json"
        case = ROOT / "examples/fixture/case.json"
        result = work / "result.json"
        run("validate_note", ["scripts/validate_note.py", note, "--check-files"])
        run("assemble_result", ["scripts/assemble_result.py", case, note, result])
        run("dynamic_contract", ["scripts/case_contract.py", case, result])
        data = json.loads(result.read_text(encoding="utf-8"))
        CHECKS.append({"name": "end_to_end_content", "passed":
                       data["status"] == "success" and len(data["claims"]) == 1 and
                       data["sources"][0]["claim_ids"] == ["C1"] and len(data["not_reported"]) == 1})
        invalid = json.loads(note.read_text(encoding="utf-8"))
        invalid["claims"][0]["statement"] = "At 28 d, the measured voltage was 45.0 V."
        invalid_path = work / "invalid.json"
        invalid_path.write_text(json.dumps(invalid), encoding="utf-8")
        run("unsupported_numeric_rejected", ["scripts/validate_note.py", invalid_path], expected=1)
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
