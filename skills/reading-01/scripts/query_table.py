"""Find a table cell by its row label and column header, with original PDF evidence."""

import argparse
import json
from pathlib import Path
import unicodedata

from case_contract import load
from validate_paper import validate_bundle


def label(text):
    # Join wrapped text while preserving unit case, signs and superscripts.
    return " ".join(unicodedata.normalize("NFC", text).split())


def audit_sources(pages, sources):
    """Replay table evidence on the original PDF using normalized page boxes."""
    indexed = {}
    for source in sources:
        page_number = source["page"]
        if not 1 <= page_number <= len(pages):
            return "evidence page is outside the PDF"
        page = pages[page_number - 1]
        left, top, right, bottom = page.bbox
        x0, y0, x1, y1 = source["bbox"]
        if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
            return "invalid normalized evidence box"
        box = (left + x0 * (right - left), top + y0 * (bottom - top),
               left + x1 * (right - left), top + y1 * (bottom - top))
        actual = page.crop(box).extract_text(x_tolerance=2, y_tolerance=3) or ""
        if label(actual) != label(source["quote"]):
            return f"original PDF does not match the {source['note']} quote"
        indexed[source["note"]] = source

    row, header, value = (indexed[role] for role in ("row_label", "column_header", "value"))
    if row["page"] != value["page"] or not overlap(row["bbox"], value["bbox"], 1):
        return "value and row label do not share the same row on the PDF"
    if header["page"] == value["page"] and (
        not overlap(header["bbox"], value["bbox"], 0) or header["bbox"][3] > value["bbox"][1] + 1e-6
    ):
        return "value is outside the column identified by the PDF header"
    return None


def overlap(left, right, axis):
    return min(left[axis + 2], right[axis + 2]) > max(left[axis], right[axis])


def cell_source(cell, role, evidence, page=None):
    for key in cell["evidence_ids"]:
        entry = evidence[key]
        locator = entry["locator"]
        excerpt = entry.get("excerpt", {}).get("text", "")
        if page is not None and locator["page_index"] != page:
            continue
        if "bbox" in locator and label(excerpt) == label(cell["text"]) and label(excerpt):
            return {"page": locator["page_index"], "bbox": locator["bbox"],
                    "quote": excerpt, "block_id": key, "note": role}
    return None


def parent_header(cells, row, leaf, evidence):
    child = cell_source(leaf, "column_header", evidence)
    if child is None:
        return None
    x0, top, x1, _ = child["bbox"]
    candidates = []
    for (r, _), cell in cells.items():
        if r != row:
            continue
        parent = cell_source(cell, "parent_header", evidence, child["page"])
        if parent is None:
            continue
        left, _, right, bottom = parent["bbox"]
        if left - 1e-6 <= x0 < x1 <= right + 1e-6 and bottom <= top + 1e-6:
            candidates.append(parent)
    return candidates[0] if len(candidates) == 1 else None


