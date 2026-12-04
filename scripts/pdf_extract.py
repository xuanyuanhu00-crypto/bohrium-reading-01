"""Extract native text and physical-page evidence with pdfplumber."""

from dataclasses import dataclass, field
from io import BytesIO
import re
from statistics import median
from urllib.parse import unquote

import pdfplumber
from pdfplumber.table import Table
from pdfminer.pdfdocument import PDFPasswordIncorrect, PDFTextExtractionNotAllowed
from pdfminer.pdfparser import PDFSyntaxError
from pdfminer.psexceptions import PSException
from pdfminer.utils import decode_text
from pdfplumber.utils import cluster_objects
from pdfplumber.utils.exceptions import PdfminerException

try:
    import pdf_layout as L  # 竞赛补丁层：词级墨水延伸投影栏沟检测（可选，缺失时退回原逻辑）
except Exception:  # pragma: no cover
    L = None


TABLE_CAPTION = re.compile(r"^(?:table\s+|表\s*)([Ss]?\d+[A-Za-z]?)(?:[.．:：)\s]|$)", re.I)
ROLE_CAPTIONS = (
    ("figure_caption", "figure_number", re.compile(r"^(?:fig(?:ure)?(?:\.\s*|\s+)|图\s*)([Ss]?\d+[A-Za-z]?)(?:[.．:：)\s]|$)", re.I)),
    ("table_caption", "table_number", TABLE_CAPTION),
)
SECTION = re.compile(
    r"^(?:abstract|summary|introduction|background|materials and methods|methods|experimental(?: section)?|"
    r"experiments|experimental methods|results(?: and discussion)?|discussion|conclusions?|references|bibliography|"
    r"literature cited|works cited|author contributions|funding (?:information|statement)|"
    r"acknowledg(?:e)?ments?|supplementary (?:materials?|information)|摘要|引言|绪论|背景|"
    r"材料与方法|实验(?:方法|部分)?|结果(?:与讨论)?|讨论|结论|参考文献|致谢|补充材料)$", re.I
)
NUMBERED = re.compile(r"^(\d+(?:\.\d+)*)(?:[.．、])?\s+(.+)$")
REFERENCES = re.compile(r"^(?:references|bibliography|literature cited|works cited|参考文献)$", re.I)
DOI_PREFIX = re.compile(r"^\s*(?:doi\s*[:：]\s*|https?://(?:dx\.)?doi\.org/)", re.I)
DOI_MARKER = re.compile(r"(?:\bdoi\s*[:：]|https?://(?:dx\.)?doi\.org/)", re.I)
PUBLISHER_FOOTER = re.compile(r"^PLOS\s*ONE\b", re.I)
DOI_TOKEN = re.compile(r"10\.\d{4,}/[^\s<>\"]+", re.I)
PUBLICATION_DATE = re.compile(
    r"^(?:published(?:\s+online)?|publication date|(?:在线)?出版日期)\s*[:：]?\s*"
    r"(?=\d|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s*\d)", re.I
)
YEAR = re.compile(r"(?<!\d)([12]\d{3})(?!\d)")
FILE_TITLE = re.compile(r"(?:\S+\.pdf|[\w.\-]+\s+\d+\s*(?:\.\.|[–-])\s*\d+)\Z", re.I)
AFFILIATION_MARKER = re.compile(r"(?<=[^\W\d_])[0-9⁰¹²³⁴⁵⁶⁷⁸⁹]+(?:,[0-9⁰¹²³⁴⁵⁶⁷⁸⁹]+)*[*†‡]?(?=[,\s]|$)")
PAGE_NUMBER = re.compile(r"(?:(?:[a-z]{1,4}-?)?\d{1,5}|[ivxlcdm]{1,8})\Z", re.I)
PAGE_FRACTION = re.compile(r"(?<!\S)(\d{1,5})\s*/\s*(\d{1,5})\Z")
SMALL_SCRIPT = re.compile(r"[0-9+−-]{1,4}\Z")
SUPERSCRIPT = str.maketrans("0123456789+−-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁻")
SUBSCRIPT = str.maketrans("0123456789+−-", "₀₁₂₃₄₅₆₇₈₉₊₋₋")
FORMULA = re.compile(r"^(?:(?:eq(?:uation)?\.?\s+\d+)|(?:[^=]{1,14}\s*=\s*\S.*(?:[\^_=×∑∫√]|\(\d+\)\s*$)))", re.I)
BAD_GLYPH = re.compile(r"\ufffd|\(cid:\d+\)")
KNOWN_PDF_ERRORS = (PdfminerException, PSException, PDFSyntaxError, ValueError, TypeError, KeyError, OSError, NotImplementedError)


@dataclass
class ExtractionResult:
    metadata: dict = field(default_factory=dict)
    page_count: int | None = None
    blocks: list = field(default_factory=list)
    evidence: list = field(default_factory=list)
    issues: list = field(default_factory=list)
    status: str = "failed"


@dataclass
class TextLine:
    text: str
    bbox: tuple
    size: float
    bold: bool
    ambiguous_number: bool = False


def add_issue(result, document_id, code, severity, message, locator=None):
    issue = {"code": code, "severity": severity, "message": message, "document_id": document_id}
    if locator is not None:
        issue["locator"] = locator
    result.issues.append(issue)


