# -*- coding: utf-8 -*-
"""validate_nanopubs.py - Machine-check a nanopublication assertion file.

Usage: python validate_nanopubs.py <nanopubs.json> <pages.json> [report.json]
Exit: 0 = no errors (warnings allowed); 1 = >=1 error; 2 = usage/io.

Checks (see resources/assertion-rules.md and resources/evidence-criteria.md):
 E1 schema      required fields, types, controlled vocabularies
 E2 anchor      every evidence quote is verbatim-present on its cited page
                 (same normalization as locate_evidence.py); locator offsets,
                 if given, must match the located span
 E3 numbers     every numeric token in `statement`, `object.value` and
                 `qualifiers` must appear in the union of that assertion's
                 evidence quotes (normalized)
 E4 strength    strong claim words in `statement` (prove/confirm/证实/证明/确定)
                 require non-hedged evidence wording; hedged statement words
                 (suggest/may/表明/初步/可能) may not be paired with
                 strength.level=established
 E5 duplicate   two assertions whose normalized statements overlap >=80%
                 (containment) are flagged as possible duplicates
 E6 provenance  doi (if present) matches 10.xxxx/...; year in [1900, 2100];
                 title and >=1 author required
 E7 correspondence  respectively lists and explicit table rows/columns must
                  preserve condition-value pairing; qualifier numbers join E3
 E8 attribution  causal relations require causal evidence; sole/only/exclusive
                  cause wording requires explicit exclusivity in the evidence;
                  subject/object order around the evidence's causal cue must
                  match the assertion (E8_CAUSAL_DIRECTION_REVERSED)
 E9 comparison   comparative statements must retain the evidence's comparison
                  group in the statement or qualifiers.comparison_group
                  (E9_COMPARISON_GROUP_MISSING / _MISMATCH)
 W1 minimal     evidence quote > 600 chars warns "evidence_span_large"
 W2 direct/indirect: support=indirect requires a non-empty evidence.note
"""
from decimal import Decimal
from hashlib import sha256
import json, re, sys
from pathlib import Path

from locate_evidence import normalize, spans

RELATIONS = ["has_property", "measured_as", "improves_over", "outperforms",
             "causes", "enables", "inhibits", "requires", "correlates_with",
             "is_a", "part_of", "other"]
STRENGTHS = ["established", "suggestive", "speculative"]
SUPPORTS = ["direct", "indirect"]
CONF = ["high", "medium", "low"]

STRONG = re.compile(r"\b(prove[sd]?|confirm[sd]?|demonstrate[sd]? conclusively|"
                    r"establish(?:es|ed)?)\b|证实|证明|确定了|确证", re.I)
HEDGE = re.compile(r"\b(suggest[sd]?|may|might|likely|possibly|potential(?:ly)?|"
                   r"appears? to|preliminary)\b|表明|初步|可能|有望|推测", re.I)
NUM = re.compile(r"(?<![a-z0-9_.+-])[+-]?\d+(?:\.\d+)?(?:e[+-]?\d+)?(?!\d|\.\d)", re.I)
DOI = re.compile(r"^10\.\d{4,9}/\S+$")
QTY = re.compile(
    r"(?<![a-z0-9_.+-])(?P<value>[+-]?\d+(?:\.\d+)?(?:e[+-]?\d+)?)"
    r"\s*(?P<unit>%|°C|K|MPa|GPa|Pa|mV|V|mA|A|mol|mM|uM|µM|μM|M|nM|ppm|ppb|"
    r"days?|day|hours?|hrs?|hr|h|minutes?|mins?|min|weeks?|week|"
    r"years?|year|d|w|y)(?![a-z])",
    re.I,
)
UNIT_TOKEN = re.compile(
    r"(?<![a-z])(?:%|°C|K|MPa|GPa|Pa|mV|V|mA|A|mol|mM|uM|µM|μM|M|nM|ppm|ppb|"
    r"days?|day|hours?|hrs?|hr|h|minutes?|mins?|min|weeks?|week|years?|year|d|w|y)(?![a-z])",
    re.I,
)
SOLE_CAUSE = re.compile(
    r"\b(?:sole|only|unique|exclusive)(?:\s+[a-z-]+){0,3}\s+"
    r"(?:cause|reason|factor|driver|mechanism)\b|"
    r"\b(?:solely|entirely|exclusively)\s+(?:due|attributable|caused|driven)\b|"
    r"\balone\b|"
    r"唯一(?:的)?(?:原因|因素|机制)|完全(?:归因于|由)|仅(?:由|因)",
    re.I,
)
CAUSAL_CUES = {
    "causes": re.compile(
        r"\b(?:cause[sd]?|causing|due to|attribut\w*|because|therefore|thus|"
        r"leads? to|results? in|driven by|responsible for)\b|归因|导致|由于", re.I),
    "enables": re.compile(
        r"\b(?:enabl\w*|allow\w*|facilitat\w*|permit\w*|promot\w*)\b|使|促进", re.I),
    "inhibits": re.compile(
        r"\b(?:inhibit\w*|suppress\w*|retard\w*|prevent\w*|reduc\w*)\b|抑制|降低", re.I),
    "requires": re.compile(
        r"\b(?:requir\w*|depend\w*|necessary|essential)\b|需要|依赖|必需", re.I),
}

