"""Build a labeled synthetic 20-assertion example set; no scientific data.

Run from the Skill root:
    python examples/build_assertion_set.py
    python scripts/validate_nanopubs.py examples/assertion-set-20.json \
        examples/assertion-pages.json examples/assertion-set-20.report.json
"""
import json
from pathlib import Path


# statement, subject text/type, relation, object text/value/unit, quote,
# qualifiers, strength level/source wording, support
ROWS = [
    ("Sample A reached 42.6 MPa at 28 d.", "Sample A", "material", "measured_as", "compressive strength", 42.6, "MPa", "Sample A reached 42.6 MPa at 28 d.", {"conditions": "28 d"}, "established", "reached", "direct"),
    ("Sample B reached 45.0 MPa at 28 d.", "Sample B", "material", "measured_as", "compressive strength", 45.0, "MPa", "Sample B reached 45.0 MPa at 28 d.", {"conditions": "28 d"}, "established", "reached", "direct"),
    ("The device operated at 2.0 V.", "device", "device", "measured_as", "operating voltage", 2.0, "V", "The device operated at 2.0 V.", {}, "established", "operated", "direct"),
    ("The device current was 5 mA.", "device", "device", "measured_as", "current", 5, "mA", "The device current was 5 mA.", {}, "established", "was", "direct"),
    ("The reaction temperature was 25 °C.", "reaction temperature", "metric", "measured_as", "temperature", 25, "°C", "The reaction temperature was 25 °C.", {}, "established", "was", "direct"),
    ("The reaction lasted 24 h.", "reaction", "concept", "other", "duration", 24, "h", "The reaction lasted 24 h.", {}, "established", "lasted", "direct"),
    ("Method A outperforms Method B under identical conditions.", "Method A", "method", "outperforms", "Method B", None, None, "Method A outperforms Method B under identical conditions.", {"conditions": "identical conditions"}, "established", "outperforms", "direct"),
    ("Coating C inhibits dendrite growth.", "Coating C", "material", "inhibits", "dendrite growth", None, None, "Coating C inhibits dendrite growth.", {}, "established", "inhibits", "direct"),
    ("Additive D enables fast ion transport.", "Additive D", "material", "enables", "fast ion transport", None, None, "Additive D enables fast ion transport.", {}, "established", "enables", "direct"),
    ("Synthesis E requires an inert atmosphere.", "Synthesis E", "method", "requires", "an inert atmosphere", None, None, "Synthesis E requires an inert atmosphere.", {}, "established", "requires", "direct"),
    ("Defect density correlates with catalytic activity.", "defect density", "metric", "correlates_with", "catalytic activity", None, None, "Defect density correlates with catalytic activity.", {}, "established", "correlates", "direct"),
    ("MXene F is a two-dimensional material.", "MXene F", "material", "is_a", "two-dimensional material", None, None, "MXene F is a two-dimensional material.", {}, "established", "is", "direct"),
    ("The carbon layer is part of composite G.", "carbon layer", "material", "part_of", "composite G", None, None, "The carbon layer is part of composite G.", {}, "established", "is part of", "direct"),
    ("Catalyst H exhibits high conductivity.", "Catalyst H", "material", "has_property", "high conductivity", None, None, "Catalyst H exhibits high conductivity.", {}, "established", "exhibits", "direct"),
    ("Doped sample I has higher activity than pristine sample I.", "doped sample I", "material", "improves_over", "pristine sample I", None, None, "Doped sample I has higher activity than pristine sample I.", {}, "established", "higher", "direct"),
    ("Oxygen vacancies lead to band narrowing in material J.", "oxygen vacancies", "concept", "causes", "band narrowing in material J", None, None, "Oxygen vacancies lead to band narrowing in material J.", {"population_or_scope": "material J"}, "established", "lead to", "direct"),
    ("At 28 d, the test mortar reached 87% of the control strength.", "test mortar", "material", "measured_as", "relative strength", 87, "%", "The relative strengths at 28 d and 90 d are 87% and 91%, respectively.", {"conditions": "28 d"}, "established", "are", "direct"),
    ("At 28 d, CS3 had a compressive strength of 42.6 MPa.", "CS3", "material", "measured_as", "compressive strength", 42.6, "MPa", "| Mix | 7 d (MPa) | 28 d (MPa) |\n| CS3 | 26.7 | 42.6 |", {"conditions": "28 d"}, "established", "", "direct"),
    ("The results suggest that coating K may reduce polarization.", "coating K", "material", "inhibits", "polarization", None, None, "The results suggest that coating K may reduce polarization.", {}, "suggestive", "suggest", "direct"),
    ("Pozzolanic reaction may contribute to strength development.", "pozzolanic reaction", "concept", "causes", "strength development", None, None, "Pozzolanic reaction and strength development increased together.", {}, "speculative", "", "indirect"),
]


def main():
    root = Path(__file__).resolve().parent
    pages = []
    for page in (1, 2):
        quotes = [row[7] for row in ROWS[(page - 1) * 10:page * 10]]
        pages.append({"page": page, "text": "\n".join(quotes) + "\n"})
    assertions = []
    for index, row in enumerate(ROWS, 1):
        (statement, subject, subject_type, relation, object_text, value, unit,
         quote, qualifiers, level, wording, support) = row
        page = 1 if index <= 10 else 2
        text = pages[page - 1]["text"]
        start = text.index(quote)
        evidence = {
            "quote": quote, "page": page, "section": "Synthetic examples",
            "locator": {"start": start, "end": start + len(quote)},
            "support": support,
        }
        if support == "indirect":
            evidence["note"] = "Inference from co-occurrence only; the synthetic source does not directly state causation."
        assertions.append({
            "id": f"NP-synthetic20-A{index:03d}",
            "statement": statement,
            "statement_lang": "en",
            "subject": {"text": subject, "type": subject_type},
            "relation": relation,
            "object": {"text": object_text, "value": value, "unit": unit},
            "qualifiers": qualifiers,
            "strength": {"level": level, "source_wording": wording},
            "evidence": [evidence],
            "provenance": {
                "paper_title": "Synthetic assertion fixtures (not scientific data)",
                "authors": ["Skill fixture generator"],
                "year": None, "journal": None, "doi": None, "version": "unknown",
                "source_file": "assertion-pages.json",
                "extraction": {"extractor": "synthetic_fixture", "n_pages": 2},
            },
            "confidence": {
                "level": "low" if support == "indirect" else "high",
                "basis": "Synthetic interface fixture; not evidence about the physical world.",
            },
            "flags": ["synthetic_fixture"],
        })
    (root / "assertion-pages.json").write_text(json.dumps({"pages": pages}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (root / "assertion-set-20.json").write_text(json.dumps({
        "run_status": "success",
        "status_reason": "Synthetic interface fixture only; no scientific claim is made.",
        "assertions": assertions,
        "uncertainty": [],
        "not_reported": [],
        "change_records": [{"field": "fixture", "from": "embedded synthetic rows", "to": "20 assertions", "reason": "Reproducible example generation"}],
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {len(assertions)} labeled synthetic assertions across {len(pages)} pages")


if __name__ == "__main__":
    main()
