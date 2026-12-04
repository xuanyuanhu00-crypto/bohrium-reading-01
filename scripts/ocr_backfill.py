"""ocr_backfill.py — 扫描页/混合页的 OCR 补提与证据写回。

读取 parse_pdf.py 产出的 paper.json(bundle)，针对其中的诊断：
  * OCR_REQUIRED                整页无正文文字层 -> 整页 OCR；
  * OCR_REGION_REVIEW_REQUIRED  有原生文字但含可疑图片区域 -> 仅补提该区域。

把识别文本写回 bundle：
  * 新证据 excerpt.method="ocr"，locator 带物理页码（区域补提另带归一化 bbox）；
  * 新证据按页序挂入 documents[0].blocks（role=paragraph），不覆盖同页原生文本；
  * 同页原生摘录与 OCR 文本按归一化文本去重，已覆盖的不再新增；
  * tesseract TSV 置信度低于阈值且含数字/单位的词记 NUMERIC_GLYPH_REVIEW_REQUIRED；
  * 已补提的诊断改写为 OCR_BACKFILLED / OCR_REGION_BACKFILLED（severity=info），
    未补提的保持原诊断，装配层(map_result)仍将其计入 not_reported；
  * 全部 OCR 诊断消化且无其他 warning/error 时，run.status 提升为 succeeded。

用法:
  python3 ocr_backfill.py --bundle paper.json --pdf 原文.pdf --out paper.ocr.json [--lang eng]

退出码: 0 补提完成（含无需补提）；1 写回结果校验失败；2 参数/读取错误；
3 需要 OCR 但 pdftoppm 或 tesseract 不可用（原 bundle 不变，缺口如实报告）。
仅依赖标准库 + pdfplumber（读页面尺寸）；OCR 命令为外部进程。
"""
import argparse
from hashlib import sha256
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from validate_paper import validate_bundle  # noqa: E402

CONF_THRESHOLD = 60.0          # tesseract TSV 词级置信度阈值（0-100）
NUMERIC_RE = re.compile(r"[\d%°²³±×]|(?:MPa|GPa|kPa|wt|at)\b", re.I)


def norm(s):
    s = s.casefold().replace("−", "-")
    return re.sub(r"[^0-9a-z一-鿿+±.%°²³×/<>≤≥=\-]", "", s)


def find_tools():
    pdftoppm = shutil.which("pdftoppm")
    tesseract = shutil.which("tesseract")
    return pdftoppm, tesseract


def render_page(pdf_path, page_index, workdir, pdftoppm, dpi=300):
    """渲染物理页为 PNG，返回 PNG 路径。"""
    prefix = str(Path(workdir) / f"page-{page_index}")
    image = Path(prefix + ".png")
    cmd = [pdftoppm, "-r", str(dpi), "-f", str(page_index), "-l", str(page_index),
           "-singlefile", "-png", str(pdf_path), prefix]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        raise RuntimeError(f"pdftoppm failed on page {page_index}: {proc.stderr.strip()}")
    return image


def run_ocr(image_path, lang, tesseract):
    """整图 OCR -> (text, low_conf_numeric_words)。

    text 由 TSV 按行重组；低置信（<阈值）且含数字/单位的词单独返回，供复核标注。
    该函数在测试中以 monkeypatch 替换为确定性桩。
    """
    cmd = [tesseract, str(image_path), "stdout", "-l", lang, "--psm", "3", "tsv"]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        raise RuntimeError(f"tesseract failed: {proc.stderr.strip()}")
    lines, low = {}, []
    for row in proc.stdout.splitlines()[1:]:
        fields = row.split("\t")
        if len(fields) != 12:
            continue
        try:
            conf = float(fields[10])
        except ValueError:
            continue
        word = fields[11].strip()
        if not word or conf < 0:
            continue
        key = (int(fields[2]), int(fields[3]), int(fields[4]))  # block/par/line
        lines.setdefault(key, []).append(word)
        if conf < CONF_THRESHOLD and NUMERIC_RE.search(word):
            low.append({"word": word, "confidence": conf})
    text = "\n".join(" ".join(words) for _, words in sorted(lines.items()) if words)
    return text.strip(), low


def crop_region(png_path, bbox, out_path):
    """按归一化 bbox 裁剪页面 PNG。bbox=[x0,y0,x1,y1]，左上原点。"""
    from PIL import Image
    img = Image.open(png_path)
    width, height = img.size
    box = (int(bbox[0] * width), int(bbox[1] * height),
           int(bbox[2] * width), int(bbox[3] * height))
    img.crop(box).save(out_path)
    return out_path


def page_of_block(block, evidence_by_id):
    for eid in block.get("evidence_ids", []):
        ev = evidence_by_id.get(eid)
        if ev:
            return ev.get("locator", {}).get("page_index", 0)
    return 0