def qty_records(text):
    """Return normalized quantities in their original textual order."""
    records = []
    for match in QTY.finditer(str(text)):
        unit = match.group("unit").lower()
        unit = {"day": "d", "days": "d", "hour": "h", "hours": "h",
                "hr": "h", "hrs": "h", "minute": "min", "minutes": "min",
                "mins": "min", "week": "w", "weeks": "w",
                "year": "y", "years": "y"}.get(unit, unit)
        records.append({"value": Decimal(match.group("value")), "unit": unit,
                        "token": match.group(0), "start": match.start()})
    return records


def respectively_maps(text):
    """Extract ordered condition->value maps from respectively sentences.

    Only unit-bearing numeric lists are mapped. Each returned item identifies
    the two units so an assertion can be checked without comparing unrelated
    numbers that merely occur in the same evidence sentence.
    """
    mappings = []
    sentences = re.split(r"(?<=[.!?])\s+|\n{2,}", text)
    for sentence in sentences:
        if not re.search(r"\brespectively\b", sentence, re.I):
            continue
        records = qty_records(sentence)
        units = list(dict.fromkeys(
            r["unit"] for r in records
            if sum(x["unit"] == r["unit"] for x in records) >= 2))
        for i, condition_unit in enumerate(units):
            for value_unit in units[i + 1:]:
                conditions = [r for r in records if r["unit"] == condition_unit]
                values = [r for r in records if r["unit"] == value_unit]
                if len(conditions) < 2 or len(conditions) != len(values):
                    continue
                if max(r["start"] for r in conditions) >= min(r["start"] for r in values):
                    continue
                mappings.append({
                    "condition_unit": condition_unit, "value_unit": value_unit,
                    "pairs": {c["value"]: v["value"]
                              for c, v in zip(conditions, values)},
                    "sentence": sentence.strip(),
                })
    return mappings


def pipe_tables(text):
    """Parse pipe tables into headers and rows; ignore Markdown separators."""
    tables, block = [], []

    def flush():
        if not block:
            return
        rows = [[cell.strip() for cell in line.strip().strip("|").split("|")]
                for line in block]
        rows = [row for row in rows
                if not all(re.fullmatch(r":?-{3,}:?", cell or "") for cell in row)]
        if len(rows) >= 2 and len(rows[0]) >= 2 and all(
                len(row) == len(rows[0]) for row in rows):
            tables.append({"headers": rows[0], "rows": rows[1:]})
        block.clear()

    for line in str(text).splitlines():
        if line.count("|") >= 2:
            block.append(line)
        else:
            flush()
    flush()
    return tables