def ocr_review_regions(page, words):
    """Return suspicious large image regions on pages that also have native text.

    This is a review trigger, not a claim that every large figure needs OCR. A
    full-page image with a sparse text overlay and a large text-free image region
    beside substantial native body text are the two targeted failure modes.
    """
    if not words or page.width <= 0 or page.height <= 0:
        return []
    page_area = page.width * page.height
    total_chars = sum(len(word.get("text", "").strip()) for word in words)
    findings = []
    for image in page.images:
        try:
            box = (image["x0"], image["top"], image["x1"], image["bottom"])
            area = max(0, box[2] - box[0]) * max(0, box[3] - box[1])
        except (KeyError, TypeError):
            continue
        if area <= 0:
            continue
        coverage = area / page_area
        inside_chars = sum(len(word.get("text", "").strip()) for word in words if inside(word, box))
        outside_chars = total_chars - inside_chars
        full_overlay = coverage >= 0.80 and total_chars < 120
        partial_scan = coverage >= 0.35 and inside_chars <= 10 and outside_chars >= 40
        if full_overlay or partial_scan:
            findings.append((box, "full_page_overlay" if full_overlay else "text_free_image_region"))
    return findings


def combined_bbox(first, second):
    return (min(first[0], second[0]), min(first[1], second[1]), max(first[2], second[2]), max(first[3], second[3]))


def page_locator(page, page_index, bbox=None, page_label=None):
    locator = {"kind": "pdf_page", "page_index": page_index}
    if bbox and page.width > 0 and page.height > 0 and not page.rotation:
        page_left, page_top, _, _ = page.bbox
        left, top, right, bottom = bbox
        normalized = [(left - page_left) / page.width, (top - page_top) / page.height,
                      (right - page_left) / page.width, (bottom - page_top) / page.height]
        locator["bbox"] = [round(min(1, max(0, value)), 6) for value in normalized]
    if page_label:
        locator["page_label"] = page_label
    return locator


def inside(word, box):
    x = (word["x0"] + word["x1"]) / 2
    y = (word["top"] + word["bottom"]) / 2
    return box[0] <= x <= box[2] and box[1] <= y <= box[3]


def script_neighbors(rows):
    """Attach small, touching numeral runs to a nearby full-size word."""
    indexed = [(index, word) for index, row in enumerate(rows) for word in row]
    destinations, translations = {}, {}
    for index, word in indexed:
        if not SMALL_SCRIPT.fullmatch(word["text"]):
            continue
        center = (word["top"] + word["bottom"]) / 2
        matches = []
        for other_index, other in indexed:
            size = other["size"]
            if word["size"] > 0.83 * size or not other["text"][-1:].isalnum():
                continue
            horizontal = word["x0"] - other["x1"]
            vertical = center - (other["top"] + other["bottom"]) / 2
            if -1 <= horizontal <= 0.15 * size and 0.18 * size <= abs(vertical) <= 0.78 * size:
                matches.append((abs(horizontal), abs(vertical), other_index, vertical))
        if matches:
            _, _, destination, vertical = min(matches)
            destinations[id(word)] = destination
            translations[id(word)] = word["text"].translate(SUBSCRIPT if vertical > 0 else SUPERSCRIPT)
    return destinations, translations


def text_lines(words, gutter=None):
    lines = []
    rows = cluster_objects(words, "top", tolerance=3)
    destinations, translations = script_neighbors(rows)
    grouped = [[] for _ in rows]
    for index, row in enumerate(rows):
        for word in row:
            grouped[destinations.get(id(word), index)].append(word)
    for row in grouped:
        row.sort(key=lambda word: word["x0"])
        segments = [[]]
        for word in row:
            segment = segments[-1]
            if segment:
                right_edge = segment[-1]["x1"]
                if (word["x0"] - right_edge >= 42 or
                        (gutter and right_edge <= gutter[0] + 1 and word["x0"] >= gutter[1] - 1)):
                    segments.append([])
            segments[-1].append(word)
        for segment in segments:
            if not segment:
                continue
            pieces = []
            ambiguous_number = False
            for previous, word in zip([None, *segment], segment):
                touching = previous and word["x0"] - previous["x1"] <= 0.7
                split_number = (
                    touching and previous["text"][-1:].isdigit() and word["text"][:1].isdigit()
                    and previous["fontname"] != word["fontname"]
                    and id(previous) not in translations and id(word) not in translations
                )
                if split_number:
                    ambiguous_number = True
                if pieces and (not touching or split_number) and id(word) not in translations:
                    pieces.append(" ")
                pieces.append(translations.get(id(word), word["text"]))
            text = "".join(pieces).strip()
            if text:
                box = (segment[0]["x0"], min(word["top"] for word in segment),
                       max(word["x1"] for word in segment), max(word["bottom"] for word in segment))
                lines.append(TextLine(text, box, max(word["size"] for word in segment),
                                      all("bold" in word["fontname"].lower() for word in segment), ambiguous_number))
    return lines


def visible_page_label(lines, page, page_count):
    middle = (page.bbox[0] + page.bbox[2]) / 2
    candidates = []
    for line in lines:
        footer = line.bbox[1] > page.bbox[3] - 0.08 * page.height
        header = line.bbox[3] < page.bbox[1] + 0.05 * page.height
        if not (footer or header):
            continue
        center = (line.bbox[0] + line.bbox[2]) / 2
        near_edge = min(center - page.bbox[0], page.bbox[2] - center) < 0.16 * page.width
        if PAGE_NUMBER.fullmatch(line.text) and (near_edge or abs(center - middle) < 0.07 * page.width):
            candidates.append((line.text, line))
        elif footer:
            fraction = PAGE_FRACTION.search(line.text)
            if fraction and 1 <= int(fraction[1]) <= int(fraction[2]) == page_count:
                candidates.append((fraction[1], line if not line.text[:fraction.start()].strip() else None))
    return candidates[0] if len(candidates) == 1 else (None, None)


def reading_order(lines, tables, page, middle=None):
    padding = 4 if middle is None else 0
    if middle is None:
        middle = (page.bbox[0] + page.bbox[2]) / 2
    left = [line for line in lines if line.bbox[2] < middle - padding]
    right = [line for line in lines if line.bbox[0] > middle + padding]
    aligned_rows = sum(any(abs(line.bbox[1] - other.bbox[1]) < 17 for other in left) for line in right)
    units = sorted([*lines, *tables], key=lambda item: (item.bbox[1], item.bbox[0]))
    if len(left) < 2 or aligned_rows < 2:
        return units

    # A block crossing the gutter divides the page into separate column bands.
    result, left_band, right_band = [], [], []
    for unit in units:
        if unit.bbox[2] < middle - padding:
            left_band.append(unit)
        elif unit.bbox[0] > middle + padding:
            right_band.append(unit)
        else:
            result.extend(left_band + right_band + [unit])
            left_band.clear()
            right_band.clear()
    return result + left_band + right_band


