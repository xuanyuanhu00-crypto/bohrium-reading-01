"""pdf_layout.py — engine-agnostic layout/structure layer (reference implementation).

Pure Python, stdlib only. This file contains the deterministic "intelligence":
column detection, header/footer separation, spanner classification, reading-order
correction, heading detection and section hierarchy. It never reads a PDF itself;
any extractor (PyMuPDF / pdfplumber / pdfminer / harness pdf-text-tool) produces a
flat list of :class:`Block` and this module turns it into ordered, structured data.

Run the self-test:
    python scripts/pdf_layout.py
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Iterable, Optional, Sequence, Tuple

Number = float


# --------------------------------------------------------------------------- #
# Data model
# --------------------------------------------------------------------------- #

@dataclass
class Block:
    id: str
    page: int
    bbox: Tuple[Number, Number, Number, Number]  # x0, y0, x1, y1 (top-left origin)
    text: str
    kind: str = "body"            # body|heading|caption|footnote|reference|table|formula|header|footer|title|author|abstract|other
    font_size: Optional[Number] = None
    bold: Optional[bool] = None
    italic: Optional[bool] = None
    status: str = "exact"
    column: Optional[int] = None  # 0=full-width spanner, 1..N=column index (1-based)
    order: int = -1
    note: str = ""

    @property
    def x0(self) -> Number: return self.bbox[0]
    @property
    def y0(self) -> Number: return self.bbox[1]
    @property
    def x1(self) -> Number: return self.bbox[2]
    @property
    def y1(self) -> Number: return self.bbox[3]
    @property
    def cx(self) -> Number: return (self.x0 + self.x1) / 2.0
    @property
    def cy(self) -> Number: return (self.y0 + self.y1) / 2.0
    @property
    def width(self) -> Number: return self.x1 - self.x0


@dataclass
class PageLayout:
    columns: int = 1
    gutters: list = field(default_factory=list)      # list of [g0, top, g1, bottom]
    confidence: float = 0.0
    method: str = "x0-clustering"
    col_ranges: list = field(default_factory=list)   # [(x0, x1)] per column, left->right (may overlap)
    col_widths: list = field(default_factory=list)   # median member width per column
    x0_centers: list = field(default_factory=list)   # cluster left-edge centers, left->right
    main_column: int = 1                             # 1-based index of the main (widest typical) column


def _body_only(blocks: Sequence[Block]) -> list[Block]:
    return [b for b in blocks if b.kind not in ("header", "footer")]


# --------------------------------------------------------------------------- #
# Header / footer separation
# --------------------------------------------------------------------------- #

def header_footer_filter(
    blocks: Sequence[Block],
    page_height: Number,
    top_frac: Number = 0.07,
    bottom_frac: Number = 0.07,
) -> Tuple[list[Block], list[Block]]:
    """Split into (body, marginalia).

    A block is marginalia (header/footer) only if it sits in the top or bottom
    band AND is visually small (font size not above the page's body median, or
    short). Titles/abstracts are large or long and therefore stay in body.
    """
    if not blocks:
        return [], []

    top_band = page_height * top_frac
    bottom_band = page_height * (1.0 - bottom_frac)

    sizes = [b.font_size for b in blocks if b.font_size is not None]
    median = sorted(sizes)[len(sizes) // 2] if sizes else None

    body: list[Block] = []
    marginalia: list[Block] = []
    for b in blocks:
        in_band = (b.y1 < top_band) or (b.y0 > bottom_band)
        small = (
            (b.font_size is not None and median is not None and b.font_size <= median * 1.1)
            or (b.font_size is None and len(b.text) < 80)
        )
        if in_band and small:
            b.kind = "footer" if b.y0 > bottom_band else "header"
            marginalia.append(b)
        else:
            body.append(b)
    return body, marginalia


# --------------------------------------------------------------------------- #
# Column detection
# --------------------------------------------------------------------------- #

def _merge_intervals(intervals: Sequence[Tuple[Number, Number]]) -> list[Tuple[Number, Number]]:
    merged: list[Tuple[Number, Number]] = []
    for lo, hi in sorted(intervals):
        if not merged or lo > merged[-1][1]:
            merged.append((lo, hi))
        else:
            merged[-1] = (merged[-1][0], max(merged[-1][1], hi))
    return merged


def detect_gutters_from_words(
    words: Sequence,
    page_width: Number,
    min_gutter: Number = 4.0,
    empty_frac: Number = 0.25,
    min_side_fraction: Number = 0.3,
    margin_frac: Number = 0.04,
) -> list[Tuple[Number, Number]]:
    """Find column gutters via word-level ink-extent projection.

    Each x-bin's "ink extent" is the vertical span of words covering it. A true
    column gutter is a run of bins whose ink extent is a small fraction of the
    page's text extent — this tolerates a single stray word (footer DOI, page
    number) crossing the boundary, which defeats naive zero-ink gap detection.
    words: dicts with x0/x1/top/bottom keys (pdfplumber) or 4-tuples.
    """
    def get(w, k, i):
        return w[k] if isinstance(w, dict) else w[i]

    if not words:
        return []
    top = min(get(w, "top", 2) for w in words)
    bottom = max(get(w, "bottom", 3) for w in words)
    extent = max(bottom - top, 1e-6)
    width = max(int(page_width) + 2, 1)

    lo: list[Optional[Number]] = [None] * width
    hi: list[Optional[Number]] = [None] * width
    for w in words:
        a = max(0, int(get(w, "x0", 0)))
        b = min(width - 1, int(get(w, "x1", 1)) + 1)
        t, bo = get(w, "top", 2), get(w, "bottom", 3)
        for x in range(a, b):
            if lo[x] is None or t < lo[x]:
                lo[x] = t
            if hi[x] is None or bo > hi[x]:
                hi[x] = bo

    def is_empty(x: int) -> bool:
        return lo[x] is None or (hi[x] - lo[x]) < empty_frac * extent

    def _side_extent(cond) -> Number:
        ys = [(get(w, "top", 2), get(w, "bottom", 3)) for w in words if cond(w)]
        if not ys:
            return 0.0
        return max(b for _, b in ys) - min(t for t, _ in ys)

    # Maximal empty-bin runs of sufficient width, interior to the side margins.
    runs: list[Tuple[Number, Number]] = []
    run_start: Optional[int] = None
    for x in range(width):
        if is_empty(x):
            if run_start is None:
                run_start = x
        else:
            if run_start is not None and x - run_start >= min_gutter:
                runs.append((float(run_start), float(x)))
            run_start = None
    if run_start is not None and width - run_start >= min_gutter:
        runs.append((float(run_start), float(width)))

    margin = margin_frac * page_width
    accepted: list[Tuple[Number, Number]] = []
    for g0, g1 in runs:
        if g0 < margin or g1 > page_width - margin:
            continue  # side margins are not column gutters
        left_ok = _side_extent(lambda w: get(w, "x1", 1) <= g0) >= min_side_fraction * extent
        right_ok = _side_extent(lambda w: get(w, "x0", 0) >= g1) >= min_side_fraction * extent
        if left_ok and right_ok:
            accepted.append((g0, g1))
    return accepted


def detect_columns(
    blocks: Sequence[Block],
    page_width: Number,
    x0_gap: Number = 40.0,
    min_cluster_lines: int = 3,
    min_gutter: Number = 5.0,
    wide_threshold: Number = 0.72,
) -> PageLayout:
    """Detect columns by clustering the left edges (x0) of non-spanner blocks.

    Full-width spanner blocks are excluded first (width > wide_threshold of the
    page text width). Justified/ragged text in one column shares a single
    left-edge cluster; genuine columns and narrow sidebars form separate x0
    clusters even when the physical whitespace gutter is only a few points
    wide — the failure mode of pure whitespace-gap detection on PLOS-style
    sidebar pages.
    """
    body = _body_only(blocks)
    if len(body) < 2 * min_cluster_lines:
        return PageLayout(columns=1, confidence=0.9)

    xs0 = min(b.x0 for b in body)
    xs1 = max(b.x1 for b in body)
    text_width = xs1 - xs0
    if text_width <= 0:
        return PageLayout(columns=1, confidence=0.9)

    narrow = [b for b in body if b.width <= wide_threshold * text_width]
    if len(narrow) < 2 * min_cluster_lines:
        return PageLayout(columns=1, confidence=0.85)

    pts = sorted(b.x0 for b in narrow)
    clusters: list[list[Number]] = [[pts[0]]]
    for x in pts[1:]:
        if x - clusters[-1][-1] <= x0_gap:
            clusters[-1].append(x)
        else:
            clusters.append([x])
    clusters = [c for c in clusters if len(c) >= min_cluster_lines]
    if len(clusters) < 2:
        return PageLayout(columns=1, confidence=0.85)

    centers = [sorted(c)[len(c) // 2] for c in clusters]
    members: list[list[Block]] = [[] for _ in centers]
    for b in narrow:
        idx = min(range(len(centers)), key=lambda i: abs(b.x0 - centers[i]))
        members[idx].append(b)
    order = sorted(range(len(centers)), key=lambda i: centers[i])
    col_ranges = [(min(b.x0 for b in members[i]), max(b.x1 for b in members[i])) for i in order]
    col_widths = [_median([b.width for b in members[i]]) or 0.0 for i in order]
    x0_centers = [centers[i] for i in order]

    top = min(b.y0 for b in body)
    bottom = max(b.y1 for b in body)
    gutters = [[a1, top, b0, bottom] for (a0, a1), (b0, b1) in zip(col_ranges, col_ranges[1:])]

    # The main column is the one with the largest *typical* (median) width,
    # so a single long sidebar line cannot masquerade as the main flow.
    main_idx = max(range(len(col_widths)), key=lambda i: col_widths[i]) + 1
    n_cols = min(len(col_ranges), 4)
    confidence = 0.9 if n_cols == 2 else 0.8
    return PageLayout(columns=n_cols, gutters=gutters, confidence=confidence,
                      col_ranges=col_ranges, col_widths=col_widths,
                      x0_centers=x0_centers, main_column=main_idx)


# --------------------------------------------------------------------------- #
# Spanner classification & column assignment
# --------------------------------------------------------------------------- #

def assign_columns(blocks: Sequence[Block], layout: PageLayout,
                   wide_threshold: Number = 0.72) -> None:
    """Mutate each block's .column: 0=spanner, 1..N=column index (1-based)."""
    body = _body_only(blocks)
    if layout.columns == 1 or not layout.col_ranges:
        for b in body:
            b.column = 0
        return

    text_width = max(b.x1 for b in body) - min(b.x0 for b in body)
    centers = layout.x0_centers

    def _spans(b: Block) -> bool:
        return any(b.x0 < g[0] - 1.0 and b.x1 > g[2] + 1.0 for g in layout.gutters)

    for b in body:
        if b.width > wide_threshold * text_width:
            b.column = 0
            continue
        if len(centers) > 1 and not _spans(b):
            # x0 clustering: assign to the nearest left-edge cluster. Robust
            # even when column x-ranges overlap (long sidebar lines).
            b.column = min(range(len(centers)), key=lambda i: abs(b.x0 - centers[i])) + 1
            continue
        # Fallback: center-of-block within column ranges, then nearest range.
        best, best_dist = 1, None
        for idx, (lo, hi) in enumerate(layout.col_ranges, start=1):
            if lo - 1.0 <= b.cx <= hi + 1.0:
                best = idx
                best_dist = 0.0
                break
            dist = min(abs(b.cx - lo), abs(b.cx - hi))
            if best_dist is None or dist < best_dist:
                best, best_dist = idx, dist
        b.column = best