def check_condition_value_correspondence(a, evidence_text, errors, warnings):
    """E7: verify age/condition-value pairing, not just number presence."""
    aid = a.get("id", "<no id>")
    stmt = str(a.get("statement", ""))
    qualifiers = a.get("qualifiers", {})
    qualifier_text = json.dumps(qualifiers, ensure_ascii=False) if isinstance(qualifiers, dict) else str(qualifiers)
    obj = a.get("object", {})
    obj_value = obj.get("value") if isinstance(obj, dict) else None
    obj_unit = str(obj.get("unit", "")).lower() if isinstance(obj, dict) and obj.get("unit") is not None else None
    statement_records = qty_records(stmt)
    condition_records = qty_records(stmt + " " + qualifier_text)
    checked = set()

    for mapping in respectively_maps(evidence_text):
        value_unit = mapping["value_unit"]
        target_values = [r["value"] for r in statement_records if r["unit"] == value_unit]
        if obj_value is not None and obj_unit == value_unit:
            target_values.append(Decimal(str(obj_value)))
        target_values = list(dict.fromkeys(target_values))
        if len(target_values) != 1:
            continue
        for condition in condition_records:
            if condition["unit"] != mapping["condition_unit"]:
                continue
            if condition["value"] not in mapping["pairs"]:
                continue
            expected = mapping["pairs"][condition["value"]]
            actual = target_values[0]
            key = (condition["value"], condition["unit"], value_unit, actual)
            if expected != actual and key not in checked:
                err(errors, aid, "E7_CONDITION_VALUE_MISMATCH",
                    "condition %s %s is paired with %s %s in the respectively "
                    "evidence, but the assertion assigns %s %s" %
                    (condition["value"], condition["unit"], expected,
                     value_unit, actual, value_unit))
                checked.add(key)

    # Table checks apply only when subject row and condition column are explicit.
    subject = a.get("subject", {})
    subject_text = normalize(str(subject.get("text", "")) if isinstance(subject, dict) else "")[0].strip()
    for table in pipe_tables(evidence_text):
        row = next((row for row in table["rows"] if row and
                    normalize(row[0])[0].strip() == subject_text), None)
        if row is None:
            continue
        for col_index, header in enumerate(table["headers"]):
            header_qty = qty_records(header)
            if col_index >= len(row):
                continue
            conditions_in_header = [q for q in header_qty if any(
                r["unit"] == q["unit"] and r["value"] == q["value"] for r in condition_records)]
            if len(conditions_in_header) != 1:
                continue
            condition = conditions_in_header[0]
            cell = row[col_index]
            cell_values = NUM.findall(cell)
            if len(cell_values) != 1 or obj_value is None:
                continue
            header_value_units = [match.group(0).lower() for match in UNIT_TOKEN.finditer(header)
                                  if match.group(0).lower() != condition["unit"]]
            cell_quantities = qty_records(cell)
            cell_unit = cell_quantities[0]["unit"] if len(cell_quantities) == 1 else None
            expected_unit = cell_unit or (header_value_units[0] if header_value_units else None)
            if expected_unit and obj_unit and expected_unit != obj_unit:
                err(errors, aid, "E7_TABLE_UNIT_MISMATCH",
                    "subject row '%s', condition column '%s' uses unit %s, "
                    "but assertion object.unit is %s" %
                    (row[0], header, expected_unit, obj_unit))
            expected = Decimal(cell_values[0])
            actual = Decimal(str(obj_value))
            if expected != actual:
                err(errors, aid, "E7_TABLE_CELL_MISMATCH",
                    "subject row '%s', condition column '%s' contains %s, "
                    "but assertion object.value is %s" %
                    (row[0], header, expected, actual))


def _norm_space(text):
    return re.sub(r"\s+", " ", normalize(str(text))[0]).strip()


