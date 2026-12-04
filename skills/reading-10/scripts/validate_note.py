"""Check a structured note against its local schema, references and source bundle."""

import argparse
from datetime import datetime
from decimal import Decimal
import json
from hashlib import sha256
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import sys

from jsonschema import Draft202012Validator


SCHEMA = Path(__file__).resolve().parents[1] / "references" / "paper-note.schema.json"
CLAIM_KINDS = {
    "direct_observation": "author_reported",
    "author_interpretation": "author_reported",
    "ai_inference": "researcher_inference",
    "human_insight": "researcher_inference",
    "unverified_hypothesis": "proposed",
}
NUMERIC = re.compile(r"(?<![a-z0-9_.+-])[+-]?\d+(?:\.\d+)?(?:e[+-]?\d+)?(?!\d|\.\d)", re.I)
INTERPRETATION = re.compile(
    r"\b(?:attribut\w*|suggest\w*|interpret\w*|explain\w*|because|due to|"
    r"may|might|likely|implies|indicat\w*|hypothes\w*)\b|"
    r"归因|表明|说明|解释|由于|因此|可能|推测", re.I
)
OBSERVATION_INTERPRETATION = re.compile(
    r"\b(?:attributed to|suggests? that|explained by|because|due to|sole cause|only cause|"
    r"hypothesi[sz]ed|caus\w+|leads? to|driven by|responsible for)\b|归因于|由于|因此|"
    r"唯一原因|仅由|推测|导致|所致", re.I
)
LIMITATION_CUE = re.compile(
    r"\b(?:not (?:evaluated|assessed|tested|measured|observed|investigated)|"
    r"no significant|failed to|limitations?|future work|remains? (?:unclear|unresolved|"
    r"unaddressed|open)|did not (?:improve|increase|reduce|change))\b|"
    r"局限|不足|尚未评估|未评估|未能|不显著|有待", re.I
)


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def index_records(records, key):
    result = {}
    for record in records:
        identity = record[key]
        if identity in result:
            raise ValueError(f"duplicate {key}: {identity}")
        result[identity] = record
    return result


def check_ids(values, index, field):
    missing = set(values) - index.keys()
    if missing:
        raise ValueError(f"{field}: unknown IDs {', '.join(sorted(missing))}")


def check_locator(locator, document, field):
    if locator["kind"] == "pdf_page":
        count = document.get("file", {}).get("page_count")
        if count is not None and locator["page_index"] > count:
            raise ValueError(f"{field}.page_index: beyond source page count")
    if locator["kind"] == "markdown_line" and locator["line_start"] > locator["line_end"]:
        raise ValueError(f"{field}: line range is reversed")
    if "bbox" in locator:
        left, top, right, bottom = locator["bbox"]
        if not (0 <= left <= right <= 1 and 0 <= top <= bottom <= 1):
            raise ValueError(f"{field}.bbox: invalid normalized region")


def linked_excerpts(claim, evidence, relations=None):
    excerpts = []
    for link in claim["evidence_links"]:
        if relations is not None and link["relation"] not in relations:
            continue
        record = evidence[link["evidence_id"]]
        text = record.get("excerpt", {}).get("text", "").strip()
        if not text:
            raise ValueError(
                f"{claim['claim_id']}: linked evidence {link['evidence_id']} lacks a verbatim excerpt"
            )
        excerpts.append(text)
    return excerpts


def numeric_tokens(text):
    return {Decimal(token) for token in NUMERIC.findall(text)}


QUANTITY = re.compile(
    r"(?<![a-z0-9_.+-])(?P<value>[+-]?\d+(?:\.\d+)?)\s*"
    r"(?P<unit>%|°C|MPa|GPa|Pa|mV|V|mA|A|days?|d|hours?|h|weeks?|w|years?|y)(?![a-z])",
    re.I,
)


def quantities(text):
    records = []
    for match in QUANTITY.finditer(text):
        unit = match.group("unit").lower()
        unit = {"day": "d", "days": "d", "hour": "h", "hours": "h",
                "week": "w", "weeks": "w", "year": "y", "years": "y"}.get(unit, unit)
        records.append((Decimal(match.group("value")), unit))
    return records


