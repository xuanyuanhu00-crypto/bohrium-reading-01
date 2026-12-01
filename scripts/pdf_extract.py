#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pdf_extract.py — Layout-aware scientific PDF parser (stdlib + poppler only).

Pipeline
--------
1. probe     : page count, encryption, per-page text-layer presence
2. words     : pdftotext -bbox-layout per page -> words with coordinates
3. artifacts : header/footer detection by cross-page repetition in margin bands
4. lines     : words -> lines (y-overlap clustering; a line may span columns)
5. tables    : table regions detected on full lines (>=3 lines, >=2 wide gaps,
               at least one line with >=3 wide gaps)
6. segments  : remaining lines split at wide gaps -> single-column segments
7. blocks    : segments -> blocks (heading/caption hints, strict column check)
8. order     : recursive XY-cut for multi-column reading order
9. classify  : heading / paragraph / caption / equation / table / reference
10. ocr      : optional fallback for pages without a text layer
11. emit     : document.json (blocks, sections, tables, equations,
               uncertainties, change_log) + document.md (reading-order text)

Dependencies: pdftotext, pdftoppm (poppler). pdfinfo and tesseract are
optional; absence degrades gracefully and is recorded in `uncertainties`.

Usage:
    python pdf_extract.py INPUT.pdf --out OUTDIR [--ocr] [--ocr-lang eng]
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

XHTML = "{http://www.w3.org/1999/xhtml}"
CHANGE_LOG = []


def log_change(msg):
    CHANGE_LOG.append(msg)


def which(tool):
    return shutil.which(tool)


def run(cmd, timeout=300):
    """Run command, return (ok, stdout_bytes, stderr_text). Never raises."""
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout)
        return p.returncode == 0, p.stdout, p.stderr.decode("utf-8", "replace")
    except Exception as e:  # missing binary, timeout, ...
        return False, b"", str(e)


# ---------------------------------------------------------------- probe ----

def probe_pdf(path, uncertainties):
    info = {"encrypted": False, "page_count": None, "tool": None}
    if which("pdfinfo"):
        ok, out, err = run(["pdfinfo", "-enc", "UTF-8", path])
        if ok:
            info["tool"] = "pdfinfo"
            for line in out.decode("utf-8", "replace").splitlines():
                if line.startswith("Pages:"):
                    info["page_count"] = int(line.split(":", 1)[1].strip())
                if line.startswith("Encrypted:") and "yes" in line.lower():
                    info["encrypted"] = True
        else:
            uncertainties.append(
                "pdfinfo failed on input (%s); fell back to page counting via pdftotext."
                % err.strip()[:200])
    if info["page_count"] is None:
        ok, out, err = run(["pdftotext", "-enc", "UTF-8", path, "-"])
        if not ok:
            info["encrypted"] = True
            uncertainties.append(
                "pdftotext could not open the file; PDF may be encrypted or corrupt: %s"
                % err.strip()[:200])
            return info
        text = out.decode("utf-8", "replace")
        n = text.count("\f")
        info["page_count"] = n if n > 0 else (1 if text.strip() else 0)
        info["tool"] = "pdftotext-formfeed"
        log_change("page count derived from form-feed characters (pdfinfo unavailable)")
    return info


# ------------------------------------------------------------- word bbox ----

def page_words(pdf_path, page_no):
    """Return (width, height, [word...]) using pdftotext -bbox-layout."""
    ok, out, err = run(["pdftotext", "-enc", "UTF-8", "-f", str(page_no),
                        "-l", str(page_no), "-bbox-layout", pdf_path, "-"])
    if not ok:
        return None, None, []
    try:
        root = ET.fromstring(out.decode("utf-8", "replace"))
    except ET.ParseError:
        return None, None, []
    width = height = None
    words = []
    for pg in root.iter(XHTML + "page"):
        width = float(pg.get("width", "0") or 0)
        height = float(pg.get("height", "0") or 0)
        for w in pg.iter(XHTML + "word"):
            words.append({
                "x0": float(w.get("xMin")), "y0": float(w.get("yMin")),
                "x1": float(w.get("xMax")), "y1": float(w.get("yMax")),
                "t": (w.text or ""),
            })
    return width, height, words


# --------------------------------------------------------- header/footer ----