def check_causal_direction(a, direct_evidence_text, errors):
    """E8: causal direction must match the evidence.

    When subject and object both occur in the same evidence sentence around a
    causal cue, the subject must precede and the object follow the cue; the
    reversed arrangement asserts the opposite mechanism.
    """
    aid = a.get("id", "<no id>")
    relation = a.get("relation")
    cue = CAUSAL_CUES.get(relation)
    if not cue or not direct_evidence_text:
        return
    subject = a.get("subject", {})
    obj = a.get("object", {})
    subj_norm = _norm_space(subject.get("text", "") if isinstance(subject, dict) else "")
    obj_text = obj.get("text", "") if isinstance(obj, dict) else ""
    obj_norm = _norm_space(obj_text)
    if len(subj_norm) < 3 or len(obj_norm) < 3:
        return
    for sentence in re.split(r"(?<=[.!?])\s+|\n", direct_evidence_text):
        s = _norm_space(sentence)
        if not s:
            continue
        for match in cue.finditer(s):
            before, after = s[:match.start()], s[match.end():]
            subj_before, subj_after = subj_norm in before, subj_norm in after
            obj_before, obj_after = obj_norm in before, obj_norm in after
            if obj_before and subj_after and not (subj_before or obj_after):
                err(errors, aid, "E8_CAUSAL_DIRECTION_REVERSED",
                    "evidence places the object before and the subject after "
                    "the causal cue '%s'; the assertion reverses the causal "
                    "direction of the source" % match.group(0))


COMPARATIVE = re.compile(
    r"\b(?:higher|lower|greater|less|more|fewer|better|worse|faster|slower|"
    r"increas\w+|decreas\w+|improv\w+|enhanc\w+|reduc\w+|outperform\w*|exceed\w*)\b|"
    r"提高|降低|改善|增强|优于|高于|低于", re.I)
COMPARE_TARGET = re.compile(
    r"\b(?:than|compared (?:to|with)|versus|vs\.?|relative to)\s+([^,.;()\n]{2,80}?)"
    r"(?=[,.;()\n]|$|\s+(?:at|in|for|with|under|by|after)\b)", re.I)


def _comparison_targets(text):
    return {_norm_space(m.group(1)) for m in COMPARE_TARGET.finditer(text)
            if len(_norm_space(m.group(1))) >= 2}


def check_comparison_group(a, evidence_text, errors, warnings):
    """E9: comparative statements must keep the source's comparison group.

    A 'higher/improved/reduced' claim without its baseline is unverifiable; a
    claim naming a different baseline than the evidence misstates the result.
    The baseline may live in the statement itself or in qualifiers
    (comparison_group / baseline / comparator).
    """
    aid = a.get("id", "<no id>")
    stmt = str(a.get("statement", ""))
    if not COMPARATIVE.search(stmt) or not evidence_text:
        return
    ev_targets = _comparison_targets(evidence_text)
    if not ev_targets:
        return
    qualifiers = a.get("qualifiers", {})
    qualifier_text = json.dumps(qualifiers, ensure_ascii=False) \
        if isinstance(qualifiers, dict) else str(qualifiers)
    stmt_targets = _comparison_targets(stmt) | _comparison_targets(qualifier_text)
    stmt_norm = _norm_space(stmt + " " + qualifier_text)
    matched = {t for t in ev_targets if t in stmt_norm or
               any(t in st or st in t for st in stmt_targets)}
    if stmt_targets and not matched:
        err(errors, aid, "E9_COMPARISON_GROUP_MISMATCH",
            "statement compares against %s, but the evidence's comparison "
            "group is %s" % (sorted(stmt_targets), sorted(ev_targets)))
    elif not stmt_targets and not matched:
        err(errors, aid, "E9_COMPARISON_GROUP_MISSING",
            "statement is comparative but names no comparison group; the "
            "evidence compares against %s — record it in the statement or in "
            "qualifiers.comparison_group" % sorted(ev_targets))


