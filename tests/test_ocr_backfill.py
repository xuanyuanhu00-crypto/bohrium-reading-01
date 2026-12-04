# -*- coding: utf-8 -*-
"""reading-01 OCR 补提回归。

验收对：相同正文分别作为 PDF 文本层和栅格图写入同版式的一页。
文本版经 parse_pdf.py 提取到 "46.8 MPa"；仅图像页在基线实现中只报
OCR_REQUIRED 且正文证据为零。ocr_backfill.py 应在 OCR 工具可用时补提该页
（本测试用确定性桩替代 tesseract 输出，渲染仍走真实 pdftoppm），
写回带物理页码的证据并保持原生文本路径不受影响。

另覆盖：混合页（同页原生文本 + 图片区域）区域补提、同页去重、
低置信数字复核标注、OCR 工具不可用时的如实降级。

运行：python -m pytest tests/test_ocr_backfill.py -v
"""
from pathlib import Path
import json
import subprocess
import sys
import tempfile

import pytest

SCRIPT_DIR = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPT_DIR))
import ocr_backfill  # noqa: E402

BODY_TEXT = (
    "The control mortar PLC has a compressive strength of 46.8 MPa at 7 d "
    "of curing, exceeding the blended mix by 12.5%."
)


def _agg():
    import matplotlib
    matplotlib.use("Agg")


def make_text_pdf(pdf_path):
    """文本层单页 PDF（正文可被原生提取）。"""
    _agg()
    from matplotlib.backends.backend_pdf import PdfPages
    import matplotlib.pyplot as plt
    with PdfPages(pdf_path) as pdf:
        fig = plt.figure(figsize=(8.27, 11.69))
        fig.text(0.12, 0.9, BODY_TEXT, fontsize=11, va="top", wrap=True)
        pdf.savefig(fig)
        plt.close(fig)
    return pdf_path


def make_scan_pdf(pdf_path):
    """相同正文栅格化为整页图片的单页 PDF（无文本层）。"""
    _agg()
    import io
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib import image as mpimg
    import matplotlib.pyplot as plt
    buf = io.BytesIO()
    fig = plt.figure(figsize=(8.27, 11.69), dpi=150)
    fig.text(0.12, 0.9, BODY_TEXT, fontsize=11, va="top", wrap=True)
    fig.savefig(buf, format="png")
    plt.close(fig)
    buf.seek(0)
    raster = mpimg.imread(buf)
    with PdfPages(pdf_path) as pdf:
        fig = plt.figure(figsize=(8.27, 11.69))
        ax = fig.add_axes([0, 0, 1, 1])
        ax.imshow(raster)
        ax.axis("off")
        pdf.savefig(fig)
        plt.close(fig)
    return pdf_path


def make_mixed_pdf(pdf_path):
    """混合页：左侧原生正文 + 右侧大图（占幅 ≥35%，图内无可选文字）。"""
    _agg()
    import io
    import numpy as np
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib import image as mpimg
    import matplotlib.pyplot as plt
    img = (np.random.default_rng(7).random((400, 400, 3)) * 255).astype("uint8")
    buf = io.BytesIO()
    mpimg.imsave(buf, img, format="png")
    buf.seek(0)
    raster = mpimg.imread(buf)
    with PdfPages(pdf_path) as pdf:
        fig = plt.figure(figsize=(8.27, 11.69))
        for i in range(6):
            fig.text(0.06, 0.9 - i * 0.04,
                     f"native line {i} value {i + 10} MPa.",
                     fontsize=9, va="top")
        ax = fig.add_axes([0.45, 0.25, 0.53, 0.70])
        ax.imshow(raster, aspect="auto")
        ax.axis("off")
        pdf.savefig(fig)
        plt.close(fig)
    return pdf_path


def parse(pdf_path, out_dir):
    """跑 parse_pdf.py 并读回 bundle。扫描页零证据时 run.status=failed，
    parse_pdf 以退出码 1 结束但仍写出 bundle，故按文件存在判定。"""
    proc = subprocess.run(
        [sys.executable, str(SCRIPT_DIR / "parse_pdf.py"), str(pdf_path),
         "--out-dir", str(out_dir)], capture_output=True, text=True)
    bundle_path = Path(out_dir) / "paper.json"
    assert bundle_path.exists(), proc.stderr
    return json.loads(bundle_path.read_text(encoding="utf-8"))


@pytest.fixture()
def workdir():
    with tempfile.TemporaryDirectory() as tmp:
        yield Path(tmp)


@pytest.fixture()
def stub_ocr(monkeypatch):
    """确定性 tesseract 桩：渲染仍走真实 pdftoppm，仅替换识别输出。"""
    state = {"text": BODY_TEXT, "low": []}

    def fake_run_ocr(image_path, lang, tesseract):
        return state["text"], list(state["low"])

    monkeypatch.setattr(ocr_backfill, "run_ocr", fake_run_ocr)
    monkeypatch.setattr(ocr_backfill, "find_tools",
                        lambda: (ocr_backfill.shutil.which("pdftoppm"), "stub-tesseract"))
    if not ocr_backfill.shutil.which("pdftoppm"):
        pytest.skip("需要 pdftoppm 渲染页面")
    return state


