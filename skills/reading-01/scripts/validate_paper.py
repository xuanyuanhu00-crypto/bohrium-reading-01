"""Validate a literature-parsing paper.json against its schema and source links."""

import argparse
from datetime import datetime
from functools import cache
import json
from pathlib import Path
import sys

from jsonschema import Draft202012Validator


SCHEMA_PATH = Path(__file__).resolve().parents[1] / "references" / "paper.schema.json"


@cache
def schema_validator():
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def check_timestamp(value, field):
    try:
        timestamp = datetime.fromisoformat(value)
        if "T" in value and timestamp.utcoffset() is not None:
            return timestamp
    except ValueError:
        pass
    raise ValueError(f"{field}: expected a timestamp with time zone")


def check_locator(locator, document, field):
    page_count = document["file"].get("page_count")
    if page_count is None or not 1 <= locator["page_index"] <= page_count:
        raise ValueError(f"{field}.page_index: outside the available physical pages")
    if "bbox" in locator:
        left, top, right, bottom = locator["bbox"]
        if not (0 <= left <= right <= 1 and 0 <= top <= bottom <= 1):
            raise ValueError(f"{field}.bbox: coordinates must be ordered and within [0, 1]")


def check_evidence_ids(ids, evidence, field):
    for evidence_id in ids:
        if evidence_id not in evidence:
            raise ValueError(f"{field}: unknown evidence ID {evidence_id}")


def validate_bundle(bundle):
    """Raise ValueError if the data or a source reference is invalid."""
    error = next(schema_validator().iter_errors(bundle), None)
    if error:
        raise ValueError(f"{error.json_path}: {error.message}")

    run = bundle["run"]
    started = check_timestamp(run["started_at"], "run.started_at")
    if "finished_at" in run and check_timestamp(run["finished_at"], "run.finished_at") < started:
        raise ValueError("run.finished_at: earlier than run.started_at")
    if bundle["bundle_id"] in run["parent_bundle_ids"]:
        raise ValueError("run.parent_bundle_ids: cannot reference the current bundle")

    document = next(iter(bundle["documents"]), None)
    document_id = document["document_id"] if document else None
    evidence = {}
    for index, record in enumerate(bundle["evidence"]):
        field = f"evidence[{index}]"
        if record["document_id"] != document_id:
            raise ValueError(f"{field}.document_id: unknown document")
        if record["created_by_run_id"] != run["run_id"]:
            raise ValueError(f"{field}.created_by_run_id: expected current run")
        evidence_id = record["evidence_id"]
        if evidence_id in evidence:
            raise ValueError(f"{field}.evidence_id: duplicate ID")
        evidence[evidence_id] = record
        check_locator(record["locator"], document, f"{field}.locator")

    if document:
        metadata = document["metadata"]
        for name, source in metadata.get("field_sources", {}).items():
            field = f"documents[0].metadata.field_sources.{name}"
            if name not in metadata:
                raise ValueError(f"{field}: referenced metadata is missing")
            if "locator" in source:
                check_locator(source["locator"], document, f"{field}.locator")
        for index, observation in enumerate(metadata.get("doi", {}).get("observations", [])):
            field = f"documents[0].metadata.doi.observations[{index}]"
            if "locator" in observation:
                check_locator(observation["locator"], document, f"{field}.locator")
            if "checked_at" in observation:
                check_timestamp(observation["checked_at"], f"{field}.checked_at")
        for index, block in enumerate(document.get("blocks", [])):
            field = f"documents[0].blocks[{index}]"
            check_evidence_ids(block["evidence_ids"], evidence, f"{field}.evidence_ids")
            if "table" in block:
                table = block["table"]
                positions = set()
                cell_pages = set()
                for offset, cell in enumerate(table["cells"]):
                    cell_field = f"{field}.table.cells[{offset}]"
                    row, col = cell["row_index"], cell["column_index"]
                    if row > table["row_count"] or col > table["column_count"] or (row, col) in positions:
                        raise ValueError(f"{cell_field}: duplicate or out-of-range cell position")
                    positions.add((row, col))
                    check_evidence_ids(cell["evidence_ids"], evidence, f"{cell_field}.evidence_ids")
                    cell_pages.update(evidence[evidence_id]["locator"]["page_index"]
                                      for evidence_id in cell["evidence_ids"])
                page_span = table.get("page_span")
                if page_span:
                    if (list(page_span) != sorted(page_span) or
                            any(b - a != 1 for a, b in zip(page_span, page_span[1:]))):
                        raise ValueError(f"{field}.table.page_span: expected ordered consecutive physical pages")
                    if not table.get("reconstructed") or not cell_pages <= set(page_span):
                        raise ValueError(f"{field}.table: cross-page cells require reconstruction and matching page_span")
                elif table.get("reconstructed"):
                    raise ValueError(f"{field}.table: reconstructed table requires page_span")

    for index, artifact in enumerate(bundle["artifacts"]):
        field = f"artifacts[{index}]"
        if artifact["created_by_run_id"] != run["run_id"]:
            raise ValueError(f"{field}.created_by_run_id: expected current run")
        check_evidence_ids(artifact["evidence_ids"], evidence, f"{field}.evidence_ids")

    severities = set()
    for index, issue in enumerate(bundle["issues"]):
        field = f"issues[{index}]"
        severities.add(issue["severity"])
        if "document_id" in issue and issue["document_id"] != document_id:
            raise ValueError(f"{field}.document_id: unknown document")
        if "evidence_id" in issue:
            check_evidence_ids([issue["evidence_id"]], evidence, f"{field}.evidence_id")
        if "locator" in issue:
            if not document:
                raise ValueError(f"{field}.locator: no source document")
            check_locator(issue["locator"], document, f"{field}.locator")

    status = run["status"]
    if status == "failed" and (evidence or not severities.intersection({"warning", "error"})):
        raise ValueError("run.status: failed requires diagnostics and no usable evidence")
    if status != "failed" and not evidence:
        raise ValueError("run.status: an available result requires evidence")
    if status == "partial" and not severities.intersection({"warning", "error"}):
        raise ValueError("run.status: partial requires a warning or error diagnostic")
    if status == "succeeded" and "error" in severities:
        raise ValueError("run.status: succeeded cannot contain an error diagnostic")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paper_json", type=Path)
    args = parser.parse_args()
    try:
        validate_bundle(json.loads(args.paper_json.read_text(encoding="utf-8")))
    except (ValueError, OSError) as error:
        print(f"Invalid bundle: {error}", file=sys.stderr)
        return 1
    print("Valid literature-parsing bundle")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