def check_attribution(a, evidence_text, direct_evidence_text, errors):
    """E8: direct causal and exclusive-cause claims need explicit support."""
    aid = a.get("id", "<no id>")
    stmt = str(a.get("statement", ""))
    if SOLE_CAUSE.search(stmt) and not SOLE_CAUSE.search(evidence_text):
        err(errors, aid, "E8_UNSUPPORTED_SOLE_CAUSE",
            "statement asserts a sole/only/exclusive cause, but its evidence "
            "does not explicitly establish exclusivity")
    if SOLE_CAUSE.search(stmt) and re.search(
            r"\b(?:combined|joint|multiple|several)\b|共同|多种|多个", evidence_text, re.I):
        err(errors, aid, "E8_UNSUPPORTED_SOLE_CAUSE",
            "exclusive-cause wording conflicts with combined/multiple-factor evidence")
    relation = a.get("relation")
    cue = CAUSAL_CUES.get(relation)
    if cue and direct_evidence_text:
        negated = any(re.search(
            r"(?:\b(?:do|does|did|is|are|was|were|be|been)\s+not|\bnever)\s+$|不\s*$",
            direct_evidence_text[max(0, match.start() - 60):match.start()], re.I)
            for match in cue.finditer(direct_evidence_text))
        if negated:
            err(errors, aid, "E8_NEGATED_CAUSAL_EVIDENCE",
                "direct causal cue is locally negated and cannot support the positive assertion")
    if cue and direct_evidence_text and not cue.search(direct_evidence_text):
        err(errors, aid, "E8_UNSUPPORTED_CAUSAL_WORDING",
            "relation '%s' requires explicit causal wording in the evidence; "
            "correlation or numerical comparison alone is insufficient" % relation)


REQUIRED = ["id", "statement", "subject", "relation", "object", "strength",
            "evidence", "provenance", "confidence"]


def err(errors, aid, code, msg):
    errors.append({"assertion": aid, "code": code, "message": msg})


def warn(warnings, aid, code, msg):
    warnings.append({"assertion": aid, "code": code, "message": msg})


