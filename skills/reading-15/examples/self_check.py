"""One-command offline acceptance check for reading-15."""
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
    CHECKS.append({"name": "unit_test_count", "passed": bool(match and int(match.group(1)) >= 17),
                   "minimum": 17, "observed": int(match.group(1)) if match else None})
    run("innovation_ablation", ["examples/ablation.py"])
    ablation = json.loads((ROOT / "examples/ablation-report.json").read_text(encoding="utf-8"))
    metrics = ablation["metrics"]
    CHECKS.append({"name": "ablation_metrics", "passed":
                   metrics["current_direction_issues_flagged"] == 2 and
                   metrics["current_cross_paper_sample_merges"] == 0 and
                   metrics["current_cross_paper_material_merges"] == 0 and
                   metrics["current_generic_method_merges"] == 1})
    with tempfile.TemporaryDirectory() as tmp:
        work, output = Path(tmp) / "work", Path(tmp) / "output"
        fixture = ROOT / "examples/fixture"
        corpus, alignment = work / "corpus.json", work / "alignment.json"
        graph = output / "graph.json"
        run("load_corpus", ["scripts/load_corpus.py", "--input-dir", fixture / "input", "--out", corpus])
        run("align_entities", ["scripts/align_entities.py", "--entities", fixture / "entities.txt",
                               "--out", alignment])
        run("build_graph", ["scripts/build_graph.py", "--corpus", corpus,
                            "--entities", fixture / "entities.txt", "--relations", fixture / "relations.txt",
                            "--alignment", alignment, "--decisions", fixture / "decisions.txt", "--out", graph])
        run("verify_graph", ["scripts/verify_graph.py", "--graph", graph, "--corpus", corpus,
                             "--alignment", alignment, "--out", output / "verification.json"])
        for name, option, value in (("entity", "--entity", "XRD"),
                                    ("relation", "--relation", "applies_to"),
                                    ("source", "--source", "S2")):
            run(f"query_{name}", ["scripts/query_graph.py", "--graph", graph, option, value,
                                  "--out", output / "queries" / f"{name}.json"])
        case = fixture / "case.json"
        assemble_command = ["scripts/assemble_result.py", "--case", case, "--output-dir", output,
                            "--corpus", corpus, "--alignment", alignment]
        run("assemble_result", assemble_command)
        run("dynamic_contract", ["scripts/case_contract.py", case, output / "result.json"])
        data = json.loads((output / "result.json").read_text(encoding="utf-8"))
        graph_data = json.loads(graph.read_text(encoding="utf-8"))
        CHECKS.append({"name": "end_to_end_content", "passed":
                       data["status"] == "success" and len(graph_data["nodes"]) == 3 and
                       len(graph_data["edges"]) == 2 and len(data["queries"]) == 3})

        query_path = output / "queries/entity.json"
        original_query = json.loads(query_path.read_text(encoding="utf-8"))
        query = dict(original_query)
        query["graph_sha256"] = "stale"
        query_path.write_text(json.dumps(query), encoding="utf-8")
        run("stale_query_assembly", assemble_command)
        stale = json.loads((output / "result.json").read_text(encoding="utf-8"))
        CHECKS.append({"name": "stale_query_partial", "passed":
                       stale["status"] == "partial" and len(stale["queries"]) == 2})

        # Keep selector, status and graph hash intact: only a nested result value
        # is forged. Full-payload replay must still reject the query.
        query = json.loads(json.dumps(original_query))
        query["matched_nodes"] = []
        query_path.write_text(json.dumps(query), encoding="utf-8")
        run("forged_query_payload_assembly", assemble_command)
        forged_query = json.loads((output / "result.json").read_text(encoding="utf-8"))
        CHECKS.append({"name": "forged_query_payload_partial", "passed":
                       forged_query["status"] == "partial" and len(forged_query["queries"]) == 2 and
                       forged_query["verification"]["status"] == "pass"})
        query_path.write_text(json.dumps(original_query), encoding="utf-8")

        # A syntactically plausible saved report cannot substitute for the fresh
        # report computed from graph + corpus + alignment.
        verification_path = output / "verification.json"
        saved_verification = json.loads(verification_path.read_text(encoding="utf-8"))
        forged_verification = dict(saved_verification)
        forged_verification["warnings"] = ["W0 forged verification metadata"]
        verification_path.write_text(json.dumps(forged_verification), encoding="utf-8")
        run("forged_verification_assembly", assemble_command)
        forged_report = json.loads((output / "result.json").read_text(encoding="utf-8"))
        CHECKS.append({"name": "forged_verification_partial", "passed":
                       forged_report["status"] == "partial" and len(forged_report["queries"]) == 3 and
                       forged_report["verification"]["status"] == "pass" and
                       forged_report["verification"]["warnings"] == saved_verification["warnings"]})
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
