"""Assemble a competition result from a checked research note and case fields."""

import argparse
import json
from pathlib import Path

from case_contract import complete, load
from validate_note import validate_note

def read_object(path):
    data = load(path)
    if not isinstance(data, dict):
        raise ValueError(f"Expected a JSON object in {path}")
    return data


def assemble(case, note, supplied, *, note_dir=None, source=None):
    validate_note(note, source=source, output_directory=note_dir)
    case_id = case["case_id"]
    sources = [
        {
            "evidence_id": entry["evidence_id"],
            "document_id": entry["document_id"],
            "locator": entry["locator"],
            "quote": entry.get("excerpt", {}).get("text"),
            "claim_ids": [claim["claim_id"] for claim in note["claims"]
                          if any(link["evidence_id"] == entry["evidence_id"]
                                 for link in claim["evidence_links"])],
        }
        for entry in note["evidence"]
    ]
    status = {"succeeded": "success", "partial": "partial", "failed": "failed"}[note["run"]["status"]]
    result = {
        "case_id": case_id,
        "status": status,
        "status_reason": note["run"]["scope"],
        "sources": sources,
        "uncertainty": [*note["issues"], *supplied.get("uncertainty", [])],
        "not_reported": [*note.get("not_reported", []), *supplied.get("not_reported", [])],
        "change_records": [
            {"field": "status", "from": note["run"]["status"], "to": status,
             "reason": "Mapped note run status to case result."}
        ],
    }
    result.update({
        "documents": note["documents"],
        "sections": note["note"]["sections"],
        "claims": note["claims"],
        "evidence": note["evidence"],
        "note": note["note"],
        "limitations": note.get("limitations", []),
    })
    protected = {"documents", "sections", "claims", "evidence", "note", "sources"}
    overridden = protected & supplied.keys()
    if overridden:
        raise ValueError("supplied fields cannot override checked note content: " +
                         ", ".join(sorted(overridden)))
    values = {name: value for name, value in supplied.items() if name not in {"uncertainty", "not_reported"}}
    return complete(case, result, values)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", type=Path)
    parser.add_argument("note", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--fields", type=Path)
    parser.add_argument("--source-bundle", type=Path)
    args = parser.parse_args()
    try:
        inputs = [path for path in (args.case, args.note, args.fields, args.source_bundle) if path]
        if str(args.output.resolve()).casefold() in {str(path.resolve()).casefold() for path in inputs}:
            raise ValueError("output must differ from every input file")
        case = read_object(args.case)
        note = read_object(args.note)
        supplied = read_object(args.fields) if args.fields else {}
        source = read_object(args.source_bundle) if args.source_bundle else None
        result = assemble(case, note, supplied, note_dir=args.note.parent, source=source)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except (KeyError, TypeError, ValueError, OSError) as error:
        parser.exit(2, f"Could not assemble case result: {error}\n")


if __name__ == "__main__":
    main()