def check_one(a, npages, errors, warnings):
    if not isinstance(a, dict):
        err(errors, "<no id>", "E1", "entry is not an object")
        return
    aid = a.get("id", "<no id>")
    st = a.get("strength", {})
    cf = a.get("confidence", {})
    for k in REQUIRED:
        if k not in a:
            err(errors, aid, "E1", "missing required field: %s" % k)
    if "statement" in a and (not isinstance(a["statement"], str) or not a["statement"].strip()):
        err(errors, aid, "E1", "statement must be a nonempty string")
    subject_types = {"material", "method", "metric", "dataset", "device", "organism", "concept", "other"}
    for role in ("subject", "object"):
        v = a.get(role)
        if not isinstance(v, dict):
            err(errors, aid, "E1", "%s must be an object" % role)
        elif not isinstance(v.get("text"), str) or not v.get("text", "").strip():
            err(errors, aid, "E1", "%s.text must be a nonempty string" % role)
        if role == "subject" and isinstance(v, dict) and v.get("type") not in subject_types:
            err(errors, aid, "E1", "subject.type is outside the controlled vocabulary")
    if not isinstance(st, dict) or "source_wording" not in st:
        err(errors, aid, "E1", "strength must contain level and source_wording")
    elif not isinstance(st.get("source_wording"), str):
        err(errors, aid, "E1", "strength.source_wording must be a string")
    if not isinstance(cf, dict) or not isinstance(cf.get("basis"), str):
        err(errors, aid, "E1", "confidence must contain level and a string basis")
    if "id" in a and not re.match(r"^NP-\S+-A\d{3}$", str(a.get("id", ""))):
        warn(warnings, aid, "E1", "id should match NP-<case>-A000 pattern")
    rel = a.get("relation")
    if rel is not None and rel not in RELATIONS:
        err(errors, aid, "E1", "relation '%s' not in controlled vocabulary "
                               "(resources/relation-vocabulary.md)" % rel)
    if isinstance(st, dict) and st.get("level") not in STRENGTHS:
        err(errors, aid, "E1", "strength.level must be one of %s" % STRENGTHS)
    if isinstance(cf, dict) and cf.get("level") not in CONF:
        err(errors, aid, "E1", "confidence.level must be one of %s" % CONF)

    # --- provenance (E6) ---
    prov = a.get("provenance", {})
    if isinstance(prov, dict):
        if not str(prov.get("paper_title", "")).strip():
            err(errors, aid, "E6", "provenance.paper_title missing")
        if not isinstance(prov.get("authors"), list) or not prov.get("authors") or not all(
                isinstance(author, str) and author.strip() for author in prov.get("authors", [])):
            err(errors, aid, "E6", "provenance.authors must be a nonempty string array")
        if not isinstance(prov.get("source_file"), str) or not prov.get("source_file", "").strip():
            err(errors, aid, "E6", "provenance.source_file missing")
        if prov.get("version") is not None and prov.get("version") not in {
                "published", "preprint", "accepted", "unknown"}:
            err(errors, aid, "E1", "provenance.version outside controlled vocabulary")
        y = prov.get("year")
        if y is not None and not (isinstance(y, int) and 1900 <= y <= 2100):
            err(errors, aid, "E6", "provenance.year implausible: %r" % (y,))
        doi = prov.get("doi")
        if doi and not DOI.match(str(doi)):
            err(errors, aid, "E6", "provenance.doi malformed: %s" % doi)

    # --- evidence (E2, W1, W2) ---
    ev = a.get("evidence", [])
    if not isinstance(ev, list) or not ev:
        err(errors, aid, "E2", "assertion has no evidence span")
        ev = []
    quotes_norm = []
    quotes_raw = []
    direct_quotes_raw = []
    for j, e in enumerate(ev):
        tag = "%s/evidence[%d]" % (aid, j)
        if not isinstance(e, dict):
            err(errors, tag, "E1", "evidence entry is not an object")
            continue
        q = e.get("quote", "")
        pg = e.get("page")
        sup = e.get("support")
        if sup not in SUPPORTS:
            err(errors, tag, "E1", "support must be one of %s" % SUPPORTS)
        if sup == "indirect" and not str(e.get("note", "")).strip():
            warn(warnings, tag, "W2", "indirect evidence should carry a note "
                                      "explaining the inference step")
        if not isinstance(q, str) or not q.strip() or type(pg) is not int or pg < 1:
            err(errors, tag, "E2", "quote empty or page is not a positive integer")
            continue
        if len(q.strip()) > 600:
            warn(warnings, tag, "W1", "evidence span >600 chars; check minimal "
                                      "sufficiency (evidence-criteria.md)")
        qn, _ = normalize(q)
        if len(qn) < 12:
            err(errors, tag, "E2", "quote too short to verify (<12 normalized "
                                   "chars)")
            continue
        pnorm, imap = npages.get(pg, ("", []))
        located = list(spans(pnorm, imap, qn))
        if not located:
            where = [p for p, (t, m) in npages.items() if qn in t]
            if where:
                err(errors, tag, "E2", "MISMATCH quote is on page(s) %s, not "
                                       "page %d" % (where, pg))
            else:
                err(errors, tag, "E2", "NOT FOUND quote absent from extracted "
                                       "text (paraphrase suspected)")
            continue
        loc = e.get("locator")
        if loc is not None and (not isinstance(loc, dict) or (loc.get("start"), loc.get("end")) not in located):
            err(errors, tag, "E2", "locator does not match any raw span on the quoted page (rerun locate_evidence.py)")
            continue
        if loc is None and len(located) > 1:
            warn(warnings, tag, "W1", "quote repeats on the same page; record the intended raw span")
        quotes_norm.append(qn)
        quotes_raw.append(q)
        if sup == "direct":
            direct_quotes_raw.append(q)

    # --- numbers (E3) ---
    stmt = str(a.get("statement", ""))
    haystack = " ".join(quotes_norm)
    evidence_numbers = {Decimal(token) for token in NUM.findall(haystack)}
    obj = a.get("object")
    value = obj.get("value") if isinstance(obj, dict) else None
    tokens = dict.fromkeys(NUM.findall(normalize(stmt)[0]) + NUM.findall(normalize(str(value))[0]))
    qualifiers = a.get("qualifiers", {})
    if qualifiers:
        qualifier_text = json.dumps(qualifiers, ensure_ascii=False)
        tokens.update(dict.fromkeys(NUM.findall(normalize(qualifier_text)[0])))
    for tok in tokens:
        if Decimal(tok) not in evidence_numbers:
            err(errors, aid, "E3", "number '%s' in statement not found in its "
                                   "evidence quotes" % tok)

    # --- condition/value correspondence and attribution (E7, E8, E9) ---
    evidence_text = "\n".join(quotes_raw)
    if evidence_text:
        check_condition_value_correspondence(a, evidence_text, errors, warnings)
        check_attribution(a, evidence_text, "\n".join(direct_quotes_raw), errors)
        check_causal_direction(a, "\n".join(direct_quotes_raw), errors)
        check_comparison_group(a, evidence_text, errors, warnings)

    # --- strength (E4) ---
    if isinstance(st, dict):
        wording = st.get("source_wording")
        if st.get("level") == "established" and quotes_raw and not direct_quotes_raw:
            err(errors, aid, "E4", "established strength requires at least one verified direct quotation")
        if quotes_norm and isinstance(wording, str) and wording.strip() and all(
            normalize(wording)[0] not in quote for quote in quotes_norm
        ):
            warn(warnings, aid, "E4", "strength.source_wording is missing from the verified evidence spans")
        if STRONG.search(stmt) and HEDGE.search(haystack) \
                and not HEDGE.search(stmt):
            err(errors, aid, "E4", "statement uses strong wording but evidence "
                                   "is hedged; lower wording or mark strength "
                                   "suggestive")
        if st.get("level") == "established" and HEDGE.search(stmt):
            warn(warnings, aid, "E4", "strength=established but statement "
                                      "contains hedging words")