def insert_blocks_in_page_order(blocks, new_blocks, page_index, evidence_by_id):
    """把 OCR 段落块插入到该物理页应在的序位（不破坏既有阅读顺序）。"""
    position = len(blocks)
    for i, block in enumerate(blocks):
        if page_of_block(block, evidence_by_id) > page_index:
            position = i
            break
    blocks[position:position] = new_blocks


def backfill(bundle, pdf_path, lang="eng", ocr_lang_native_check=True):
    """对 bundle 执行 OCR 补提，就地修改并返回 (added_evidence, stats)。"""
    run = bundle["run"]
    if len(bundle["documents"]) != 1:
        raise ValueError("OCR backfill requires a bundle for one source PDF")
    document = bundle["documents"][0]
    document_id = document["document_id"]
    evidence = bundle["evidence"]
    ev_by_id = {e["evidence_id"]: e for e in evidence}
    native_text_by_page = {}
    for record in evidence:
        exc = record.get("excerpt")
        if exc and exc.get("method") != "ocr":
            page = record["locator"].get("page_index")
            native_text_by_page.setdefault(page, []).append(exc.get("text", ""))

    full_pages = [i["locator"]["page_index"] for i in bundle["issues"]
                  if i.get("code") == "OCR_REQUIRED" and i.get("locator", {}).get("page_index")]
    regions = [(i["locator"]["page_index"], i["locator"]["bbox"])
               for i in bundle["issues"]
               if i.get("code") == "OCR_REGION_REVIEW_REQUIRED"
               and i.get("locator", {}).get("page_index") and i.get("locator", {}).get("bbox")]

    stats = {"full_pages": len(full_pages), "regions": len(regions),
             "added_evidence": 0, "added_blocks": 0, "dedup_skipped": 0,
             "low_confidence_flags": 0, "ocr_failed_regions": 0}
    if not full_pages and not regions:
        return [], stats

    expected_hash = document.get("file", {}).get("sha256")
    if not expected_hash or sha256(Path(pdf_path).read_bytes()).hexdigest() != expected_hash:
        raise ValueError("OCR PDF does not match the parsed source SHA-256")

    pdftoppm, tesseract = find_tools()
    if not (pdftoppm and tesseract):
        missing = [name for name, path in (("pdftoppm", pdftoppm), ("tesseract", tesseract))
                   if not path]
        raise EnvironmentError("OCR tools unavailable: " + ", ".join(missing))

    added = []
    with tempfile.TemporaryDirectory(prefix="ocr-backfill-") as workdir:
        rendered_pages = {}

        def recognize(page_index, bbox=None):
            try:
                if page_index not in rendered_pages:
                    rendered_pages[page_index] = render_page(pdf_path, page_index, workdir, pdftoppm)
                image = rendered_pages[page_index]
                if bbox is not None:
                    image = crop_region(image, bbox, Path(workdir) / "region.png")
                return run_ocr(image, lang, tesseract)
            except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
                stats["ocr_failed_regions"] += 1
                locator = {"kind": "pdf_page", "page_index": page_index}
                if bbox is not None:
                    locator["bbox"] = bbox
                bundle["issues"].append({"code": "OCR_BACKFILL_FAILED", "severity": "warning",
                                         "message": f"该页或区域的 OCR 工具调用失败（{type(error).__name__}）。",
                                         "document_id": document_id, "locator": locator})
                return "", []  # Keep the original page/region diagnostic and continue.

        for page_index in sorted(set(full_pages)):
            text, low = recognize(page_index)
            if not text:
                continue  # OCR 无产出，原诊断保留
            eid = f"ev-{run['run_id']}-ocr-{len(evidence) + len(added) + 1}"
            record = {"evidence_id": eid, "document_id": document_id,
                      "created_by_run_id": run["run_id"],
                      "locator": {"kind": "pdf_page", "page_index": page_index},
                      "excerpt": {"text": text, "method": "ocr"}}
            added.append(record)
            ev_by_id[eid] = record
            stats["added_evidence"] += 1
            new_blocks = [{"role": "paragraph", "evidence_ids": [eid]}]
            insert_blocks_in_page_order(document["blocks"], new_blocks,
                                        page_index, ev_by_id)
            stats["added_blocks"] += 1
            _flag_low_confidence(bundle, document_id, eid, low,
                                 {"kind": "pdf_page", "page_index": page_index}, stats)
            for issue in bundle["issues"]:
                if (issue.get("code") == "OCR_REQUIRED"
                        and issue.get("locator", {}).get("page_index") == page_index):
                    issue["code"] = "OCR_BACKFILLED"
                    issue["severity"] = "info"
                    issue["message"] = (f"整页 OCR 补提完成（tesseract, lang={lang}），"
                                        f"证据 {eid}；关键数字引用前仍须回看原页。")
                    issue["evidence_id"] = eid

        for page_index, bbox in regions:
            text, low = recognize(page_index, bbox)
            if not text:
                continue
            q = norm(text)
            native_same_page = norm(" ".join(native_text_by_page.get(page_index, [])))
            for issue in bundle["issues"]:
                if (issue.get("code") == "OCR_REGION_REVIEW_REQUIRED"
                        and issue.get("locator", {}).get("page_index") == page_index
                        and issue.get("locator", {}).get("bbox") == bbox):
                    if q and q in native_same_page:
                        # 区域内容已在同页原生文字中，去重不新增证据
                        stats["dedup_skipped"] += 1
                        issue["code"] = "OCR_REGION_CONFIRMED"
                        issue["severity"] = "info"
                        issue["message"] = ("区域内容与同页原生文字重复，未新增 OCR 证据"
                                            "（去重）。")
                        continue
                    eid = f"ev-{run['run_id']}-ocr-{len(evidence) + len(added) + 1}"
                    record = {"evidence_id": eid, "document_id": document_id,
                              "created_by_run_id": run["run_id"],
                              "locator": {"kind": "pdf_page", "page_index": page_index,
                                          "bbox": bbox},
                              "excerpt": {"text": text, "method": "ocr"}}
                    added.append(record)
                    ev_by_id[eid] = record
                    stats["added_evidence"] += 1
                    insert_blocks_in_page_order(
                        document["blocks"], [{"role": "paragraph", "evidence_ids": [eid]}],
                        page_index, ev_by_id)
                    stats["added_blocks"] += 1
                    _flag_low_confidence(bundle, document_id, eid, low,
                                         {"kind": "pdf_page", "page_index": page_index,
                                          "bbox": bbox}, stats)
                    issue["code"] = "OCR_REGION_BACKFILLED"
                    issue["severity"] = "info"
                    issue["message"] = (f"区域 OCR 补提完成（tesseract, lang={lang}），"
                                        f"证据 {eid}；保留原区域坐标。")
                    issue["evidence_id"] = eid

    evidence.extend(added)
    # 状态迁移：补提获得可用证据后，failed -> partial/succeeded；
    # 无剩余 warning/error 时 -> succeeded，否则 partial。
    if added and run["status"] == "failed":
        run["status"] = "partial"
    severities = {i.get("severity") for i in bundle["issues"]}
    if run["status"] == "partial" and not severities.intersection({"warning", "error"}):
        run["status"] = "succeeded"
    run.setdefault("tools", []).append({"name": "tesseract", "version": "external"})
    return added, stats