def central_gutter(gutters, page):
    if len(gutters) != 1:
        return None
    left, right = gutters[0]
    return (left, right) if abs((left + right) / 2 - page.width / 2) <= page.width * 0.12 else None


def order_after_wide_caption(words, lines, tables, page):
    """A full-width figure can hide the gutter in the body below it."""
    captions = [line for line in lines if line.bbox[2] - line.bbox[0] >= .55 * page.width
                and re.match(r"^(?:fig(?:ure)?\.?\s*|图\s*)[Ss]?\d+[A-Za-z]?[.．:：)]", line.text, re.I)]
    for caption in reversed(captions):
        boundary = caption.bbox[3]
        below = [word for word in words if word["top"] > boundary]
        gap = central_gutter(L.detect_gutters_from_words(below, page.width), page)
        if not gap:
            continue
        left, right = gap
        upper = [line for line in lines if line.bbox[1] <= boundary]
        upper_tables = [table for table in tables if table.bbox[1] <= boundary]
        lower_tables = [table for table in tables if table.bbox[1] > boundary]
        return (reading_order(upper, upper_tables, page) +
                reading_order(text_lines(below, gap), lower_tables, page, (left + right) / 2))
    return reading_order(lines, tables, page)


def ordered_units(words_nt, lines, tables, page, main_ratio=0.55):
    """按整页或通栏图题下方的词级栏沟重建阅读顺序。"""
    if L is None or not words_nt:
        return reading_order(lines, tables, page)

    gutters = L.detect_gutters_from_words(words_nt, page.width)
    if not gutters:
        return order_after_wide_caption(words_nt, lines, tables, page)

    xs0 = min(w["x0"] for w in words_nt)
    xs1 = max(w["x1"] for w in words_nt)
    bounds = [xs0] + [v for g in gutters for v in g] + [xs1]
    regions = [(bounds[i], bounds[i + 1]) for i in range(0, len(bounds), 2)]
    widths = [b - a for a, b in regions]
    main = max(range(len(widths)), key=lambda i: widths[i])
    asymmetric = any(w < main_ratio * widths[main] for i, w in enumerate(widths) if i != main)
    if not asymmetric:
        gap = central_gutter(gutters, page)
        if gap:
            return reading_order(text_lines(words_nt, gap), tables, page, sum(gap) / 2)
        return order_after_wide_caption(words_nt, lines, tables, page)

    # Title/byline bands may span a gutter that applies only to the affiliation
    # columns below. Preserve those full-width lines before column assignment;
    # otherwise the first words of each title line are moved into a sidebar.
    body_size = median(word["size"] for word in words_nt)
    title_bands = [
        line for line in lines
        if line.bbox[1] < page.bbox[1] + 0.30 * page.height
        and line.bbox[2] - line.bbox[0] >= 0.40 * page.width
        and line.size >= max(14, 1.26 * body_size)
        and any(line.bbox[0] < g0 and line.bbox[2] > g1 for g0, g1 in gutters)
    ]
    if title_bands:
        band_bottom = max(line.bbox[3] for line in title_bands)
        for line in sorted(lines, key=lambda item: (item.bbox[1], item.bbox[0])):
            if line in title_bands or line.bbox[1] < band_bottom:
                continue
            if (line.bold and line.bbox[1] < page.bbox[1] + 0.35 * page.height
                    and 0 <= line.bbox[1] - band_bottom <= 30):
                title_bands.append(line)
                band_bottom = line.bbox[3]
            else:
                break
    layout_words = [word for word in words_nt
                    if not any(inside(word, line.bbox) for line in title_bands)]

    def col_of(box):
        cx = (box[0] + box[2]) / 2
        for i, (g0, _) in enumerate(gutters):
            if cx < g0:
                return i
        return len(gutters)

    groups = {}
    for w in layout_words:
        groups.setdefault(col_of((w["x0"], 0, w["x1"], 0)), []).append(w)
    col_lines = {i: text_lines(g) for i, g in groups.items()}
    col_tables = {}
    for t in tables:
        col_tables.setdefault(col_of(t.bbox), []).append(t)

    seq = [main] + [i for i in sorted(set(col_lines) | set(col_tables)) if i != main]
    units = []
    for i in seq:
        merged = sorted(col_lines.get(i, []) + col_tables.get(i, []),
                        key=lambda u: (u.bbox[1], u.bbox[0]))
        units.extend(merged)
    return sorted(title_bands, key=lambda line: (line.bbox[1], line.bbox[0])) + units


def metadata_string(value):
    if isinstance(value, bytes):
        value = decode_text(value)
    return " ".join(value.split()) if isinstance(value, str) else ""


def read_metadata(pdf):
    info = {str(key).lower(): metadata_string(value) for key, value in pdf.metadata.items()}
    metadata = {}
    sources = {}
    for field_name, key in (("title", "title"), ("authors", "author")):
        value = info.get(key, "")
        if field_name == "title" and FILE_TITLE.fullmatch(value):
            continue
        if value and value.casefold() not in {"untitled", "anonymous", "unknown"}:
            authors = [name.strip() for name in value.split(";") if name.strip()]
            if field_name == "title" or authors:
                metadata[field_name] = value if field_name == "title" else authors
                sources[field_name] = {"source": f"PDF Info {key}"}
    for key in ("publicationyear", "publicationdate", "published"):
        year = YEAR.search(info.get(key, ""))
        if year:
            metadata["publication_year"] = int(year[1])
            sources["publication_year"] = {"source": f"PDF Info {key}"}
            break
    language = metadata_string(pdf.doc.catalog.get("Lang"))
    if language:
        metadata["language"] = language
        sources["language"] = {"source": "PDF Catalog Lang"}
    if sources:
        metadata["field_sources"] = sources
    return metadata, info.get("doi", "")