def stmt_key(s):
    return re.sub(r"[^0-9a-z一-鿿]", "", str(s).lower())


def stmt_tokens(s):
    """Word-level tokens (latin words/numbers or single CJK chars)."""
    return set(re.findall(r"[a-z0-9]+|[一-鿿]", str(s).lower()))


def validate(np_path, pages_path):
    """Validate the current files and return a newly computed report.

    This is the single core used by both the CLI and result assembly.  The
    returned hashes bind the report to the exact bytes read for this run.
    """
    np_path, pages_path = Path(np_path), Path(pages_path)
    with np_path.open(encoding="utf-8") as f:
        data = json.load(f)
    with pages_path.open(encoding="utf-8") as f:
        doc = json.load(f)
    assertions = data if isinstance(data, list) else data.get("assertions", [])
    npages = {}
    for rec in doc["pages"]:
        npages[rec["page"]] = normalize(rec["text"])

    errors, warnings = [], []
    for a in assertions:
        check_one(a, npages, errors, warnings)

    # E5 duplicate detection: normalized containment or word-token Jaccard >= 0.8
    keys = [(a.get("id", "?"), stmt_key(a.get("statement", "")),
             stmt_tokens(a.get("statement", ""))) for a in assertions if isinstance(a, dict)]
    for i in range(len(keys)):
        for j in range(i + 1, len(keys)):
            (id1, k1, t1), (id2, k2, t2) = keys[i], keys[j]
            if id1 == id2 and id1 != "?":
                err(errors, id1, "E5", "assertion identifier is duplicated")
            if not k1 or not k2:
                continue
            short, long_ = (k1, k2) if len(k1) <= len(k2) else (k2, k1)
            jac = len(t1 & t2) / max(1, len(t1 | t2))
            if short in long_ or jac >= 0.8:
                warn(warnings, "%s+%s" % (id1, id2), "E5",
                     "possible duplicate assertions; merge or differentiate "
                     "scope/conditions")

    return {
        "assertions_sha256": sha256(np_path.read_bytes()).hexdigest(),
        "pages_sha256": sha256(pages_path.read_bytes()).hexdigest(),
        "n_assertions": len(assertions),
        "n_errors": len(errors),
        "n_warnings": len(warnings),
        "errors": errors,
        "warnings": warnings,
        "passed": not errors,
    }


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(2)
    np_path, pages_path = sys.argv[1], sys.argv[2]
    report_path = sys.argv[3] if len(sys.argv) > 3 else None
    report = validate(np_path, pages_path)
    txt = json.dumps(report, ensure_ascii=False, indent=1)
    if report_path:
        with open(report_path, "w", encoding="utf-8") as f:
            f.write(txt)
    print(txt)
    sys.exit(1 if report["errors"] else 0)


if __name__ == "__main__":
    main()