CONDITION_UNITS = {"d", "h", "w", "y", "°c"}


def check_condition_value_pairs(claim, support_text):
    """Condition–value fidelity for direct observations.

    1. Statement carries one explicit condition (time/temperature): the claimed
       values must be paired with that condition in the same source clause.
    2. Statement carries a value but no condition: if the supporting clause
       pairs the value with an explicit condition, the statement must keep it —
       a bare value stripped of its boundary is a misquote.
    """
    statement_quantities = quantities(claim["statement"])
    conditions = [item for item in statement_quantities if item[1] in CONDITION_UNITS]
    values = [item for item in statement_quantities if item not in conditions]
    clauses = [clause for clause in re.split(r"[;\n]+|(?<=[.!?])\s+", support_text)
               if clause.strip()]
    if len(conditions) == 1 and values:
        condition = conditions[0]
        matching = [clause for clause in clauses if condition in quantities(clause)]
        if matching and not any(all(value in quantities(clause) for value in values)
                                for clause in matching):
            raise ValueError(
                f"{claim['claim_id']}: condition-value mismatch; {condition[0]} {condition[1]} "
                "is not paired with the claimed value in the same supporting clause"
            )
    if not conditions and values:
        for clause in clauses:
            clause_quantities = quantities(clause)
            clause_conditions = [item for item in clause_quantities
                                 if item[1] in CONDITION_UNITS]
            if clause_conditions and any(value in clause_quantities for value in values):
                raise ValueError(
                    f"{claim['claim_id']}: boundary condition omitted; the supporting "
                    "clause pairs the claimed value with an explicit condition "
                    f"({', '.join(f'{c[0]} {c[1]}' for c in clause_conditions)}) that the "
                    "statement must retain"
                )


def check_claim_semantics(claim, evidence):
    claim_id = claim["claim_id"]
    epistemic = claim["epistemic_kind"]
    if not claim["evidence_links"]:
        return
    linked_excerpts(claim, evidence)  # Every cited source must contain checkable text.
    if epistemic not in {"direct_observation", "author_interpretation"}:
        return
    support = linked_excerpts(claim, evidence, {"support"})
    support_text = "\n".join(support)
    context = json.dumps(claim.get("context", {}), ensure_ascii=False)
    missing = numeric_tokens(claim["statement"] + " " + context) - numeric_tokens(support_text)
    if missing:
        raise ValueError(
            f"{claim_id}: numeric values/conditions absent from support excerpts: "
            + ", ".join(sorted(map(str, missing)))
        )
    if epistemic == "direct_observation":
        check_condition_value_pairs(claim, support_text)
    if epistemic == "direct_observation" and OBSERVATION_INTERPRETATION.search(claim["statement"]):
        raise ValueError(
            f"{claim_id}: direct_observation contains attribution or sole-cause wording; "
            "use author_interpretation or ai_inference"
        )
    if epistemic == "author_interpretation" and not INTERPRETATION.search(support_text):
        raise ValueError(
            f"{claim_id}: author_interpretation needs explicit attribution/interpretation "
            "wording in a supporting excerpt; statement wording alone is insufficient"
        )


def check_claims(claims, evidence, run_id):
    human_claim_ids = set()
    for claim_id, claim in claims.items():
        epistemic = claim["epistemic_kind"]
        if claim["created_by_run_id"] != run_id or claim["kind"] != CLAIM_KINDS[epistemic]:
            raise ValueError(f"{claim_id}: inconsistent creation run or epistemic kind")
        links = claim["evidence_links"]
        check_ids((link["evidence_id"] for link in links), evidence, claim_id)
        if epistemic in {"direct_observation", "author_interpretation"} and not any(
            link["relation"] == "support" for link in links
        ):
            raise ValueError(f"{claim_id}: {epistemic} needs a supporting source link")
        if epistemic == "ai_inference" and not links:
            raise ValueError(f"{claim_id}: {epistemic} needs source evidence")
        if epistemic == "human_insight":
            if "human_input" not in claim:
                raise ValueError(f"{claim_id}: human insight requires confirmed human input")
            human_claim_ids.add(claim_id)
        elif "human_input" in claim:
            raise ValueError(f"{claim_id}: human input field requires kind human_insight")
        check_claim_semantics(claim, evidence)
        status = claim["review_status"]
        if epistemic == "unverified_hypothesis" and status == "verified":
            raise ValueError(f"{claim_id}: an unverified hypothesis cannot be verified")
        if status == "verified" and ("review_confirmation" not in claim or
                                     not any(link["relation"] == "support" for link in links)):
            raise ValueError(f"{claim_id}: verified needs review confirmation and support evidence")
    return human_claim_ids