def observe_doi(observations, text, source, method, locator=None):
    decoded = unquote(text) if re.search(r"https?://(?:dx\.)?doi\.org/", text, re.I) else text
    for raw in DOI_TOKEN.findall(decoded):
        value = raw.rstrip(".,;。；，")
        while value.endswith(")") and value.count(")") > value.count("("):
            value = value[:-1]
        if len(value.split("/", 1)[1]) < 1:
            continue
        entry = {"source": source, "method": method, "raw_value": text if text != decoded else raw}
        if locator:
            entry["locator"] = locator
        observations.append((value, entry))


def add_evidence(result, document_id, run_id, locator, text=""):
    evidence_id = f"ev-{run_id}-{len(result.evidence) + 1}"
    record = {"evidence_id": evidence_id, "document_id": document_id,
              "created_by_run_id": run_id, "locator": locator}
    if text:
        record["excerpt"] = {"text": text, "method": "native_text"}
    result.evidence.append(record)
    return evidence_id


def section_text(text):
    numbered = NUMBERED.fullmatch(text)
    return (numbered[2] if numbered else text).rstrip(":：.").strip()


def first_page_metadata(result, lines, page, page_label, body_size):
    """Use a prominent title band and layout-anchored, marked author byline."""
    existing_title = result.metadata.get("title")
    candidates = [line for line in lines if line.bbox[1] < page.bbox[1] + .29 * page.height and
                  line.size >= max(14, 1.26 * body_size) and len(line.text) >= 8 and
                  not SECTION.fullmatch(section_text(line.text))]
    if not candidates:
        return set()
    top = max(candidates, key=lambda line: (line.size, -line.bbox[1]))
    title_lines = [top]
    box = top.bbox
    for line in candidates:
        if (line.bbox[1] > box[1] and 0 <= line.bbox[1] - box[3] <= top.size * 0.8 and
                abs(line.bbox[0] - top.bbox[0]) <= 12 and abs(line.size - top.size) <= 0.7):
            title_lines.append(line)
            box = combined_bbox(box, line.bbox)
    title = " ".join(line.text for line in title_lines)
    if len(title) < 12:
        return set()
    if existing_title:
        canonical = lambda value: "".join(char for char in value.casefold() if char.isalnum())
        return {id(line) for line in title_lines} if canonical(title) == canonical(existing_title) else set()
    sources = result.metadata.setdefault("field_sources", {})
    result.metadata["title"] = title
    sources["title"] = {"source": "首页标题版面", "locator": page_locator(page, 1, box, page_label)}

    if "authors" not in result.metadata:
        byline = []
        author_box = None
        for line in lines:
            if abs(line.bbox[0] - top.bbox[0]) > 12 or line.bbox[1] < box[3]:
                continue
            maximum_gap = 26 if author_box is None else 7
            if line.bbox[1] - (author_box or box)[3] > maximum_gap or not AFFILIATION_MARKER.search(line.text):
                break
            byline.append(line.text)
            author_box = combined_bbox(author_box or line.bbox, line.bbox)
        if byline:
            # Keep commas delimiting authors, including a comma after an affiliation run.
            names = AFFILIATION_MARKER.sub("", " ".join(byline))
            names = [name.strip() for name in re.split(r"[,;]|\s+and\s+", names) if name.strip()]
            if len(names) >= 2 and all(2 <= len(name.split()) <= 6 and
                                      all(char.isalpha() or char in " .'-’" for char in name) for name in names):
                result.metadata["authors"] = names
                sources["authors"] = {"source": "首页带单位标记的作者行",
                                      "locator": page_locator(page, 1, author_box, page_label)}
    return {id(line) for line in title_lines}


def classify(line, title, body_size, references):
    if title and line.text == title:
        return "title", None, None
    for role, key, pattern in ROLE_CAPTIONS:
        match = pattern.match(line.text)
        if match:
            return role, None, (key, match[1])
    numbered = NUMBERED.fullmatch(line.text)
    name = section_text(line.text)
    if SECTION.fullmatch(name):
        return "heading", len(numbered[1].split(".")) if numbered else 1, None
    if numbered and not references and len(name) <= 100 and (line.bold or line.size > body_size + 0.6):
        if not re.search(r"[=.,;。；]", name):
            return "heading", len(numbered[1].split(".")), None
    if (not references and line.bold and line.size >= body_size + 1 and
            2 <= len(name.split()) <= 12 and not re.search(r"[=.,;。；@]", name) and
            not name.isupper()):
        return "heading", 1, None
    return ("reference_entry" if references else "paragraph"), None, None


def solid_table(table):
    values = table.extract()
    if len(values) < 2 or len(values[0]) < 2 or any(len(row) != len(values[0]) for row in values):
        return False
    return all(cell is not None for row in table.rows for cell in row.cells) and any(any(row) for row in values)


def captioned_merged_header(table, captions):
    """Keep early horizontal spans only when a ruled body pins their column boundaries."""
    x0, top, x1, bottom = table.bbox
    if not any(x0 - 4 <= caption.bbox[0] <= x1
               and (0 <= top - caption.bbox[3] <= 35 or 0 <= caption.bbox[1] - bottom <= 35)
               for caption in captions):
        return False
    rows = [row.cells for row in table.rows]
    columns = rows[-1] if rows else []
    if len(rows) < 3 or len(columns) < 3 or any(box is None for box in columns):
        return False
    partial_rows = [index for index, row in enumerate(rows) if None in row]
    if not partial_rows or partial_rows != list(range(len(partial_rows))) or len(partial_rows) > 3:
        return False
    for row in rows[:len(partial_rows)]:
        if len(row) != len(columns):
            return False
        for index, box in enumerate(row):
            if box is None and not any(span is not None and span[0] <= columns[index][0]
                                       and span[2] >= columns[index][2] for span in row[:index]):
                return False
    return any(any(value for value in row) for row in table.extract()[len(partial_rows):])


