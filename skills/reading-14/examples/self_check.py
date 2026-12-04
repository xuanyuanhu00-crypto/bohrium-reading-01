"""One-command offline acceptance check for reading-14."""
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
    CHECKS.append({"name": "dependencies", "passed": True, "runtime": "standard library"})
    tests = run("unit_tests", ["-m", "unittest", "discover", "-s", "tests"])
    match = re.search(r"Ran (\d+) tests?", tests.stderr)
    CHECKS.append({"name": "unit_test_count", "passed": bool(match and int(match.group(1)) >= 13),
                   "minimum": 13, "observed": int(match.group(1)) if match else None})
    run("innovation_ablation", ["examples/ablation.py"])
    ablation = json.loads((ROOT / "examples/ablation-report.json").read_text(encoding="utf-8"))
    CHECKS.append({"name": "ablation_metrics", "passed":
                   ablation["metrics"]["current_errors_detected"] == 4 and
                   ablation["metrics"]["current_correct_accepted"] == 3})
    run("build_twenty_assertions", ["examples/build_assertion_set.py"])
    assertions = ROOT / "examples/assertion-set-20.json"
    pages = ROOT / "examples/assertion-pages.json"
    report_path = ROOT / "examples/assertion-set-20.report.json"
    run("validate_twenty_assertions", ["scripts/validate_nanopubs.py", assertions, pages, report_path])
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        result = work / "result.json"
        case = ROOT / "examples/assertion-case.json"
        run("assemble_result", ["scripts/assemble_result.py", case, assertions, report_path, result,
                                "--pages", pages])
        run("dynamic_contract", ["scripts/case_contract.py", case, result])
        data = json.loads(result.read_text(encoding="utf-8"))
        CHECKS.append({"name": "end_to_end_content", "passed":
                       data["status"] == "success" and len(data["assertions"]) == 20 and
                       data["verification"]["n_errors"] == 0})
        changed = json.loads(assertions.read_text(encoding="utf-8"))
        target = next(item for item in changed["assertions"]
                      if item["object"].get("value") is not None)
        target["statement"] += " Deliberately unsupported value 999."
        target["object"]["value"] = 999
        invalid = work / "invalid.json"
        invalid.write_text(json.dumps(changed), encoding="utf-8")
        invalid_report = work / "invalid-report.json"
        run("semantic_error_rejected", ["scripts/validate_nanopubs.py", invalid, pages,
                                        invalid_report], expected=1)
        actual_invalid = json.loads(invalid_report.read_text(encoding="utf-8"))
        forged_report = work / "forged-report.json"
        forged_report.write_text(json.dumps({
            **actual_invalid, "passed": True, "n_errors": 0,
            "n_warnings": 0, "errors": [], "warnings": [],
        }), encoding="utf-8")
        forged_result = work / "forged-result.json"
        run("assemble_with_forged_report", ["scripts/assemble_result.py", case, invalid,
                                            forged_report, forged_result, "--pages", pages])
        forged_data = json.loads(forged_result.read_text(encoding="utf-8"))
        CHECKS.append({"name": "assembly_reruns_current_inputs", "passed":
                       forged_data["status"] == "partial" and
                       forged_data["verification"]["passed"] is False and
                       forged_data["verification"]["n_errors"] == actual_invalid["n_errors"] and
                       forged_data["verification"]["details"]["errors"] == actual_invalid["errors"] and
                       forged_data["verification"]["report_matches_current"] is False})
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
