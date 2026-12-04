from io import BytesIO
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from pdf_extract import TextLine, extract_pdf, rotated_figure_grid
from query_table import audit_sources, lookup

try:
    from reportlab.pdfgen import canvas
except ImportError:
    canvas = None


@unittest.skipIf(canvas is None, "reportlab is needed to generate the PDF fixture")
class CaptionedTableTests(unittest.TestCase):
    def test_two_close_columns_below_a_full_width_figure_are_kept_separate(self):
        fixture = BytesIO()
        page = canvas.Canvas(fixture)
        page.setFont("Helvetica", 10)
        for y in range(752, 614, -14):
            page.drawString(60, y, "Diagram annotation words across the whole width and inside the central gap for layout testing.")
        page.drawString(60, 602, "Figure 1. A wide diagram spans the text columns and must remain separate from the following body.")
        for i, y in enumerate(range(570, 434, -16)):
            page.drawString(58, y, f"Left paragraph {i} describes the observed sample results.")
            page.drawString(316, y, f"Right paragraph {i} describes the comparison protocol.")
        page.save()
        result = extract_pdf(fixture.getvalue(), "fixture", "test")
        entries = [row["excerpt"]["text"] for row in result.evidence if "excerpt" in row]
        left = [i for i, text in enumerate(entries) if "Left paragraph" in text]
        right = [i for i, text in enumerate(entries) if "Right paragraph" in text]
        self.assertTrue(left and right)
        self.assertLess(max(left), min(right))

    def test_merged_header_scopes_repeated_leaf_and_preserves_footnote_mark(self):
        fixture = BytesIO()
        page = canvas.Canvas(fixture)
        page.drawString(50, 745, "Table 1. Strength under dry and wet conditions")
        for y in (720, 690, 660, 630):
            page.line(50, y, 440, y)
        for x in (50, 120, 200, 280, 360, 440):
            page.line(x, 630, x, 690 if x in (200, 360) else 720)
        for y, items in ((701, ((60, "Mix"), (150, "Dry"), (310, "Wet"))),
                         (672, ((130, "Mean (MPa)"), (210, "SD (MPa)"),
                                (290, "Mean (MPa)"), (370, "SD (MPa)"))),
                         (642, ((60, "Blend"), (130, "48.9"), (210, "0.5"), (290, "41.2*"), (370, "0.4")))):
            for x, caption in items:
                page.drawString(x, y, caption)
        page.drawString(50, 610, "* Estimated before the final measurement.")
        page.save()
        parsed = extract_pdf(fixture.getvalue(), "fixture", "test")
        bundle = {"documents": [{"blocks": parsed.blocks}], "evidence": parsed.evidence}
        query = {"row": "Blend", "column": "Mean (MPa)", "table_number": "1", "header_row": 2}
        self.assertEqual(lookup(bundle, **query)["status"], "ambiguous")
        selected = lookup(bundle, **query, parent_headers={1: "Wet"})
        self.assertEqual(selected["status"], "found")
        self.assertEqual(selected["value"], "41.2*")
        self.assertEqual([source["quote"] for source in selected["sources"]],
                         ["Wet", "Blend", "Mean (MPa)", "41.2*"])
        self.assertEqual(lookup(bundle, **query, parent_headers={1: "Unknown"})["status"], "missing")

    def test_bare_cells_from_caption_and_geometry(self):
        fixture = BytesIO()
        page = canvas.Canvas(fixture)
        page.drawString(60, 700, "Table 1. Compressive strength")
        for y, row in ((674, ("Mix", "7 d (MPa)", "28 d (MPa)")),
                       (658, ("Control", "46.8", "48.9")), (642, ("Blend", "26.7", "42.6"))):
            for x, text in zip((60, 205, 350), row):
                page.drawString(x, y, text)
        page.drawString(60, 605, "The next paragraph provides interpretation.")
        page.save()
        bundle = extract_pdf(fixture.getvalue(), "fixture", "test")
        tables = [item["table"] for item in bundle.blocks if item["role"] == "table"]
        self.assertEqual(len(tables), 1)
        self.assertEqual([cell["text"] for cell in tables[0]["cells"]],
                         ["Mix", "7 d (MPa)", "28 d (MPa)", "Control", "46.8", "48.9", "Blend", "26.7", "42.6"])
        evidence = {record["evidence_id"]: record for record in bundle.evidence}
        for cell in tables[0]["cells"]:
            anchor = evidence[cell["evidence_ids"][0]]["locator"]
            self.assertEqual(anchor["page_index"], 1)
            self.assertIn("bbox", anchor)
        import pdfplumber

        parsed = {"documents": [{"blocks": bundle.blocks}], "evidence": bundle.evidence}
        blend = lookup(parsed, row="Blend", column="28 d (MPa)", table_number="1")
        control = lookup(parsed, row="Control", column="28 d (MPa)", table_number="1")
        wrong_row = [*blend["sources"][:-1], control["sources"][-1]]
        with pdfplumber.open(BytesIO(fixture.getvalue())) as document:
            self.assertIsNone(audit_sources(document.pages, blend["sources"]))
            self.assertIn("same row", audit_sources(document.pages, wrong_row))

    def test_caption_followed_by_prose_keeps_the_text(self):
        fixture = BytesIO()
        page = canvas.Canvas(fixture)
        page.drawString(60, 700, "Table 1. See supplementary materials")
        page.drawString(60, 674, "A description of the experiment follows.")
        page.drawString(60, 658, "The two values were 46.8 and 48.9 MPa.")
        page.drawString(60, 642, "Numerical results are interpreted here.")
        page.save()
        bundle = extract_pdf(fixture.getvalue(), "fixture", "test")
        self.assertFalse(any(item["role"] == "table" for item in bundle.blocks))
        self.assertTrue(any("46.8" in item.get("excerpt", {}).get("text", "") for item in bundle.evidence))

    def test_rotated_grid_with_figure_caption_is_not_a_table(self):
        from types import SimpleNamespace

        grid = SimpleNamespace(bbox=(15, 20, 130, 80))
        labels = [{"x0": 40, "x1": 60, "top": 30, "bottom": 70, "upright": False}]
        caption = TextLine("Figure 4: Attention weights.", (15, 84, 110, 95), 10, False)
        self.assertTrue(rotated_figure_grid(grid, labels, [caption]))
        self.assertFalse(rotated_figure_grid(grid, labels, []))