def test_scan_page_backfilled_with_page_locator(workdir, stub_ocr):
    scan = make_scan_pdf(workdir / "scan.pdf")
    bundle = parse(scan, workdir / "bundle")
    assert any(i["code"] == "OCR_REQUIRED" for i in bundle["issues"])
    assert bundle["evidence"] == [], "基线：仅图像页正文证据为零"
    assert bundle["run"]["status"] == "failed"

    added, stats = ocr_backfill.backfill(bundle, scan)
    assert stats["added_evidence"] == 1
    ocr_ev = [e for e in bundle["evidence"] if e["excerpt"]["method"] == "ocr"]
    assert len(ocr_ev) == 1
    assert ocr_ev[0]["locator"]["page_index"] == 1
    assert "46.8 MPa" in ocr_ev[0]["excerpt"]["text"]
    assert bundle["run"]["status"] == "succeeded", "全部诊断消化后状态应提升"
    codes = {i["code"] for i in bundle["issues"]}
    assert "OCR_BACKFILLED" in codes and "OCR_REQUIRED" not in codes
    ocr_backfill.validate_bundle(bundle)


def test_native_text_page_unchanged(workdir):
    text_pdf = make_text_pdf(workdir / "text.pdf")
    bundle = parse(text_pdf, workdir / "bundle")
    texts = " ".join(e.get("excerpt", {}).get("text", "")
                     for e in bundle["evidence"])
    assert "46.8" in texts, "文本层版本应原生提取到 46.8 MPa"
    assert not any(i["code"].startswith("OCR") for i in bundle["issues"])
    before = json.dumps(bundle, ensure_ascii=False, sort_keys=True)
    added, stats = ocr_backfill.backfill(bundle, text_pdf)
    assert added == [] and stats["added_evidence"] == 0
    assert json.dumps(bundle, ensure_ascii=False, sort_keys=True) == before


def test_mixed_page_region_dedup_then_distinct_region(workdir, stub_ocr):
    mixed = make_mixed_pdf(workdir / "mixed.pdf")

    # 情形 1：区域内容与同页原生文字重复 -> 去重，不新增证据
    bundle = parse(mixed, workdir / "bundle")
    assert any(i["code"] == "OCR_REGION_REVIEW_REQUIRED" for i in bundle["issues"]), \
        f"混合页应产生区域诊断: {[i['code'] for i in bundle['issues']]}"
    native = " ".join(e.get("excerpt", {}).get("text", "")
                      for e in bundle["evidence"])
    stub_ocr["text"] = native[:120]
    n_before = len(bundle["evidence"])
    added, stats = ocr_backfill.backfill(bundle, mixed)
    assert stats["dedup_skipped"] >= 1
    assert len(bundle["evidence"]) == n_before
    assert any(i["code"] == "OCR_REGION_CONFIRMED" for i in bundle["issues"])

    # 情形 2：区域含原生文字之外的内容 -> 新增带 bbox 的 OCR 证据 + 低置信复核
    bundle2 = parse(mixed, workdir / "bundle2")
    stub_ocr["text"] = "Supplementary scanned note: 46.8 MPa at 7 d."
    stub_ocr["low"] = [{"word": "46.8", "confidence": 41.0}]
    added, stats = ocr_backfill.backfill(bundle2, mixed)
    assert stats["added_evidence"] >= 1
    assert any("bbox" in e["locator"] for e in added), "区域补提必须保留区域坐标"
    assert any(i["code"] == "NUMERIC_GLYPH_REVIEW_REQUIRED"
               for i in bundle2["issues"]), "低置信数字须标复核"
    assert any(i["code"] == "OCR_REGION_BACKFILLED" for i in bundle2["issues"])
    ocr_backfill.validate_bundle(bundle2)


def test_blocks_inserted_in_page_order(workdir, stub_ocr):
    scan = make_scan_pdf(workdir / "scan.pdf")
    bundle = parse(scan, workdir / "bundle")
    ocr_backfill.backfill(bundle, scan)
    blocks = bundle["documents"][0]["blocks"]
    ev_by_id = {e["evidence_id"]: e for e in bundle["evidence"]}
    pages = [ocr_backfill.page_of_block(b, ev_by_id) for b in blocks]
    assert pages == sorted(pages), "OCR 块必须按物理页序插入"


def test_tools_unavailable_reports_gap(workdir, monkeypatch):
    scan = make_scan_pdf(workdir / "scan.pdf")
    bundle = parse(scan, workdir / "bundle")
    monkeypatch.setattr(ocr_backfill, "find_tools", lambda: (None, None))
    with pytest.raises(EnvironmentError):
        ocr_backfill.backfill(bundle, scan)
    assert bundle["evidence"] == []
    assert any(i["code"] == "OCR_REQUIRED" for i in bundle["issues"])


def test_backfill_rejects_different_pdf_before_creating_evidence(workdir):
    scan = make_scan_pdf(workdir / "scan.pdf")
    different = make_text_pdf(workdir / "different.pdf")
    bundle = parse(scan, workdir / "bundle")
    with pytest.raises(ValueError, match="does not match"):
        ocr_backfill.backfill(bundle, different)
    assert bundle["evidence"] == []


def test_mixed_page_preserves_conflicting_numeric_sign(workdir, stub_ocr):
    mixed = make_mixed_pdf(workdir / "mixed.pdf")
    bundle = parse(mixed, workdir / "bundle")
    example = next(e for e in bundle["evidence"] if e.get("excerpt", {}).get("text"))
    example["excerpt"]["text"] = "Reference temperature was -25 °C."
    stub_ocr["text"] = "Reference temperature was +25 °C."
    added, _ = ocr_backfill.backfill(bundle, mixed)
    assert any("+25" in item["excerpt"]["text"] for item in added)
