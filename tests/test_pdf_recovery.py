from pathlib import Path
from types import SimpleNamespace
import sys
import unittest


SCRIPT_DIR = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPT_DIR))
import pdf_extract
import validate_paper


def evidence(evidence_id, page, text=None):
    record = {
        "evidence_id": evidence_id, "document_id": "doc-1",
        "created_by_run_id": "run-1",
        "locator": {"kind": "pdf_page", "page_index": page},
    }
    if text is not None:
        record["excerpt"] = {"text": text, "method": "native_text"}
    return record


def table_fixture(second_columns=2):
    result = pdf_extract.ExtractionResult(page_count=2)
    result.evidence = [
        evidence("cap-1", 1, "Table 4. Compressive strength"),
        evidence("table-1", 1), evidence("h-11", 1, "Mix"),
        evidence("h-12", 1, "28 d"), evidence("c-11", 1, "CS3"),
        evidence("c-12", 1, "42.6"), evidence("cap-2", 2, "Table 4. Continued"),
        evidence("table-2", 2), evidence("h-21", 2, "Mix"),
        evidence("h-22", 2, "28 d"), evidence("c-21", 2, "CS3"),
        evidence("c-22", 2, "45.0"),
    ]
    second_cells = [
        {"row_index": 1, "column_index": 1, "text": "Mix", "evidence_ids": ["h-21"]},
        {"row_index": 1, "column_index": 2, "text": "28 d", "evidence_ids": ["h-22"]},
        {"row_index": 2, "column_index": 1, "text": "CS3", "evidence_ids": ["c-21"]},
        {"row_index": 2, "column_index": 2, "text": "45.0", "evidence_ids": ["c-22"]},
    ]
    if second_columns == 1:
        second_cells = [cell for cell in second_cells if cell["column_index"] == 1]
    result.blocks = [
        {"role": "table_caption", "evidence_ids": ["cap-1"]},
        {"role": "table", "evidence_ids": ["table-1"], "table": {
            "row_count": 2, "column_count": 2, "cells": [
                {"row_index": 1, "column_index": 1, "text": "Mix", "evidence_ids": ["h-11"]},
                {"row_index": 1, "column_index": 2, "text": "28 d", "evidence_ids": ["h-12"]},
                {"row_index": 2, "column_index": 1, "text": "CS3", "evidence_ids": ["c-11"]},
                {"row_index": 2, "column_index": 2, "text": "42.6", "evidence_ids": ["c-12"]},
            ]}},
        {"role": "table_caption", "evidence_ids": ["cap-2"]},
        {"role": "table", "evidence_ids": ["table-2"], "table": {
            "row_count": 2, "column_count": second_columns, "cells": second_cells}},
    ]
    return result


