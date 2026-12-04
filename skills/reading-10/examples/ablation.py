"""Development ablation for structured-note evidence semantics."""
import copy
import json
from pathlib import Path
import sys

from jsonschema import Draft202012Validator


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "scripts"))
from test_note_semantics import valid_bundle  # noqa: E402
import validate_note  # noqa: E402


SCHEMA = json.loads((ROOT / "references" / "paper-note.schema.json").read_text(encoding="utf-8"))


def baseline(bundle):
    return next(Draft202012Validator(SCHEMA).iter_errors(bundle), None) is None


def current(bundle):
    try:
        validate_note.validate_note(bundle)
        return True, ""
    except (ValueError, KeyError, TypeError) as error:
        return False, str(error)


def main():
    numeric = valid_bundle()
    numeric["claims"][0]["statement"] = "At 28 d, the test mortar reached 45.0 MPa."
    attribution = valid_bundle()
    attribution["claims"][0].update({
        "statement": "The strength gain is attributed to pozzolanic reaction.",
        "context": {},
        "evidence_links": [{"evidence_id": "ev-interp", "relation": "support"}],
    })
    missing_excerpt = valid_bundle()
    del missing_excerpt["evidence"][0]["excerpt"]
    bad_absence = valid_bundle()
    bad_absence["not_reported"][0]["document_ids"] = ["doc-unknown"]
    valid_attribution = valid_bundle()
    valid_attribution["claims"][0].update({
        "statement": "The authors attribute the strength gain to pozzolanic reaction.",
        "epistemic_kind": "author_interpretation",
        "context": {},
        "evidence_links": [{"evidence_id": "ev-interp", "relation": "support"}],
    })
    cases = [
        ("valid", valid_bundle(), False),
        ("valid_author_interpretation", valid_attribution, False),
        ("unsupported_numeric_value", numeric, True),
        ("attribution_as_observation", attribution, True),
        ("missing_verbatim_excerpt", missing_excerpt, True),
        ("not_reported_unknown_document", bad_absence, True),
    ]
    rows = []
    for identifier, bundle, is_error in cases:
        passed, reason = current(copy.deepcopy(bundle))
        rows.append({"id": identifier, "error": is_error,
                     "baseline_pass": baseline(bundle), "current_pass": passed,
                     "current_reason": reason})
    errors = [row for row in rows if row["error"]]
    report = {
        "scope": "Synthetic development ablation; not a base-Agent or official benchmark.",
        "baseline": "JSON Schema validation only; cross-record and evidence semantics disabled.",
        "cases": rows,
        "metrics": {
            "cases_total": len(rows),
            "baseline_errors_detected": sum(not row["baseline_pass"] for row in errors),
            "current_errors_detected": sum(not row["current_pass"] for row in errors),
            "current_correct_accepted": sum(row["current_pass"] for row in rows if not row["error"]),
        },
        "innovation_evidence": "Evidence excerpts, numeric conditions, epistemic attribution and not-reported provenance add four detectable failure classes beyond Schema validity.",
        "limits": "Whether an excerpt supports the complete scientific meaning still requires source review.",
    }
    output = Path(__file__).resolve().parent / "ablation-report.json"
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["metrics"], ensure_ascii=False))


if __name__ == "__main__":
    main()