# --------------------------------------------------------------------------- #
# Reading order
# --------------------------------------------------------------------------- #

def page_reading_order(blocks: Sequence[Block], layout: PageLayout,
                       main_ratio: Number = 0.55) -> list[Block]:
    """Return body blocks in corrected reading order.

    Single column: (y0, x0). Symmetric multi-column: columns left-to-right,
    each top-to-bottom, spanners merged into the first column's flow by y.
    Asymmetric layout (a column narrower than main_ratio x the main column,
    e.g. a PLOS sidebar): the main column's flow comes first, then the narrow
    margin column(s), left-to-right — sidebars never interrupt the main flow.
    """
    body = _body_only(blocks)
    if layout.columns == 1:
        return sorted(body, key=lambda b: (b.y0, b.x0))

    spanners = [b for b in body if b.column == 0]
    columns: dict[int, list[Block]] = {}
    for b in body:
        if b.column not in (0, None):
            columns.setdefault(b.column, []).append(b)
    if not columns:
        return sorted(body, key=lambda b: (b.y0, b.x0))

    widths = {i: layout.col_widths[i - 1] for i in columns if 0 < i <= len(layout.col_widths)}
    main = layout.main_column if layout.main_column in columns else (
        max(widths, key=widths.get) if widths else min(columns))
    main_w = widths.get(main, 0.0)
    asymmetric = main_w > 0 and any(w < main_ratio * main_w for i, w in widths.items() if i != main)
    if asymmetric:
        seq = [main] + [i for i in sorted(columns) if i != main]
    else:
        seq = sorted(columns)

    ordered: list[Block] = []
    for pos, idx in enumerate(seq):
        col_blocks = sorted(columns[idx], key=lambda b: (b.y0, b.x0))
        if pos == 0:
            ordered.extend(sorted(col_blocks + spanners, key=lambda b: (b.y0, b.x0)))
        else:
            ordered.extend(col_blocks)
    return ordered