def lookup(bundle, *, row=None, column=None, table_number=None, page=None,
           header_row=1, row_key_column=1, parent_headers=None):
    parent_headers = parent_headers or {}
    evidence = {entry["evidence_id"]: entry for entry in bundle["evidence"]}
    tables, matches = [], []
    for document in bundle["documents"]:
        for block in document["blocks"]:
            if block["role"] != "table" or "table" not in block:
                continue
            table = block["table"]
            number = table.get("table_number", "")
            if table_number is not None and label(number).casefold() != label(table_number).casefold():
                continue
            table_pages = table.get("page_span") or sorted({
                evidence[key]["locator"]["page_index"] for key in block["evidence_ids"]
            })
            if page is not None and page not in table_pages:
                continue
            cells = {(cell["row_index"], cell["column_index"]): cell for cell in table["cells"]}
            rows = {r: cell for (r, c), cell in cells.items() if r > header_row and c == row_key_column}
            columns = {c: cell for (r, c), cell in cells.items() if r == header_row and c != row_key_column}
            description = {"table_number": number or None, "pages": table_pages,
                           "table_evidence_id": block["evidence_ids"][0]}
            if row is None:
                description.update(rows=[label(cell["text"]) for cell in rows.values()],
                                   columns=[label(cell["text"]) for cell in columns.values()])
                if header_row > 1:
                    description["column_paths"] = [
                        {"column_index": c, "leaf": label(cell["text"]),
                         "parents": {r: label(parent["quote"]) for r in range(1, header_row)
                                     if (parent := parent_header(cells, r, cell, evidence)) is not None}}
                        for c, cell in columns.items()
                    ]
                tables.append(description)
                continue
            for r, row_cell in rows.items():
                if label(row_cell["text"]) != label(row):
                    continue
                for c, header_cell in columns.items():
                    if label(header_cell["text"]) != label(column):
                        continue
                    parents = [parent_header(cells, level, header_cell, evidence) for level in parent_headers]
                    if any(source is None or label(source["quote"]) != label(expected)
                           for source, expected in zip(parents, parent_headers.values())):
                        continue
                    value_cell = cells.get((r, c))
                    if value_cell is None:
                        continue
                    value_pages = {evidence[key]["locator"]["page_index"] for key in value_cell["evidence_ids"]}
                    if page is None or page in value_pages:
                        matches.append((description | {"row_index": r, "column_index": c,
                                                       "value_pages": sorted(value_pages)},
                                        row_cell, header_cell, value_cell, parents))
    if row is None:
        return {"status": "listed", "tables": tables}
    if not matches:
        return {"status": "missing", "sources": []}
    if len(matches) > 1:
        return {"status": "ambiguous", "candidates": [match[0] for match in matches], "sources": []}

    location, row_cell, header_cell, value_cell, sources = matches[0]
    if not label(value_cell["text"]):
        return {"status": "empty_cell", **location, "sources": []}
    for role, cell in (("row_label", row_cell), ("column_header", header_cell), ("value", value_cell)):
        source = cell_source(cell, role, evidence, page if role == "value" else None)
        if source is None:
            return {"status": "needs_review", **location, "missing_evidence": role, "sources": []}
        sources.append(source)
    return {"status": "found", **location, "value": value_cell["text"], "sources": sources}


def positive_int(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return number


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--list", action="store_true", help="list table numbers, rows and headers")
    mode.add_argument("--row", help="exact row label")
    parser.add_argument("--column", help="exact column header")
    parser.add_argument("--table-number", help="table identifier as printed, for example 4")
    parser.add_argument("--page", type=positive_int, help="physical page of the requested cell")
    parser.add_argument("--header-row", type=positive_int, default=1)
    parser.add_argument("--parent-header", action="append", default=[], metavar="ROW=LABEL",
                        help="require this higher-level column label; may be repeated")
    parser.add_argument("--row-key-column", type=positive_int, default=1)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if (args.list and args.column is not None) or (not args.list and not (label(args.row) and label(args.column or ""))):
        parser.error("use --list or provide both a nonempty --row and --column")
    parents = {}
    for requirement in args.parent_header:
        level, separator, text = requirement.partition("=")
        if (args.list or not separator or not level.isascii() or not level.isdecimal()
                or not 1 <= int(level) < args.header_row or int(level) in parents or not label(text)):
            parser.error("--parent-header needs a unique row above --header-row and a nonempty label")
        parents[int(level)] = text
    if args.out and args.out.resolve() == args.bundle.resolve():
        parser.error("--out must differ from --bundle")
    try:
        bundle = load(args.bundle)
        validate_bundle(bundle)
        result = lookup(bundle, row=args.row, column=args.column, table_number=args.table_number,
                        page=args.page, header_row=args.header_row, row_key_column=args.row_key_column,
                        parent_headers=parents)
        payload = json.dumps(result, ensure_ascii=False, indent=2)
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(payload + "\n", encoding="utf-8")
        else:
            print(payload)
    except (OSError, ValueError) as error:
        parser.exit(2, f"Could not query paper bundle: {error}\n")
    return 0 if result["status"] in {"listed", "found"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
