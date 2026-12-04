from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from query_table import lookup


def example_bundle(*, second_label="Control", second_page=1, second_value="48.9"):
    entries = ((1, 1, "Mix", 1), (1, 2, "Strength\n(MPa)", 1), (2, 1, "Blend", 1),
               (2, 2, "42.6", 1), (3, 1, second_label, second_page), (3, 2, second_value, second_page))
    cells, evidence = [], []
    for row, column, text, page in entries:
        key = f"cell-{row}-{column}"
        cells.append({"row_index": row, "column_index": column, "text": text, "evidence_ids": [key]})
        evidence.append({"evidence_id": key, "excerpt": {"text": text},
                         "locator": {"page_index": page, "bbox": [0.1, 0.1, 0.2, 0.2]}})
    evidence.append({"evidence_id": "table", "locator": {"page_index": 1}})
    block = {"role": "table", "evidence_ids": ["table"],
             "table": {"table_number": "1", "page_span": sorted({1, second_page}), "cells": cells}}
    return {"documents": [{"blocks": [block]}], "evidence": evidence}


class TableLookupTests(unittest.TestCase):
    def test_wrapped_header_has_three_sources_and_preserves_unit_case(self):
        bundle = example_bundle()
        result = lookup(bundle, row="Blend", column="Strength (MPa)", table_number="1")
        self.assertEqual(result["status"], "found")
        self.assertEqual(result["value"], "42.6")
        self.assertEqual([source["quote"] for source in result["sources"]], ["Blend", "Strength\n(MPa)", "42.6"])
        self.assertEqual(lookup(bundle, row="Blend", column="Strength (mPa)")["status"], "missing")

    def test_duplicate_label_is_ambiguous_and_page_can_identify_continuation(self):
        bundle = example_bundle(second_label="Blend", second_page=2)
        result = lookup(bundle, row="Blend", column="Strength (MPa)")
        self.assertEqual(result["status"], "ambiguous")
        self.assertNotIn("value", result)
        selected = lookup(bundle, row="Blend", column="Strength (MPa)", page=2)
        self.assertEqual(selected["value"], "48.9")
        self.assertEqual([source["page"] for source in selected["sources"]], [2, 1, 2])

    def test_empty_or_unlocated_cells_do_not_return_values(self):
        bundle = example_bundle(second_value="")
        empty = lookup(bundle, row="Control", column="Strength (MPa)")
        self.assertEqual(empty["status"], "empty_cell")
        self.assertNotIn("value", empty)
        del bundle["evidence"][3]["locator"]["bbox"]
        unsupported = lookup(bundle, row="Blend", column="Strength (MPa)")
        self.assertEqual(unsupported["status"], "needs_review")
        self.assertNotIn("value", unsupported)