def captioned_horizontal_tables(page, words, lines, existing):
    """Identify horizontal-rule tables with regular columns inside a caption's region."""
    captions = [line for line in lines
                if re.match(r"^(?:table\s+|表\s*)[Ss]?\d+[A-Za-z]?[.．:：)]", line.text, re.I)]
    if not captions:
        return []
    rules = sorted((edge for edge in page.horizontal_edges if edge["width"] >= page.width * 0.22),
                   key=lambda edge: edge["top"])
    recovered = []
    for caption in captions:
        first = next((edge for edge in rules if 0 <= edge["top"] - caption.bbox[3] <= 35 and
                      edge["x0"] <= caption.bbox[0] <= edge["x1"]), None)
        if first is None:
            continue
        ys = [first["top"]]
        for edge in rules:
            if edge["top"] <= ys[-1] + 2 or abs(edge["x0"] - first["x0"]) > 3 or abs(edge["x1"] - first["x1"]) > 3:
                continue
            if edge["top"] - ys[-1] > 37:
                break
            ys.append(edge["top"])
        if len(ys) < 4:
            continue
        x0, x1 = first["x0"], first["x1"]
        if any(max(x0, other.bbox[0]) < min(x1, other.bbox[2]) and
               max(ys[0], other.bbox[1]) < min(ys[-1], other.bbox[3]) for other in existing + recovered):
            continue
        bands = []
        for top, bottom in zip(ys, ys[1:]):
            ordered = sorted((word for word in words if x0 <= (word["x0"] + word["x1"]) / 2 <= x1
                              and top <= (word["top"] + word["bottom"]) / 2 < bottom), key=lambda word: word["x0"])
            spans = []
            for word in ordered:
                if not spans or word["x0"] - spans[-1][1] > 16:
                    spans.append((word["x0"], word["x1"]))
                else:
                    spans[-1] = (spans[-1][0], max(spans[-1][1], word["x1"]))
            if not 2 <= len(spans) <= 12 or (bands and len(spans) != len(bands[0])):
                break
            bands.append(spans)
        if len(bands) < 3:
            continue
        columns = list(zip(*bands))
        starts = [min(span[0] for span in column) for column in columns]
        ends = [max(span[1] for span in column) for column in columns]
        if any(end >= start for end, start in zip(ends, starts[1:])):
            continue
        xs = [x0, *((end + start) / 2 for end, start in zip(ends, starts[1:])), x1]
        cells = [(left, top, right, bottom) for top, bottom in zip(ys[:len(bands)], ys[1:len(bands) + 1])
                 for left, right in zip(xs, xs[1:])]
        table = Table(page, cells)
        if solid_table(table) and all(any(re.search(r"\d", cell or "") for cell in row[1:])
                                      for row in table.extract()[1:]):
            recovered.append(table)
    return recovered


def rotated_figure_grid(table, words, figure_captions):
    in_box = [word for word in words if inside(word, table.bbox)]
    if not in_box or sum(not word.get("upright", True) for word in in_box) / len(in_box) < 0.6:
        return False
    x0, top, x1, bottom = table.bbox
    return any(top <= line.bbox[1] <= bottom + 28 and max(x0, line.bbox[0]) < min(x1, line.bbox[2])
               for line in figure_captions)


def captioned_numeric_tables(page, words, ruled):
    """Recover unruled tables only below an explicit caption and aligned numeric rows."""
    caption = re.compile(r"^(?:table\s+|表\s*)[Ss]?\d+[A-Za-z]?[.．:：)]", re.I)
    number = re.compile(r"^[+−-]?\d+(?:[.,]\d+)*(?:%|\s|$)")
    rows = [sorted(row, key=lambda word: word["x0"]) for row in cluster_objects(words, "top", 2)]
    recovered = []

    def groups(row):
        cells = [[row[0]]]
        for word in row[1:]:
            previous = cells[-1][-1]
            if word["x0"] - previous["x1"] > max(14, previous["size"] * 1.6):
                cells.append([])
            cells[-1].append(word)
        return cells

    for index, row in enumerate(rows[:-3]):
        if not caption.match(" ".join(word["text"] for word in row)):
            continue
        header = rows[index + 1]
        if (header[0]["top"] - max(word["bottom"] for word in row) > 28 or
                abs(header[0]["x0"] - row[0]["x0"]) > 12):
            continue
        header_cells = groups(header)
        if not 2 <= len(header_cells) <= 12 or number.match(header_cells[0][0]["text"]):
            continue
        candidates, last = [header_cells], header
        for line in rows[index + 2:]:
            cells = groups(line)
            if (line[0]["top"] - max(word["bottom"] for word in last) > 16 or
                    len(cells) != len(header_cells) or not any(number.match(cell[0]["text"]) for cell in cells[1:]) or
                    any(min(abs(cell[0]["x0"] - heading[0]["x0"]), abs(cell[-1]["x1"] - heading[-1]["x1"])) > 14
                        for cell, heading in zip(cells, header_cells))):
                break
            candidates.append(cells)
            last = line
        if len(candidates) < 3:
            continue
        columns = list(zip(*candidates))
        left = [min(cell[0]["x0"] for cell in column) for column in columns]
        right = [max(cell[-1]["x1"] for cell in column) for column in columns]
        if any(end >= start for end, start in zip(right, left[1:])):
            continue
        boundaries = [left[0], *((end + start) / 2 for end, start in zip(right, left[1:])), right[-1]]
        boxes = []
        for cells in candidates:
            words_in_row = [word for cell in cells for word in cell]
            top = min(word["top"] for word in words_in_row)
            bottom = max(word["bottom"] for word in words_in_row)
            boxes.extend((start, top, end, bottom) for start, end in zip(boundaries, boundaries[1:]))
        table = Table(page, boxes)
        x0, top, x1, bottom = table.bbox
        if any(max(x0, item.bbox[0]) < min(x1, item.bbox[2]) and
               max(top, item.bbox[1]) < min(bottom, item.bbox[3]) for item in ruled + recovered):
            continue
        if solid_table(table):
            recovered.append(table)
    return recovered