# --------------------------------------------------------------------------- #
# Heading detection & section hierarchy
# --------------------------------------------------------------------------- #

_HEADING_RE = __import__("re").compile(
    r"^\s*(?:(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:\.(\d+))?\.?|[A-Z]{1,3}\.)\s+"
)
_KNOWN_TITLES = {
    "abstract", "introduction", "conclusion", "conclusions", "references",
    "acknowledgment", "acknowledgements", "appendix", "results", "discussion",
    "methods", "methodology", "experimental", "related work",
}


def _median(values: Sequence[Number]) -> Optional[Number]:
    if not values:
        return None
    s = sorted(values)
    return s[len(s) // 2]


def detect_headings(blocks: Sequence[Block]) -> None:
    """Mark heading blocks in place (kind -> heading/title, note -> level)."""
    body = _body_only(blocks)
    sizes = [b.font_size for b in body if b.font_size is not None]
    median = _median(sizes)
    max_size = max(sizes) if sizes else None

    for b in body:
        text = b.text.strip()
        if not text:
            continue
        m = _HEADING_RE.match(text)
        numbered = bool(m)
        low = text.lower().rstrip(".")
        known = low in _KNOWN_TITLES
        big = median is not None and b.font_size is not None and b.font_size >= median * 1.15
        short_bold = b.bold and len(text) <= 80 and not text.endswith((".", ",", ";", ":"))

        if known:
            b.kind = "heading"
            b.note = "level=1"
        elif numbered:
            b.kind = "heading"
            dots = [g for g in m.groups() if g is not None]
            b.note = f"level={max(1, len(dots))}"
        elif big and (len(text) <= 100 or b.bold):
            if max_size is not None and b.font_size == max_size and b.bold:
                b.kind = "title"
                b.note = "level=0"
            else:
                b.kind = "heading"
                b.note = "level=1"
        elif short_bold:
            # Bold short line not obviously numbered/titled: low-confidence heading.
            b.kind = "heading"
            b.note = "level=1;confidence=low"


def build_sections(blocks: Sequence[Block]) -> list[dict]:
    """Build the section tree from blocks already tagged by detect_headings."""
    body = _body_only(blocks)
    ordered = sorted(body, key=lambda b: (b.page, b.order, b.y0, b.x0))

    headings: list[Block] = []
    for b in ordered:
        if b.kind == "heading":
            headings.append(b)

    sections: list[dict] = []
    stack: list[dict] = []  # (level, section) open scopes
    for b in ordered:
        if b.kind == "heading":
            try:
                level = int((b.note or "").split("=", 1)[1].split(";")[0])
            except Exception:
                level = 1
            while stack and stack[-1][0] >= level:
                stack.pop()
            parent_id = stack[-1][1]["id"] if stack else None
            sec = {
                "id": f"sec-{len(sections) + 1}",
                "title": b.text.strip(),
                "level": level,
                "page": b.page,
                "bbox": list(b.bbox),
                "parent": parent_id,
                "children": [],
                "block_ids": [],
            }
            if parent_id:
                parent_sec = next(s for s in sections if s["id"] == parent_id)
                parent_sec["children"].append(sec["id"])
            sections.append(sec)
            stack.append((level, sec))
        else:
            if stack:
                stack[-1][1]["block_ids"].append(b.id)
    return sections


# --------------------------------------------------------------------------- #
# Self-test
# --------------------------------------------------------------------------- #

def _self_test() -> None:
    page_w, page_h = 612.0, 792.0

    def B(i, x0, y0, x1, y1, text, size=9.0, bold=False):
        return Block(
            id=f"p1-b{i}", page=1, bbox=(x0, y0, x1, y1), text=text,
            font_size=size, bold=bold,
        )

    # Two-column page: title (spanner), abstract heading + body (spanners),
    # left column, right column, header/footer noise.
    blocks = [
        B(1, 60, 30, 552, 50, "Header running title", size=8.0),                 # header
        B(2, 60, 70, 552, 100, "A Two-Column Paper Title", size=14.0, bold=True),  # spanner title
        B(3, 60, 110, 552, 125, "Abstract", size=10.0, bold=True),               # spanner heading
        B(4, 60, 130, 552, 190, "Abstract body spanning full width.", size=9.0),  # spanner body
        B(5, 60, 200, 240, 260, "1. Introduction", size=11.0, bold=True),        # left heading
        B(6, 60, 270, 240, 360, "Left column paragraph one.", size=9.0),         # left body
        B(7, 60, 370, 240, 460, "Left column paragraph two.", size=9.0),         # left body
        B(8, 300, 200, 480, 260, "2. Methods", size=11.0, bold=True),            # right heading
        B(9, 300, 270, 480, 360, "Right column paragraph one.", size=9.0),       # right body
        B(10, 300, 370, 480, 460, "Right column paragraph two.", size=9.0),      # right body
        B(11, 60, 750, 552, 780, "Page 1 of 12", size=8.0),                      # footer
    ]

    body, marg = header_footer_filter(blocks, page_h)
    assert {b.id for b in marg} == {"p1-b1", "p1-b11"}, "header/footer split failed"
    assert len(body) == 9

    layout = detect_columns(body, page_w)
    assert layout.columns == 2, f"expected 2 columns, got {layout.columns}"
    assign_columns(body, layout)
    spanners = [b.id for b in body if b.column == 0]
    assert {"p1-b2", "p1-b3", "p1-b4"} <= set(spanners), "spanner detection failed"

    ordered = page_reading_order(body, layout)
    for i, b in enumerate(ordered):
        b.order = i  # global reading-order index (section assignment depends on it)
    got = [b.id for b in ordered]
    expected = ["p1-b2", "p1-b3", "p1-b4", "p1-b5", "p1-b6", "p1-b7",
                "p1-b8", "p1-b9", "p1-b10"]
    assert got == expected, f"reading order wrong: {got}"

    detect_headings(body)
    headings = [b for b in body if b.kind == "heading"]
    assert [b.text for b in headings] == ["Abstract", "1. Introduction", "2. Methods"]
    assert any(b.kind == "title" for b in body)

    secs = build_sections(body)
    titles = [s["title"] for s in secs]
    assert titles == ["Abstract", "1. Introduction", "2. Methods"], titles
    by_title = {s["title"]: s for s in secs}
    assert by_title["Abstract"]["block_ids"] == ["p1-b4"]
    assert by_title["1. Introduction"]["block_ids"] == ["p1-b6", "p1-b7"]
    assert by_title["2. Methods"]["block_ids"] == ["p1-b9", "p1-b10"]

    # --- Sidebar layout (PLOS-style): narrow margin column vs wide main column.
    # The physical gutter may be only a few points wide; x0 clustering must
    # still split them, and the sidebar must not interrupt the main flow.
    def S(i, x0, y0, x1, y1, text):
        return Block(id=f"s1-b{i}", page=1, bbox=(x0, y0, x1, y1), text=text, font_size=9.0)

    side = [
        S(1, 196, 90, 575, 100, "Paper Title In Main Column"),
        S(2, 196, 120, 575, 130, "Main column line one."),
        S(3, 37, 150, 190, 160, "Citation: sidebar"),
        S(4, 196, 150, 575, 160, "Main column line two."),
        S(5, 37, 170, 190, 180, "sidebar note two"),
        S(6, 196, 180, 575, 190, "Main column line three."),
        S(7, 37, 200, 190, 210, "sidebar note three"),
        S(8, 196, 210, 575, 220, "Main column line four."),
    ]
    layout2 = detect_columns(side, 612.0)
    assert layout2.columns == 2, f"sidebar: expected 2 columns, got {layout2.columns}"
    assert layout2.main_column == 2 or layout2.col_ranges[layout2.main_column - 1][1] > 300
    assign_columns(side, layout2)
    ordered2 = page_reading_order(side, layout2)
    got2 = [b.id for b in ordered2]
    main_ids = ["s1-b1", "s1-b2", "s1-b4", "s1-b6", "s1-b8"]
    side_ids = ["s1-b3", "s1-b5", "s1-b7"]
    assert got2[:5] == main_ids, f"sidebar: main flow wrong: {got2}"
    assert got2[5:] == side_ids, f"sidebar: margin flow wrong: {got2}"

    print("pdf_layout self-test passed.")


if __name__ == "__main__":
    _self_test()