class PdfRecoveryTests(unittest.TestCase):
    def test_explicit_cross_page_table_merges_without_losing_cell_pages(self):
        result = table_fixture()
        pdf_extract.merge_cross_page_tables(result, "doc-1")
        tables = [block["table"] for block in result.blocks if block["role"] == "table"]
        self.assertEqual(len(tables), 1)
        table = tables[0]
        self.assertEqual(table["row_count"], 3)
        self.assertEqual(table["page_span"], [1, 2])
        self.assertTrue(table["reconstructed"])
        self.assertEqual(table["cells"][-1]["row_index"], 3)
        evidence_by_id = {record["evidence_id"]: record for record in result.evidence}
        self.assertEqual(evidence_by_id[table["cells"][-1]["evidence_ids"][0]]["locator"]["page_index"], 2)
        self.assertIn("TABLE_CONTINUATION_MERGED", {issue["code"] for issue in result.issues})

    def test_merged_table_bundle_passes_schema_and_provenance(self):
        result = table_fixture()
        pdf_extract.merge_cross_page_tables(result, "doc-1")
        bundle = {
            "schema_version": "0.1.0", "bundle_id": "bundle-table",
            "run": {"run_id": "run-1", "skill": "literature-parsing",
                    "skill_version": "0.2.0", "started_at": "2026-12-02T00:00:00+00:00",
                    "scope": "table test", "status": "succeeded", "parent_bundle_ids": []},
            "documents": [{"document_id": "doc-1", "kind": "literature", "metadata": {},
                           "file": {"media_type": "application/pdf", "sha256": "b" * 64,
                                    "page_count": 2}, "blocks": result.blocks}],
            "evidence": result.evidence, "claims": [], "artifacts": [],
            "issues": result.issues,
        }
        validate_paper.validate_bundle(bundle)

    def test_caption_does_not_cross_intervening_table(self):
        result = table_fixture()
        del result.blocks[2]  # Second table has no caption of its own.
        pdf_extract.merge_cross_page_tables(result, "doc-1")
        tables = [block["table"] for block in result.blocks if block["role"] == "table"]
        self.assertEqual(len(tables), 2)
        self.assertNotIn("table_number", tables[1])

    def test_mismatched_continuation_stays_separate(self):
        result = table_fixture(second_columns=1)
        pdf_extract.merge_cross_page_tables(result, "doc-1")
        tables = [block for block in result.blocks if block["role"] == "table"]
        self.assertEqual(len(tables), 2)
        self.assertIn("TABLE_CONTINUATION_UNRESOLVED", {issue["code"] for issue in result.issues})

    def test_title_and_byline_survive_affiliation_gutter_detection(self):
        class FakeLayout:
            @staticmethod
            def detect_gutters_from_words(words, width):
                return [(150, 160)]

        def word(text, x0, x1, top, size=10, bold=False):
            return {"text": text, "x0": x0, "x1": x1, "top": top, "bottom": top + size,
                    "size": size, "fontname": "Bold" if bold else "Regular"}

        words = [
            word("Compressive", 35, 110, 50, 18, True), word("Strength", 115, 190, 50, 18, True),
            word("Conductivity", 195, 280, 50, 18, True), word("Thermal", 285, 350, 50, 18, True),
            word("Title", 355, 445, 50, 18, True), word("FirstAuthor", 35, 120, 85, 10, True),
            word("SecondAuthor", 125, 220, 85, 10, True), word("ThirdAuthor", 225, 290, 85, 10, True), word("Left affiliation", 35, 140, 150),
            word("Right affiliation", 170, 290, 150), word("Left body", 35, 130, 180),
            word("Right body", 170, 280, 180),
        ]
        lines = pdf_extract.text_lines(words)
        page = SimpleNamespace(width=600, height=800, bbox=(0, 0, 600, 800))
        original = pdf_extract.L
        pdf_extract.L = FakeLayout
        try:
            units = pdf_extract.ordered_units(words, lines, [], page)
        finally:
            pdf_extract.L = original
        self.assertEqual(units[0].text, "Compressive Strength Conductivity Thermal Title",
                         [(line.text, line.size, line.bold, line.bbox) for line in lines])
        self.assertIs(units[0], lines[0])
        self.assertEqual(units[1].text, "FirstAuthor SecondAuthor ThirdAuthor")

    def test_existing_metadata_title_still_marks_all_title_lines(self):
        title = "Compressive Strength, Thermal Conductivity, Vapor Permeability and Specific Heat"
        result = pdf_extract.ExtractionResult(metadata={"title": title})
        parts = [
            "Compressive Strength, Thermal Conductivity, Vapor",
            "Permeability and Specific Heat",
        ]
        lines = [pdf_extract.TextLine(text=part, bbox=(50, 100 + i * 25, 550, 118 + i * 25),
                                      size=16, bold=True) for i, part in enumerate(parts)]
        page = SimpleNamespace(width=600, height=800, bbox=(0, 0, 600, 800))
        marked = pdf_extract.first_page_metadata(result, lines, page, None, 10)
        self.assertEqual(marked, {id(line) for line in lines})
        self.assertEqual(result.metadata["title"], title)

    def test_partial_scan_and_sparse_full_overlay_are_flagged(self):
        image = {"x0": 300, "top": 0, "x1": 600, "bottom": 800}
        page = SimpleNamespace(width=600, height=800, images=[image])
        words = [{"text": "native body text", "x0": 20, "x1": 100,
                  "top": 40 + i * 20, "bottom": 50 + i * 20} for i in range(6)]
        findings = pdf_extract.ocr_review_regions(page, words)
        self.assertEqual(findings[0][1], "text_free_image_region")
        full = SimpleNamespace(width=600, height=800, images=[
            {"x0": 0, "top": 0, "x1": 600, "bottom": 800}
        ])
        self.assertEqual(pdf_extract.ocr_review_regions(full, words[:1])[0][1], "full_page_overlay")

    def test_small_figure_is_not_scan_diagnostic(self):
        page = SimpleNamespace(width=600, height=800, images=[
            {"x0": 100, "top": 100, "x1": 300, "bottom": 300}
        ])
        words = [{"text": "substantial native body text", "x0": 20, "x1": 150,
                  "top": 400, "bottom": 420}]
        self.assertEqual(pdf_extract.ocr_review_regions(page, words), [])


if __name__ == "__main__":
    unittest.main()