def add_table(result, document_id, run_id, table, locator, page, page_label):
    rows = table.extract(x_tolerance=1.5)
    table_id = add_evidence(result, document_id, run_id, locator)
    cells = []
    for row, (values, positions) in enumerate(zip(rows, table.rows), 1):
        for col, (text, box) in enumerate(zip(values, positions.cells), 1):
            text = text or ""
            cell_locator = page_locator(page, locator["page_index"], box, page_label)
            cell_locator.update({key: locator[key] for key in ("section_path", "table_number") if key in locator})
            cell_id = add_evidence(result, document_id, run_id, cell_locator, text)
            cells.append({"row_index": row, "column_index": col, "text": text, "evidence_ids": [cell_id]})
    result.blocks.append({"role": "table", "evidence_ids": [table_id],
                          "table": {"row_count": len(rows), "column_count": len(rows[0]), "cells": cells}})


def _block_text(block, evidence_by_id):
    return "\n".join(
        evidence_by_id[evidence_id].get("excerpt", {}).get("text", "")
        for evidence_id in block.get("evidence_ids", []) if evidence_id in evidence_by_id
    ).strip()


def _block_page(block, evidence_by_id):
    for evidence_id in block.get("evidence_ids", []):
        record = evidence_by_id.get(evidence_id)
        if record:
            return record["locator"].get("page_index")
    return None


def _caption_details(block, evidence_by_id):
    if block.get("role") != "table_caption":
        return None
    text = _block_text(block, evidence_by_id)
    match = re.match(r"^(?:table\s+|表\s*)([Ss]?\d+[A-Za-z]?)", text, re.I)
    if not match:
        return None
    return {
        "number": match[1],
        "continued": bool(re.search(r"\bcontinued\b|\bcontin\.?\b|续\s*表", text, re.I)),
        "page": _block_page(block, evidence_by_id),
    }


def merge_cross_page_tables(result, document_id):
    """Merge only explicit, adjacent-page continuations with matching columns.

    Cell evidence remains attached to its original physical page. Unresolvable
    continuations stay separate and receive a warning instead of being guessed.
    """
    evidence_by_id = {record["evidence_id"]: record for record in result.evidence}
    captions = {index: _caption_details(block, evidence_by_id)
                for index, block in enumerate(result.blocks)}
    entries = []
    for index, block in enumerate(result.blocks):
        if block.get("role") != "table" or "table" not in block:
            continue
        page = _block_page(block, evidence_by_id)
        caption = None
        for caption_index in range(index - 1, max(-1, index - 4), -1):
            if result.blocks[caption_index].get("role") == "table":
                break  # Do not associate a caption across an intervening table.
            candidate = captions.get(caption_index)
            if candidate and candidate["page"] == page:
                caption = candidate
                break
        table = block["table"]
        if caption:
            table["table_number"] = caption["number"]
            for cell in table["cells"]:
                for evidence_id in cell["evidence_ids"]:
                    if evidence_id in evidence_by_id:
                        evidence_by_id[evidence_id]["locator"]["table_number"] = caption["number"]
        entries.append({"index": index, "block": block, "table": table,
                        "page": page, "caption": caption})

    removed = set()
    for current in entries:
        if current["index"] in removed or not current["caption"] or not current["caption"]["continued"]:
            continue
        number = current["caption"]["number"]
        target = None
        if current["page"] is None:
            add_issue(result, document_id, "TABLE_CONTINUATION_UNRESOLVED", "warning",
                      "续表缺少可定位的物理页码；各页表格保持分离。")
            continue
        for candidate in entries:
            if candidate["index"] >= current["index"] or candidate["index"] in removed:
                continue
            if candidate["table"].get("table_number") != number:
                continue
            pages = candidate["table"].get("page_span") or [candidate["page"]]
            if pages[-1] == current["page"] - 1:
                target = candidate
        locator = next((evidence_by_id[evidence_id]["locator"]
                        for evidence_id in current["block"]["evidence_ids"]
                        if evidence_id in evidence_by_id), {"kind": "pdf_page", "page_index": current["page"]})
        if target is None or target["table"]["column_count"] != current["table"]["column_count"]:
            add_issue(result, document_id, "TABLE_CONTINUATION_UNRESOLVED", "warning",
                      "检测到续表标记，但表号、相邻页序或列数不能可靠匹配；各页表格保持分离。", locator)
            continue

        destination = target["table"]
        source = current["table"]
        def row_values(table, row):
            return [cell["text"].strip() for cell in sorted(
                (cell for cell in table["cells"] if cell["row_index"] == row),
                key=lambda cell: cell["column_index"])]
        repeated_header = (source["row_count"] > 1 and destination["row_count"] >= 1
                           and row_values(destination, 1) == row_values(source, 1))
        skipped = 1 if repeated_header else 0
        for cell in source["cells"]:
            if repeated_header and cell["row_index"] == 1:
                continue
            moved = dict(cell)
            moved["row_index"] = cell["row_index"] + destination["row_count"] - skipped
            destination["cells"].append(moved)
        destination["row_count"] += source["row_count"] - skipped
        destination["page_span"] = (destination.get("page_span") or [target["page"]]) + [current["page"]]
        destination["reconstructed"] = True
        target["block"]["evidence_ids"].extend(
            evidence_id for evidence_id in current["block"]["evidence_ids"]
            if evidence_id not in target["block"]["evidence_ids"])
        removed.add(current["index"])
        add_issue(result, document_id, "TABLE_CONTINUATION_MERGED", "info",
                  "按相同表号、明确续表标记、相邻物理页和一致列数合并跨页表格；"
                  "单元格证据仍指向原页。", locator)

    if removed:
        result.blocks = [block for index, block in enumerate(result.blocks) if index not in removed]


