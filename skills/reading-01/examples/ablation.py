"""Development ablation for PDF continuation tables and OCR review diagnostics."""
import argparse
import json
from pathlib import Path
import re
import sys
from types import SimpleNamespace


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "scripts"))
from test_pdf_recovery import table_fixture  # noqa: E402
import pdf_extract  # noqa: E402


def table_case(second_columns):
    result = table_fixture(second_columns=second_columns)
    pdf_extract.merge_cross_page_tables(result, "doc-1")
    tables = [block for block in result.blocks if block["role"] == "table"]
    return {
        "baseline_merged_table_count": 1,
        "current_table_count": len(tables),
        "current_unresolved_diagnostics": sum(issue["code"] == "TABLE_CONTINUATION_UNRESOLVED"
                                               for issue in result.issues),
        "current_page_span": tables[0]["table"].get("page_span") if tables else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pdf", type=Path, help="Optional real PDF for a first-page word-tolerance probe")
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parent / "ablation-report.json")
    args = parser.parse_args()
    correct = table_case(2)
    mismatch = table_case(1)
    image = {"x0": 300, "top": 0, "x1": 600, "bottom": 800}
    page = SimpleNamespace(width=600, height=800, images=[image])
    words = [{"text": "native body text", "x0": 20, "x1": 100,
              "top": 40 + i * 20, "bottom": 50 + i * 20} for i in range(6)]
    scan_findings = pdf_extract.ocr_review_regions(page, words)
    small_page = SimpleNamespace(width=600, height=800, images=[
        {"x0": 100, "top": 100, "x1": 300, "bottom": 300}
    ])
    small_findings = pdf_extract.ocr_review_regions(small_page, words[:1])
    report = {
        "scope": "Synthetic development ablation; not a base-Agent or official benchmark.",
        "baseline": "Merge every explicitly continued table and emit no regional OCR diagnostic.",
        "correct_continuation": correct,
        "mismatched_continuation": mismatch,
        "partial_scan": {"baseline_findings": 0, "current_findings": len(scan_findings)},
        "ordinary_small_figure": {"baseline_findings": 0, "current_findings": len(small_findings)},
        "metrics": {
            "baseline_errors_detected": 0,
            "current_errors_detected": int(mismatch["current_unresolved_diagnostics"] > 0) + int(bool(scan_findings)),
            "current_correct_cases_accepted": int(correct["current_table_count"] == 1) + int(not small_findings),
        },
        "innovation_evidence": "Column-count/page constraints prevent unsafe continuation merges; regional review flags partial scans without forcing OCR on ordinary figures.",
        "limits": "Borderless table reconstruction and OCR itself are not solved by these diagnostics.",
    }
    if args.pdf:
        import pdfplumber
        with pdfplumber.open(args.pdf) as document:
            page = document.pages[0]
            samples = {}
            for tolerance in (3, 1.5):
                text = page.extract_text(x_tolerance=tolerance) or ""
                samples[str(tolerance)] = {
                    "characters": len(text),
                    "alphabetic_tokens_25_plus": len(re.findall(r"[A-Za-z]{25,}", text)),
                    "prefix": text[:500],
                }
        report["real_pdf_word_tolerance_probe"] = {
            "file": args.pdf.name,
            "metric": "Heuristic count of alphabetic tokens at least 25 characters; not a direct accuracy score.",
            "samples": samples,
        }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["metrics"], ensure_ascii=False))


if __name__ == "__main__":
    main()