def check_source(bundle, source, documents, evidence):
    if source["bundle_id"] not in bundle["run"]["parent_bundle_ids"]:
        raise ValueError("run.parent_bundle_ids: source bundle is missing")
    upstream = index_records(source["evidence"], "evidence_id")
    for evidence_id in upstream.keys() & evidence.keys():
        if upstream[evidence_id] != evidence[evidence_id]:
            raise ValueError(f"{evidence_id}: upstream evidence changed")
    if upstream and not upstream.keys() & evidence.keys():
        raise ValueError("evidence: no original evidence reused from the supplied source bundle")
    for old in source["documents"]:
        entry = documents.get(old["document_id"])
        if entry is None:
            continue
        for key in ("sha256", "page_count"):
            if key in old.get("file", {}) and entry.get("file", {}).get(key) != old["file"][key]:
                raise ValueError(f"{entry['document_id']}: source {key} changed")
        if "doi" in old["metadata"] and entry["metadata"].get("doi") != old["metadata"]["doi"]:
            raise ValueError(f"{entry['document_id']}: source DOI record changed")
    for issue in source["issues"]:
        if issue not in bundle["issues"]:
            raise ValueError(f"issues: missing upstream issue {issue['code']}")


def validate_note(bundle, source=None, output_directory=None):
    schema = load_json(SCHEMA)
    Draft202012Validator.check_schema(schema)
    error = next(Draft202012Validator(schema).iter_errors(bundle), None)
    if error is not None:
        raise ValueError(f"{error.json_path}: {error.message}")

    run = bundle["run"]
    for field in ("started_at", "finished_at"):
        if field in run and datetime.fromisoformat(run[field].replace("Z", "+00:00")).utcoffset() is None:
            raise ValueError(f"run.{field}: expected a timestamp with a time zone")
    documents = index_records(bundle["documents"], "document_id")
    evidence = index_records(bundle["evidence"], "evidence_id")
    source_lines = {}
    for identity, document in documents.items():
        file_path = document.get("file", {}).get("path")
        if file_path and (PurePosixPath(file_path).is_absolute() or PureWindowsPath(file_path).drive or
                          "\\" in file_path or ".." in PurePosixPath(file_path).parts):
            raise ValueError(f"{identity}.file.path: expected a portable relative path")
        if output_directory is not None and file_path:
            base = output_directory.resolve()
            source_path = (base / file_path).resolve()
            try:
                source_path.relative_to(base)
            except ValueError:
                raise ValueError(f"{identity}.file.path: source resolves outside the note directory")
            payload = source_path.read_bytes()
            actual_digest = sha256(payload).hexdigest()
            if actual_digest != document["file"]["sha256"]:
                raise ValueError(f"{identity}.file.sha256: source file content does not match the declared hash")
            if document["file"].get("media_type", "").startswith("text/"):
                source_lines[identity] = payload.decode("utf-8-sig").splitlines()
        for block in document.get("blocks", []):
            check_ids(block["evidence_ids"], evidence, f"{identity}.blocks")
            if any(evidence[evidence_id]["document_id"] != identity for evidence_id in block["evidence_ids"]):
                raise ValueError(f"{identity}.blocks: evidence belongs to another document")
    for identity, record in evidence.items():
        check_ids([record["document_id"]], documents, identity)
        check_locator(record["locator"], documents[record["document_id"]], identity)
        locator = record["locator"]
        lines = source_lines.get(record["document_id"])
        if locator["kind"] == "markdown_line" and lines is not None:
            first, last = locator["line_start"], locator["line_end"]
            excerpt = record.get("excerpt", {}).get("text", "")
            if last > len(lines) or (excerpt and " ".join(excerpt.split()) not in
                                     " ".join("\n".join(lines[first - 1:last]).split())):
                raise ValueError(f"{identity}: excerpt does not match the cited source lines")

    claims = index_records(bundle["claims"], "claim_id")
    human_claim_ids = check_claims(claims, evidence, run["run_id"])

    # 负结果与局限：可选 limitations 数组登记原文的负结果/局限条目；
    # 若证据摘录本身含局限线索却未登记任何条目，视为遗漏（成功笔记）。
    limitations = bundle.get("limitations", [])
    for index, item in enumerate(limitations):
        field = f"limitations[{index}]"
        check_ids(item.get("claim_ids", []), claims, field)
        check_ids(item.get("evidence_ids", []), evidence, field)
        check_ids(item["document_ids"], documents, field)
        for evidence_id in item.get("evidence_ids", []):
            if evidence[evidence_id]["document_id"] not in item["document_ids"]:
                raise ValueError(f"{field}: evidence belongs outside the declared documents")
    if run["status"] == "succeeded":
        cue_sources = [
            record["excerpt"]["text"] for record in evidence.values()
            if record.get("excerpt") and LIMITATION_CUE.search(record["excerpt"]["text"])
        ]
        if cue_sources and not limitations and not bundle.get("not_reported"):
            raise ValueError(
                "limitations: source excerpts contain limitation/negative-result cues "
                "but neither limitations nor not_reported records any entry"
            )
    covered_claims = set()
    for section in bundle["note"]["sections"]:
        check_ids(section["claim_ids"], claims, f"note.sections[{section['title']}]")
        covered_claims.update(section["claim_ids"])
    if run["status"] == "succeeded" and (not claims or claims.keys() - human_claim_ids - covered_claims):
        raise ValueError("note.sections: successful note needs claims assigned to source-aligned sections")
    index_records(bundle["artifacts"], "artifact_id")
    paths = index_records(bundle["artifacts"], "path")
    expected_paths = {"paper-note.md", "paper-note.json"}
    if human_claim_ids:
        expected_paths.add("personal-insights.md")
    if paths.keys() != expected_paths:
        raise ValueError("artifacts: expected paper-note.md and paper-note.json; personal-insights.md requires confirmed human input")
    for path, artifact in paths.items():
        media_type = "application/json" if path.endswith(".json") else "text/markdown"
        if artifact["created_by_run_id"] != run["run_id"] or artifact["media_type"] != media_type:
            raise ValueError(f"{path}: invalid artifact media type or creation run")
        check_ids(artifact["evidence_ids"], evidence, path)
        check_ids(artifact["claim_ids"], claims, path)
        if path == "personal-insights.md" and set(artifact["claim_ids"]) != human_claim_ids:
            raise ValueError("personal-insights.md: expected confirmed human insight references")
        if output_directory is not None and not (output_directory / path).read_text(encoding="utf-8").strip():
            raise ValueError(f"{path}: expected nonempty artifact")

    for issue in bundle["issues"]:
        for field, index in (("document_id", documents), ("evidence_id", evidence), ("claim_id", claims)):
            if field in issue:
                check_ids([issue[field]], index, f"issues.{issue['code']}.{field}")
        if "locator" in issue and "document_id" in issue:
            check_locator(issue["locator"], documents[issue["document_id"]], f"issues.{issue['code']}.locator")
    for index, item in enumerate(bundle.get("not_reported", [])):
        field = f"not_reported[{index}]"
        check_ids(item["document_ids"], documents, field)
        check_ids(item.get("evidence_ids", []), evidence, field)
        for evidence_id in item.get("evidence_ids", []):
            if evidence[evidence_id]["document_id"] not in item["document_ids"]:
                raise ValueError(f"{field}: evidence belongs outside the declared searched documents")
    if source is not None:
        check_source(bundle, source, documents, evidence)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("note", type=Path)
    parser.add_argument("--source-bundle", type=Path)
    parser.add_argument("--check-files", action="store_true")
    args = parser.parse_args()
    try:
        source = load_json(args.source_bundle) if args.source_bundle else None
        validate_note(load_json(args.note), source, args.note.parent if args.check_files else None)
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"Invalid paper note: {error}", file=sys.stderr)
        return 1
    print("Valid paper note structure and references")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