def parse_page(result, original, page_index, document_id, run_id, sections, observations):
    page = original if tuple(original.cropbox) == tuple(original.bbox) else original.crop(original.cropbox, strict=False)
    # A 3 pt default merges adjacent words in several publisher fonts (notably
    # some MDPI PDFs). 1.5 pt preserves word boundaries in those files while
    # retaining pdfplumber's normal tolerance for kerning and superscripts.
    words = page.extract_words(x_tolerance=1.5, extra_attrs=["size", "fontname"], expand_ligatures=False)
    locator = page_locator(page, page_index)
    if not words:
        if page.images:
            add_issue(result, document_id, "OCR_REQUIRED", "warning", "有图像但缺少可用文本层，需要 OCR。", locator)
        else:
            add_issue(result, document_id, "NO_TEXT", "warning", "未检测到原生文本。请核对页面是否为空白或使用了轮廓字形。", locator)
        return

    tables = []
    figure_grids = []
    table_incomplete = False
    native_lines = text_lines(words)
    try:
        detected = page.find_tables() if len(page.edges) >= 4 else []
        figure_captions = [line for line in native_lines if
                           re.match(r"^(?:fig(?:ure)?\.?\s*|图\s*)[Ss]?\d+[A-Za-z]?[.．:：)]", line.text, re.I)] if detected else []
        figure_grids = [table for table in detected if rotated_figure_grid(table, words, figure_captions)]
        detected = [table for table in detected if table not in figure_grids]
        table_captions = [line for line in native_lines if TABLE_CAPTION.match(line.text)]
        tables = [table for table in detected if solid_table(table) or captioned_merged_header(table, table_captions)]
        table_incomplete = len(tables) != len(detected)
        tables.extend(captioned_horizontal_tables(page, words, native_lines, tables))
        tables.extend(captioned_numeric_tables(page, words, tables))
    except KNOWN_PDF_ERRORS:
        table_incomplete = True
    words_nt = [word for word in words if not any(inside(word, table.bbox) for table in tables)
                and (word.get("upright", True) or not any(inside(word, grid.bbox) for grid in figure_grids))]
    lines = native_lines if len(words_nt) == len(words) else text_lines(words_nt)
    page_label, page_marker = visible_page_label(lines, page, result.page_count)
    publication_line = next((line for line in lines
                             if line.bbox[1] > page.bbox[3] - 0.08 * page.height
                             and PUBLISHER_FOOTER.match(line.text) and DOI_MARKER.search(line.text)), None)
    marginal = [line for line in lines if line is page_marker or (
        publication_line is not None and abs(line.bbox[1] - publication_line.bbox[1]) <= 2
    )]
    if publication_line is not None and page_index == 1:
        anchor = page_locator(page, page_index, publication_line.bbox, page_label)
        observe_doi(observations, publication_line.text, "可识别的出版商页脚 DOI", "native_text", anchor)
    if marginal:
        excluded = {id(line) for line in marginal}
        lines = [line for line in lines if id(line) not in excluded]
        words_nt = [word for word in words_nt if not any(inside(word, line.bbox) for line in marginal)]
    if not lines and not tables:
        if page.images:
            add_issue(result, document_id, "OCR_REQUIRED", "warning", "图像页只有可选中的页码，需要 OCR。", locator)
        else:
            add_issue(result, document_id, "NO_TEXT", "warning", "页面只有页码，未检测到正文文字。", locator)
        return

    for box, reason in ocr_review_regions(page, words):
        add_issue(result, document_id, "OCR_REGION_REVIEW_REQUIRED", "warning",
                  "大面积图像区域缺少可核对文本，可能为局部扫描页、扫描表格或图片型区域；"
                  "需渲染并按坐标复核（%s）。" % reason,
                  page_locator(page, page_index, box, page_label))

    body_size = median(word["size"] for word in words)
    title_lines = first_page_metadata(result, lines, page, page_label, body_size) if page_index == 1 else set()
    title = result.metadata.get("title")

    page_table_captions = 0
    pending = None

    def flush_text():
        if pending is None:
            return
        role, text, box, scope, level, numbered_tag, _ = pending
        anchor = page_locator(page, page_index, box, page_label)
        if scope:
            anchor["section_path"] = scope
        if numbered_tag:
            anchor[numbered_tag[0]] = numbered_tag[1]
        evidence_id = add_evidence(result, document_id, run_id, anchor, text)
        block = {"role": role, "evidence_ids": [evidence_id]}
        if level:
            block["heading_level"] = level
        result.blocks.append(block)

    for unit in ordered_units(words_nt, lines, tables, page):
        if not isinstance(unit, TextLine):
            flush_text()
            pending = None
            table_locator = page_locator(page, page_index, unit.bbox, page_label)
            if sections:
                table_locator["section_path"] = [title for _, title in sections]
            add_table(result, document_id, run_id, unit, table_locator, page, page_label)
            continue

        text = unit.text
        anchor = page_locator(page, page_index, unit.bbox, page_label)
        references = any(REFERENCES.fullmatch(section_text(s)) for _, s in sections)
        if page_index == 1 and not references and "publication_year" not in result.metadata and PUBLICATION_DATE.match(text):
            year = YEAR.search(text)
            if year:
                result.metadata["publication_year"] = int(year[1])
                result.metadata.setdefault("field_sources", {})["publication_year"] = {
                    "source": "首页明确标注的出版日期", "locator": anchor,
                }
        if (page_index == 1 and not sections and DOI_PREFIX.match(text) and
                unit.bbox[1] < page.bbox[1] + 0.42 * page.height):
            observe_doi(observations, text, "首页显式 DOI", "native_text", anchor)
        elif page_index == 1 and page_label and unit.bbox[1] > page.bbox[3] - 0.08 * page.height and DOI_MARKER.search(text):
            observe_doi(observations, text, "带印刷页码的首页页脚 DOI", "native_text", anchor)
        elif page_index == 1 and DOI_PREFIX.match(text) and not references:
            if unit.bbox[1] < page.bbox[1] + 0.12 * page.height:
                observe_doi(observations, text, "首页页眉 DOI", "native_text", anchor)
        if FORMULA.match(text):
            add_issue(result, document_id, "FORMULA_REVIEW_REQUIRED", "warning", "保留可读字符，请对照原页核对公式结构。", anchor)
        if BAD_GLYPH.search(text):
            add_issue(result, document_id, "GLYPH_UNRESOLVED", "warning", "文本包含未能映射的字符，请查原页。", anchor)
        if unit.ambiguous_number:
            add_issue(result, document_id, "NUMERIC_GLYPH_REVIEW_REQUIRED", "warning",
                      "相邻数字字形使用不同字体且未能安全合并。请对照原页核对符号和数值。", anchor)

        role, level, tagged = classify(unit, title if page_index == 1 else None, body_size, references)
        if id(unit) in title_lines:
            role, level, tagged = "title", None, None
        if level:
            while sections and sections[-1][0] >= level:
                sections.pop()
            sections.append((level, text))
        if role == "table_caption":
            page_table_captions += 1
        scope = [heading for _, heading in sections]
        if pending and role == "paragraph" and pending[3] == scope:
            old_role, old_text, old_box, _, old_level, old_tag, last_box = pending
            can_wrap = old_role in {"paragraph", "figure_caption", "table_caption"}
            close = 0 <= unit.bbox[1] - last_box[3] <= max(6, unit.size * 0.6)
            if can_wrap and close and abs(last_box[0] - unit.bbox[0]) < 18:
                pending = old_role, old_text + "\n" + text, combined_bbox(old_box, unit.bbox), scope, old_level, old_tag, unit.bbox
                continue
        flush_text()
        pending = role, text, unit.bbox, scope, level, tagged, unit.bbox

    flush_text()
    for line in marginal:
        anchor = page_locator(page, page_index, line.bbox, page_label)
        evidence_id = add_evidence(result, document_id, run_id, anchor, line.text)
        result.blocks.append({"role": "other", "evidence_ids": [evidence_id]})
    if table_incomplete or page_table_captions > len(tables):
        add_issue(result, document_id, "TABLE_STRUCTURE_UNCERTAIN", "warning", "检测到表格线索，未能可靠还原全部行列和单元格。", locator)