def detect_artifacts(pages_words):
    """Margin-band strings repeated across >=30% of pages => header/footer."""
    freq = {}
    seen_pages = len(pages_words)
    for _, ph, words in pages_words:
        if not ph:
            continue
        band = set()
        for w in words:
            if w["y1"] < 0.075 * ph or w["y0"] > 0.935 * ph:
                band.add(re.sub(r"\s+", " ", w["t"].strip()))
        for t in band:
            if t:
                freq[t] = freq.get(t, 0) + 1
    cutoff = max(3, int(0.3 * seen_pages))
    artifacts = {t for t, c in freq.items() if c >= cutoff and len(t) < 120}
    if artifacts:
        log_change("header/footer artifacts removed: %d repeated margin strings"
                   % len(artifacts))
    return artifacts


# ----------------------------------------------------------------- lines ----

def words_to_lines(words, artifacts, page_h):
    body = [w for w in words
            if w["t"].strip() and w["t"].strip() not in artifacts
            and not (w["y1"] < 0.075 * page_h or w["y0"] > 0.935 * page_h)]
    body.sort(key=lambda w: (w["y0"], w["x0"]))
    lines = []
    for w in body:
        wh = max(w["y1"] - w["y0"], 1.0)
        best, best_ov = None, 0.0
        for ln in lines:
            if ln["y1"] < w["y0"] - 0.5 * wh:
                continue  # line ended above this word
            ov = min(ln["y1"], w["y1"]) - max(ln["y0"], w["y0"])
            if ov > best_ov:
                best, best_ov = ln, ov
        if best is not None and best_ov > 0.5 * wh:
            best["words"].append(w)
            best["y0"] = min(best["y0"], w["y0"]); best["y1"] = max(best["y1"], w["y1"])
            best["x0"] = min(best["x0"], w["x0"]); best["x1"] = max(best["x1"], w["x1"])
            best["h"] = best["y1"] - best["y0"]
        else:
            lines.append({"words": [w], "x0": w["x0"], "y0": w["y0"],
                          "x1": w["x1"], "y1": w["y1"], "h": w["y1"] - w["y0"]})
    for ln in lines:
        ln["words"].sort(key=lambda w: w["x0"])
        widths = [x["x1"] - x["x0"] for x in ln["words"] if x["x1"] > x["x0"]]
        ln["medw"] = sorted(widths)[len(widths) // 2] if widths else 5.0
    return lines


def big_gaps(ln, thresh):
    """Wide intra-line gaps (column gutters / table cell separators)."""
    gaps = []
    prev = None
    for w in ln["words"]:
        if prev is not None:
            g = w["x0"] - prev["x1"]
            if g > thresh:
                gaps.append((prev["x1"], w["x0"]))
        prev = w
    return gaps


def line_text(ln, split_thresh=None):
    """Join words; ' || ' marks wide gaps when split_thresh given."""
    words = ln["words"]
    if not words:
        return ""
    parts = [words[0]["t"]]
    prev = words[0]
    for w in words[1:]:
        gap = w["x0"] - prev["x1"]
        if split_thresh and gap > split_thresh:
            parts.append(" || ")
        else:
            parts.append(" ")
        parts.append(w["t"])
        prev = w
    return "".join(parts)


# ----------------------------------------------------------------- tables ----

def find_table_groups(lines, tgap, page_w):
    """Return set of line ids belonging to table regions."""
    order = sorted(range(len(lines)), key=lambda i: (lines[i]["y0"], lines[i]["x0"]))
    table_ids = set()
    group, holes = [], 0
    prev_y1 = None
    for i in order:
        ln = lines[i]
        gaps = big_gaps(ln, tgap)
        cand = len(gaps) >= 2 and (ln["x1"] - ln["x0"]) < 0.9 * page_w
        near = prev_y1 is not None and ln["y0"] - prev_y1 < 2.2 * ln["h"]
        if cand and (near or not group):
            group.append(i); holes = 0
            prev_y1 = ln["y1"]
        elif group and near and holes < 1:
            holes += 1  # tolerate one non-conforming line inside a group
            prev_y1 = ln["y1"]
        else:
            _flush_table_group(group, lines, tgap, table_ids)
            group = [i] if cand else []
            holes = 0
            prev_y1 = ln["y1"] if cand else None
    _flush_table_group(group, lines, tgap, table_ids)
    return table_ids


def _flush_table_group(group, lines, tgap, table_ids):
    if len(group) < 3:
        return
    # require at least one line with >=3 wide gaps (excludes 3-column body text)
    if not any(len(big_gaps(lines[i], tgap)) >= 3 for i in group):
        return
    x0s = [lines[i]["x0"] for i in group]
    if max(x0s) - min(x0s) > 140:  # very ragged left edges => probably not a table
        return
    table_ids.update(group)


def table_to_markdown(table_lines, split_thresh):
    rows = []
    for ln in table_lines:
        t = line_text(ln, split_thresh)
        rows.append([c.strip() for c in t.split(" || ")])
    if not rows:
        return ""
    ncol = max(len(r) for r in rows)
    rows = [r + [""] * (ncol - len(r)) for r in rows]
    md = ["| " + " | ".join(rows[0]) + " |", "|" + "---|" * ncol]
    md += ["| " + " | ".join(r) + " |" for r in rows[1:]]
    return "\n".join(md)


# --------------------------------------------------------------- segments ----

RE_HEAD_NUM = re.compile(r"^(\d+\.){0,4}\d*\s+[A-ZA-Za-z(]")
RE_CAPTION = re.compile(r"^(figure|fig\.?|table|scheme|chart|algorithm|图|表)\s*[\dIVX]+", re.I)
RE_EQNUM = re.compile(r"\((\d+[a-z]?(\.\d+)?)\)\s*$")
RE_REFHEAD = re.compile(r"^(references|bibliography|参考文献)\s*$", re.I)
RE_REFITEM = re.compile(r"^(\[\d+\]|\d+\.\s)")
MATH_CHARS = set("∑∫∏√∞∂∇±×÷≈≠≤≥∈∉⊂⊃∪∩αβγδεζηθικλμνξοπρστυφχψωΓΔΘΛΞΠΣΦΨΩ")


def split_segments(lines, skip_ids, split_thresh):
    """Split lines at wide gaps -> single-column segments with hints."""
    segs = []
    for i, ln in enumerate(lines):
        if i in skip_ids:
            continue
        words = ln["words"]
        start = 0
        cuts = [j for j in range(1, len(words))
                if words[j]["x0"] - words[j - 1]["x1"] > split_thresh]
        for j in cuts + [len(words)]:
            ws = words[start:j]
            if ws:
                t = " ".join(w["t"] for w in ws)
                segs.append({"words": ws, "text": t,
                             "x0": ws[0]["x0"], "y0": ln["y0"],
                             "x1": ws[-1]["x1"], "y1": ln["y1"],
                             "h": ln["h"]})
            start = j
    for s in segs:
        t = s["text"].strip()
        if re.match(r"^\(\d+[a-z]?\)$", t):
            s["hint"] = "eqno"
        elif len(t) < 95 and (RE_HEAD_NUM.match(t) or RE_REFHEAD.match(t)
                              or t.lower() in KNOWN_HEADS):
            s["hint"] = "heading"
        elif RE_CAPTION.match(t):
            s["hint"] = "caption"
        else:
            s["hint"] = None
    return segs


KNOWN_HEADS = {"abstract", "introduction", "conclusion", "conclusions",
               "acknowledgements", "acknowledgments", "appendix", "summary",
               "discussion", "references", "bibliography", "摘要", "参考文献"}


def segments_to_blocks(segs):
    segs = sorted(segs, key=lambda s: (s["y0"], s["x0"]))
    blocks = []
    for s in segs:
        if s["hint"] == "eqno":
            # equation number at right margin: attach to row-mate block
            for b in reversed(blocks[-3:]):
                if s["y0"] <= b["y1"] and s["y1"] >= b["y0"] and s["x0"] > b["x1"]:
                    b["segs"].append(s)
                    b["_has_eqno"] = True
                    b["x1"] = max(b["x1"], s["x1"])
                    break
            else:
                blocks.append(_new_block(s))
            continue
        if s["hint"] == "heading":
            blocks.append(_new_block(s))
            continue
        merged = False
        if blocks and blocks[-1]["hint"] != "heading":
            b = blocks[-1]
            vgap = s["y0"] - b["y1"]
            hoverlap = min(b["x1"], s["x1"]) - max(b["x0"], s["x0"])
            aligned = hoverlap > 0.5 or abs(s["x0"] - b["x0"]) < 25
            caption_ctx = b["hint"] == "caption" or s["hint"] == "caption"
            if 0 <= vgap < (2.0 if caption_ctx else 1.6) * max(b["h"], s["h"], 1) \
                    and (aligned or caption_ctx and hoverlap > -20):
                b["segs"].append(s)
                b["x0"] = min(b["x0"], s["x0"]); b["x1"] = max(b["x1"], s["x1"])
                b["y1"] = s["y1"]; b["h"] = b["y1"] - b["y0"]
                if s["hint"] == "caption":
                    b["hint"] = "caption"
                merged = True
        if not merged:
            blocks.append(_new_block(s))
    return blocks


def _new_block(s):
    return {"segs": [s], "hint": s["hint"],
            "x0": s["x0"], "y0": s["y0"], "x1": s["x1"], "y1": s["y1"],
            "h": s["h"]}


# --------------------------------------------------------------- XY-cut ----

def xy_cut(blocks, depth=0):
    """Recursive XY-cut: returns blocks in reading order."""
    if len(blocks) <= 1 or depth > 8:
        return sorted(blocks, key=lambda b: (b["y0"], b["x0"]))
    by_y = sorted(blocks, key=lambda b: b["y0"])
    gaps = []
    cur_max = by_y[0]["y1"]
    for i in range(1, len(by_y)):
        if by_y[i]["y0"] > cur_max:
            gaps.append((cur_max, by_y[i]["y0"]))
        cur_max = max(cur_max, by_y[i]["y1"])
    for g0, g1 in gaps:
        if g1 - g0 < 4:
            continue
        above = [b for b in blocks if b["y1"] <= g0 + 0.5]
        below = [b for b in blocks if b["y0"] >= g1 - 0.5]
        if above and below and len(above) + len(below) == len(blocks):
            return xy_cut(above, depth + 1) + xy_cut(below, depth + 1)
    by_x = sorted(blocks, key=lambda b: b["x0"])
    rx0 = by_x[0]["x0"]; rx1 = max(b["x1"] for b in by_x)
    cur_max = by_x[0]["x1"]
    vgaps = []
    for i in range(1, len(by_x)):
        if by_x[i]["x0"] > cur_max:
            vgaps.append((cur_max, by_x[i]["x0"]))
        cur_max = max(cur_max, by_x[i]["x1"])
    best = max(vgaps, key=lambda g: g[1] - g[0], default=None)
    if best and best[1] - best[0] > 0.04 * (rx1 - rx0):
        left = [b for b in blocks if b["x1"] <= best[0] + 0.5]
        right = [b for b in blocks if b["x0"] >= best[1] - 0.5]
        if left and right and len(left) + len(right) == len(blocks):
            return xy_cut(left, depth + 1) + xy_cut(right, depth + 1)
    return sorted(blocks, key=lambda b: (b["y0"], b["x0"]))


# -------------------------------------------------------------- classify ----

def classify_block(block):
    text = "\n".join(s["text"] for s in block["segs"]).strip()
    nlines = len(block["segs"])
    btype, level, flags = "paragraph", None, []
    if block["hint"] == "caption" or RE_CAPTION.match(text):
        btype = "caption"
    elif block["hint"] == "heading":
        btype = "heading"
        m = re.match(r"^((\d+\.)+)", text)
        level = m.group(1).count(".") if m else 1
    elif nlines <= 2 and len(text) < 60 and text.isupper() \
            and any(len(w) >= 3 and w.isalpha() for w in text.split()):
        btype, level = "heading", 1
        flags.append("heading-uncertain")
    elif block.get("_has_eqno") or RE_EQNUM.search(text) or (
            sum(1 for c in text if c in MATH_CHARS) >= 2 and nlines <= 4):
        btype = "equation"
        m = RE_EQNUM.search(text)
        if m:
            flags.append("eqno:" + m.group(1))
        if any(c in MATH_CHARS for c in text):
            flags.append("unicode-math-check-glyphs")
    return btype, level, text, flags


def repair_hyphenation(blocks):
    n = 0
    for i in range(len(blocks) - 1):
        a, b = blocks[i], blocks[i + 1]
        if a.get("type") == b.get("type") == "paragraph":
            if a["text"].rstrip().endswith("-") and b["text"].lstrip()[:1].islower():
                a["text"] = a["text"].rstrip()[:-1] + b["text"].lstrip()
                b["_merged"] = True
                n += 1
    if n:
        log_change("hyphenation repaired across %d block boundary(ies)" % n)
    return [b for b in blocks if not b.get("_merged")]


# ------------------------------------------------------------------- OCR ----

def ocr_page(pdf_path, page_no, outdir, lang, uncertainties):
    """Render page and OCR it. Returns text or None."""
    if not (which("pdftoppm") and which("tesseract")):
        uncertainties.append(
            "page %d: no text layer and OCR unavailable (need pdftoppm+tesseract)"
            % page_no)
        return None
    prefix = os.path.join(outdir, "_ocr_p%d" % page_no)
    ok, _, err = run(["pdftoppm", "-f", str(page_no), "-l", str(page_no),
                      "-r", "300", "-gray", "-png", pdf_path, prefix])
    if not ok:
        uncertainties.append("page %d: pdftoppm render failed: %s"
                             % (page_no, err.strip()[:150]))
        return None
    pngs = [f for f in os.listdir(outdir)
            if f.startswith(os.path.basename(prefix)) and f.endswith(".png")]
    if not pngs:
        return None
    png = os.path.join(outdir, sorted(pngs)[-1])
    ok, out, err = run(["tesseract", png, "stdout", "-l", lang, "--psm", "3"])
    try:
        os.remove(png)
    except OSError:
        pass
    if not ok:
        uncertainties.append("page %d: tesseract failed: %s"
                             % (page_no, err.strip()[:150]))
        return None
    log_change("page %d: OCR fallback used (300 dpi, tesseract, lang=%s)"
               % (page_no, lang))
    return out.decode("utf-8", "replace")


# ------------------------------------------------------------------ main ----

def parse(pdf_path, outdir, use_ocr=False, ocr_lang="eng"):
    os.makedirs(outdir, exist_ok=True)
    uncertainties, blocks_all, pages_meta = [], [], []
    sections, tables, equations = [], [], []

    info = probe_pdf(pdf_path, uncertainties)
    if info["encrypted"] and not info["page_count"]:
        doc = {"source_file": os.path.basename(pdf_path), "status": "failed",
               "reason": "encrypted-or-corrupt", "pages": [], "blocks": [],
               "sections": [], "tables": [], "equations": [],
               "uncertainties": uncertainties, "change_log": CHANGE_LOG}
        _emit(doc, outdir)
        return doc

    npages = info["page_count"] or 0
    pages_words = [page_words(pdf_path, p) for p in range(1, npages + 1)]
    artifacts = detect_artifacts(pages_words)

    in_refs = False
    for p, (w, h, words) in enumerate(pages_words, start=1):
        text_layer = "digital"
        if len(words) < 10:
            if use_ocr:
                ocr_text = ocr_page(pdf_path, p, outdir, ocr_lang, uncertainties)
                if ocr_text and ocr_text.strip():
                    blk = {"id": "p%d-b1" % p, "page": p, "bbox": None,
                           "type": "paragraph", "text": ocr_text.strip(),
                           "provenance": "ocr",
                           "flags": ["ocr-unverified", "needs_review"]}
                    blocks_all.append(blk)
                    pages_meta.append({"page": p, "width": w, "height": h,
                                       "text_layer": "ocr",
                                       "block_ids": [blk["id"]]})
                    continue
            uncertainties.append(
                "page %d: no usable text layer (scanned or image-only)" % p)
            pages_meta.append({"page": p, "width": w, "height": h,
                               "text_layer": "none", "block_ids": []})
            continue

        lines = words_to_lines(words, artifacts, h or 1)
        med_h = sorted(l["h"] for l in lines)[len(lines) // 2] if lines else 10
        split_thresh = max(14.0, 1.8 * med_h)
        tgap = max(8.0, 1.2 * med_h)

        table_ids = find_table_groups(lines, tgap, w or 1)
        segs = split_segments(lines, table_ids, split_thresh)
        raw_blocks = segments_to_blocks(segs)

        # table line groups -> table blocks (positioned at group bbox)
        tlines = sorted((lines[i] for i in table_ids),
                        key=lambda l: (l["y0"], l["x0"]))
        if tlines:
            tb = {"segs": [], "hint": "table",
                  "x0": min(l["x0"] for l in tlines),
                  "y0": min(l["y0"] for l in tlines),
                  "x1": max(l["x1"] for l in tlines),
                  "y1": max(l["y1"] for l in tlines),
                  "h": 0, "_table_lines": tlines}
            raw_blocks.append(tb)

        ordered = xy_cut(raw_blocks)
        page_block_ids = []
        for j, b in enumerate(ordered, start=1):
            bid = "p%d-b%d" % (p, j)
            if b.get("hint") == "table":
                tl = b["_table_lines"]
                text = "\n".join(line_text(l, tgap) for l in tl)
                blk = {"id": bid, "page": p,
                       "bbox": [round(b["x0"], 1), round(b["y0"], 1),
                                round(b["x1"], 1), round(b["y1"], 1)],
                       "type": "table", "text": text,
                       "provenance": "text-layer", "flags": ["needs_review"]}
                tables.append({"block_id": bid, "page": p,
                               "markdown": table_to_markdown(tl, tgap),
                               "needs_review": True})
            else:
                btype, level, text, flags = classify_block(b)
                if w and (b["x1"] < 0.06 * w or b["x0"] > 0.94 * w):
                    flags.append("margin-note")
                blk = {"id": bid, "page": p,
                       "bbox": [round(b["x0"], 1), round(b["y0"], 1),
                                round(b["x1"], 1), round(b["y1"], 1)],
                       "type": btype, "text": text,
                       "provenance": "text-layer", "flags": flags}
                if level:
                    blk["level"] = level
                if btype == "heading" and "margin-note" not in flags:
                    sec = {"title": text.replace("\n", " ").strip(),
                           "level": level or 1, "page": p, "block_id": bid}
                    if "heading-uncertain" in flags:
                        sec["uncertain"] = True
                    sections.append(sec)
                    if RE_REFHEAD.match(text.strip()):
                        in_refs = True
                elif btype == "equation":
                    eq = {"block_id": bid, "page": p, "text": text}
                    m = RE_EQNUM.search(text)
                    if m:
                        eq["number"] = m.group(1)
                    equations.append(eq)
                if in_refs and btype == "paragraph" and RE_REFITEM.match(text):
                    blk["type"] = "reference"
            blocks_all.append(blk)
            page_block_ids.append(bid)
        pages_meta.append({"page": p, "width": w, "height": h,
                           "text_layer": text_layer, "block_ids": page_block_ids})

    blocks_all = repair_hyphenation(blocks_all)
    n_ocr = sum(1 for m in pages_meta if m["text_layer"] == "ocr")
    n_none = sum(1 for m in pages_meta if m["text_layer"] == "none")
    doc = {
        "source_file": os.path.basename(pdf_path),
        "page_count": npages,
        "status": "partial" if (n_none or n_ocr) else "success",
        "pages": pages_meta,
        "sections": sections,
        "blocks": blocks_all,
        "tables": tables,
        "equations": equations,
        "counts": {"blocks": len(blocks_all), "sections": len(sections),
                   "tables": len(tables), "equations": len(equations),
                   "pages_without_text_layer": n_none, "pages_ocr": n_ocr},
        "uncertainties": uncertainties,
        "change_log": CHANGE_LOG,
    }
    _emit(doc, outdir)
    return doc


def _emit(doc, outdir):
    with open(os.path.join(outdir, "document.json"), "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
    lines = ["# %s" % doc.get("source_file", "document"), ""]
    for b in doc.get("blocks", []):
        t = b["type"]
        if t == "heading":
            lines.append("\n%s %s\n" % ("#" * min(1 + b.get("level", 1), 6),
                                        b["text"].replace("\n", " ")))
        elif t == "table":
            lines.append("<!-- table block %s page %s -->\n%s\n"
                         % (b["id"], b["page"], b["text"]))
        elif t == "equation":
            lines.append("$$ %s $$\n" % b["text"].replace("\n", " "))
        else:
            lines.append(b["text"] + "\n")
    with open(os.path.join(outdir, "document.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def main():
    ap = argparse.ArgumentParser(description="Layout-aware scientific PDF parser")
    ap.add_argument("pdf")
    ap.add_argument("--out", default="parsed")
    ap.add_argument("--ocr", action="store_true",
                    help="OCR pages that have no text layer (needs tesseract)")
    ap.add_argument("--ocr-lang", default="eng")
    a = ap.parse_args()
    doc = parse(a.pdf, a.out, use_ocr=a.ocr, ocr_lang=a.ocr_lang)
    print(json.dumps({"status": doc["status"],
                      "page_count": doc.get("page_count"),
                      "counts": doc.get("counts"),
                      "uncertainties": len(doc["uncertainties"])},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