def _flag_low_confidence(bundle, document_id, evidence_id, low_words, locator, stats):
    for item in low_words:
        bundle["issues"].append({
            "code": "NUMERIC_GLYPH_REVIEW_REQUIRED", "severity": "warning",
            "message": (f"OCR 低置信数字/单位词 '{item['word']}' "
                        f"(conf={item['confidence']:.0f})，引用前回看原页。"),
            "document_id": document_id, "evidence_id": evidence_id,
            "locator": dict(locator),
        })
        stats["low_confidence_flags"] += 1


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--bundle", required=True, type=Path, help="parse_pdf.py 产出的 paper.json")
    ap.add_argument("--pdf", required=True, type=Path, help="原始 PDF（用于渲染 OCR）")
    ap.add_argument("--out", required=True, type=Path, help="补提后的 bundle 输出路径（不得与输入相同）")
    ap.add_argument("--lang", default="eng", help="tesseract 语言包，默认 eng")
    args = ap.parse_args()

    if args.out.resolve() in {args.bundle.resolve(), args.pdf.resolve()}:
        ap.error("--out must differ from --bundle and --pdf")
    try:
        bundle = json.loads(args.bundle.read_text(encoding="utf-8"))
        validate_bundle(bundle)
    except (OSError, ValueError) as error:
        ap.exit(2, f"cannot read bundle: {error}\n")

    try:
        added, stats = backfill(bundle, args.pdf, lang=args.lang)
    except EnvironmentError as error:
        print(json.dumps({"status": "unavailable", "reason": str(error),
                          "hint": "安装 poppler+tesseract 后重跑；未补提页保持 OCR_REQUIRED 诊断。"},
                         ensure_ascii=False))
        return 3
    except (RuntimeError, ValueError) as error:
        ap.exit(2, f"OCR pipeline failed: {error}\n")

    if "finished_at" not in bundle["run"]:
        bundle["run"]["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        validate_bundle(bundle)
    except ValueError as error:
        ap.exit(1, f"backfilled bundle invalid: {error}\n")
    args.out.write_text(json.dumps(bundle, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")
    print(json.dumps({"status": bundle["run"]["status"], **stats,
                      "out": str(args.out)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