def extract_pdf(source_bytes, document_id, run_id):
    result = ExtractionResult()
    if b"%PDF-" not in source_bytes[:1024]:
        add_issue(result, document_id, "PDF_INVALID", "error", "文件缺少 PDF 文件头。")
        return result

    observations = []
    try:
        with pdfplumber.open(BytesIO(source_bytes)) as pdf:
            pages = pdf.pages
            result.page_count = len(pages)
            if not pages:
                add_issue(result, document_id, "PDF_INVALID", "error", "文件不含可解析的 PDF 页面。")
                return result
            result.metadata, info_doi = read_metadata(pdf)
            observe_doi(observations, info_doi, "PDF Info DOI", "embedded_metadata")
            sections = []
            for page_index, page in enumerate(pages, 1):
                try:
                    parse_page(result, page, page_index, document_id, run_id, sections, observations)
                except KNOWN_PDF_ERRORS:
                    locator = {"kind": "pdf_page", "page_index": page_index}
                    add_issue(result, document_id, "PAGE_READ_FAILED", "error", "页面解析失败，请检查源页。", locator)
            merge_cross_page_tables(result, document_id)
    except (PDFPasswordIncorrect, PDFTextExtractionNotAllowed, *KNOWN_PDF_ERRORS) as error:
        cause = error.args[0] if isinstance(error, PdfminerException) and error.args else error
        if isinstance(cause, (PDFPasswordIncorrect, PDFTextExtractionNotAllowed)):
            add_issue(result, document_id, "PDF_ACCESS_RESTRICTED", "error", "PDF 加密或禁止提取文本。")
        else:
            add_issue(result, document_id, "PDF_INVALID", "error", "无法打开或读取 PDF 结构。")
        return result

    candidates = {value.lower(): value for value, _ in observations}
    doi = {"status": "not_found", "observations": [{"source": "PDF Info DOI 与首页文献 DOI 区域", "method": "local_search"}]}
    if observations:
        doi = {"status": "conflict", "observations": [observation for _, observation in observations]}
        if len(candidates) == 1:
            doi.update({"status": "unverified", "value": next(iter(candidates.values()))})
        else:
            add_issue(result, document_id, "DOI_CONFLICT", "info", "检测到多个 DOI 候选，须核对论文身份。")
    result.metadata["doi"] = doi
    for name, label in (("title", "题名"), ("authors", "作者"), ("publication_year", "出版年份")):
        if name not in result.metadata:
            add_issue(result, document_id, "METADATA_MISSING", "info", f"未能可靠提取{label}。")
    if result.evidence:
        incomplete = any(issue["severity"] in {"warning", "error"} for issue in result.issues)
        result.status = "partial" if incomplete else "succeeded"
    elif not any(issue["severity"] in {"warning", "error"} for issue in result.issues):
        add_issue(result, document_id, "NO_TEXT", "error", "全文未检测到可以交付的正文。")
    return result
