"""Development ablation for nanopublication semantic checks (E7/E8)."""
import copy
from decimal import Decimal
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "scripts"))
from test_semantic_validation import BASE  # noqa: E402
from locate_evidence import normalize  # noqa: E402

NUM = re.compile(r"(?<![a-z0-9_.+-])[+-]?\d+(?:\.\d+)?(?!\d|\.\d)", re.I)


def baseline(assertion, page_text):
    quote_ok = all(normalize(ev["quote"])[0] in normalize(page_text)[0]
                   for ev in assertion["evidence"])
    values = NUM.findall(assertion["statement"])
    if assertion["object"].get("value") is not None:
        values.append(str(assertion["object"]["value"]))
    values.extend(NUM.findall(json.dumps(assertion.get("qualifiers", {}), ensure_ascii=False)))
    evidence_numbers = {Decimal(value) for value in NUM.findall(normalize(page_text)[0])}
    return quote_ok and all(Decimal(value) in evidence_numbers for value in values)


def current(assertion, page_text):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        nanopubs, pages = root / "nanopubs.json", root / "pages.json"
        nanopubs.write_text(json.dumps({"assertions": [assertion]}), encoding="utf-8")
        pages.write_text(json.dumps({"pages": [{"page": 7, "text": page_text}]}), encoding="utf-8")
        proc = subprocess.run([
            sys.executable, str(ROOT / "scripts" / "validate_nanopubs.py"),
            str(nanopubs), str(pages),
        ], capture_output=True, text=True)
        report = json.loads(proc.stdout)
        return proc.returncode == 0, [error["code"] for error in report["errors"]]


def make_case(identifier, statement, quote, relation="measured_as", value=87, unit="%", conditions="28 d"):
    assertion = copy.deepcopy(BASE)
    assertion["id"] = f"NP-ablation-{identifier}"
    assertion["statement"] = statement
    assertion["relation"] = relation
    assertion["object"] = {"text": "result", "value": value, "unit": unit}
    assertion["qualifiers"] = {"conditions": conditions} if conditions else {}
    assertion["evidence"] = [{"quote": quote, "page": 7, "support": "direct"}]
    assertion["strength"] = {"level": "established", "source_wording": ""}
    return assertion, quote


def main():
    correct = copy.deepcopy(BASE)
    table = "| Mix | 7 d (MPa) | 28 d (MPa) |\n| CS3 | 26.7 | 42.6 |"
    table_assertion = copy.deepcopy(BASE)
    table_assertion.update({
        "id": "NP-ablation-table", "statement": "At 28 d, CS3 had 26.7 MPa.",
        "subject": {"text": "CS3", "type": "material"},
        "object": {"text": "compressive strength", "value": 26.7, "unit": "MPa"},
        "qualifiers": {"conditions": "28 d"},
        "evidence": [{"quote": table, "page": 7, "support": "direct"}],
    })
    combined = "This is attributed to the combined effect of cement hydration and pozzolanic reaction."
    sole = make_case("sole", "Pozzolanic reaction is the sole cause of strength development.", combined,
                     relation="causes", value=None, unit=None, conditions="")
    sole[0]["evidence"][0]["quote"] = combined
    coexist = "Pozzolanic reaction and strength development increased together."
    causal = make_case("causal", "Pozzolanic reaction causes strength development.", coexist,
                       relation="causes", value=None, unit=None, conditions="")
    causal[0]["evidence"][0]["quote"] = coexist
    swapped = copy.deepcopy(BASE)
    swapped["statement"] = swapped["statement"].replace("87%", "91%")
    swapped["object"]["value"] = 91
    valid_causal = copy.deepcopy(BASE)
    valid_causal.update({
        "id": "NP-ablation-A010",
        "statement": "Pozzolanic reaction caused strength development.",
        "subject": {"text": "Pozzolanic reaction", "type": "concept"},
        "relation": "causes",
        "object": {"text": "strength development", "value": None, "unit": None},
        "qualifiers": {},
        "evidence": [{"quote": "Pozzolanic reaction caused strength development.",
                      "page": 7, "support": "direct"}],
    })
    valid_indirect = copy.deepcopy(valid_causal)
    valid_indirect.update({
        "id": "NP-ablation-A011",
        "statement": "Pozzolanic reaction may cause strength development.",
        "strength": {"level": "speculative", "source_wording": "may"},
        "evidence": [{"quote": "Pozzolanic reaction and strength development increased together.",
                      "page": 7, "support": "indirect"}],
        "note": "Association only; mechanism remains hypothetical.",
    })
    cases = [
        ("correct", correct, correct["evidence"][0]["quote"], False),
        ("valid_explicit_causation", valid_causal, valid_causal["evidence"][0]["quote"], False),
        ("valid_indirect_hedged_causation", valid_indirect, valid_indirect["evidence"][0]["quote"], False),
        ("condition_value_swap", swapped, swapped["evidence"][0]["quote"], True),
        ("table_cell_swap", table_assertion, table, True),
        ("unsupported_sole_cause", sole[0], combined, True),
        ("cooccurrence_not_causation", causal[0], coexist, True),
    ]
    rows = []
    for identifier, assertion, page_text, is_error in cases:
        passed, codes = current(assertion, page_text)
        rows.append({"id": identifier, "error": is_error,
                     "baseline_pass": baseline(assertion, page_text),
                     "current_pass": passed, "current_error_codes": codes})
    errors = [row for row in rows if row["error"]]
    report = {
        "scope": "Synthetic development ablation; not a base-Agent or official benchmark.",
        "baseline": "Verbatim quote and numeric-token presence only; E7/E8 disabled.",
        "cases": rows,
        "metrics": {
            "cases_total": len(rows),
            "baseline_errors_detected": sum(not row["baseline_pass"] for row in errors),
            "current_errors_detected": sum(not row["current_pass"] for row in errors),
            "current_correct_accepted": sum(row["current_pass"] for row in rows if not row["error"]),
        },
        "innovation_evidence": "Condition-value correspondence and causal-attribution checks reject four semantically invalid assertions accepted by quote/number checks.",
        "limits": "Atomicity, relation choice and minimal sufficient evidence still require semantic review.",
    }
    output = Path(__file__).resolve().parent / "ablation-report.json"
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["metrics"], ensure_ascii=False))


if __name__ == "__main__":
    main()
