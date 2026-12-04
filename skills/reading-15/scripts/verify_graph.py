"""Verify graph.json against corpus.json (deterministic, 0 model requests).

Errors (exit 1):
  E1 evidence quote is not a verbatim substring of the cited paragraph
  E2 cited source_id / paragraph_id does not exist in corpus
  E3 edge endpoint node_id missing
  E4 node/edge type outside controlled vocabularies
  E5 alignment candidate pair without a merge_log entry
  E6 root DOI/title/authors (paper 1) attached to source S2
  E7 node or edge without any evidence
  E8 directional relation has invalid spans or explicit reverse-direction evidence

Warnings (report only):
  W1 edge with cross-source evidence (possible condition/value conflation)
  W2 orphan node (no edges)
  W3 duplicate quote reuse across many items
  W4 directional relation cannot be established from explicit spans/wording

Usage:
  python verify_graph.py --graph graph.json --corpus corpus.json \
    [--alignment alignment.json] --out verification.json
"""
import argparse
import os
import re
import sys
from collections import Counter
from itertools import combinations

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from kgutil import (CROSS_SOURCE_NEVER_MERGE, ENTITY_TYPES, RELATION_TYPES, dump_json, file_digest,  # noqa: E402
                    load_json, normalize_name)


DIRECTION_CUES = {
    "outperforms": re.compile(r"\b(?:outperform\w*|exceed\w*|surpass\w*|better than|superior to)\b", re.I),
    "uses": re.compile(r"\b(?:uses?|used|using)\b", re.I),
    "extends": re.compile(r"\b(?:extend\w*|building on|built on)\b", re.I),
    "evaluates_on": re.compile(r"\b(?:evaluat\w+|tested|benchmarked)\b", re.I),
    "measures": re.compile(r"\b(?:measur\w+|quantif\w+)\b", re.I),
    "applies_to": re.compile(r"\b(?:appl(?:y|ies|ied) to|applicable to)\b", re.I),
    "supports": re.compile(r"\b(?:support\w*|corroborat\w+)\b", re.I),
    "contradicts": re.compile(r"\b(?:contradict\w*|conflicts? with|inconsistent with)\b", re.I),
}


def norm_text(s):
    return " ".join(str(s).split())


def alias_positions(text, node):
    positions = []
    normalized_text = norm_text(text)
    aliases = sorted({node.get("name", ""), *(node.get("aliases") or [])}, key=len, reverse=True)
    for alias in aliases:
        alias = norm_text(alias).strip()
        if not alias:
            continue
        pattern = re.compile(r"(?<![\w])" + re.escape(alias) + r"(?![\w])", re.I)
        positions.extend(match.start() for match in pattern.finditer(normalized_text))
    return sorted(set(positions))


def span_matches_node(span, node):
    normalized_span = normalize_name(span)
    aliases = {normalize_name(node.get("name", ""))}
    aliases.update(normalize_name(alias) for alias in node.get("aliases") or [])
    return any(alias and (alias == normalized_span or alias in normalized_span) for alias in aliases)


def negated_before(text, position):
    prefix = text[max(0, position - 60):position]
    return bool(re.search(
        r"(?:\b(?:do|does|did|is|are|was|were|be|been)\s+not|\bnever|\bno)\s+$|不\s*$",
        prefix, re.I))


def check_edge_direction(edge, nodes_by_id):
    """Return (verified, unresolved, errors), respecting negation and condition clauses."""
    relation = edge.get("type")
    cue = DIRECTION_CUES.get(relation)
    if not cue:
        return 0, 0, []
    errors = []
    verified = 0
    unresolved = 0
    subject = nodes_by_id.get(edge.get("subject"), {})
    object_ = nodes_by_id.get(edge.get("object"), {})
    for index, evidence in enumerate(edge.get("evidence", [])):
        span_keys = {"subject_span", "relation_span", "object_span"}
        present = span_keys & evidence.keys()
        quote = norm_text(evidence.get("quote", ""))
        if present:
            if present != span_keys:
                errors.append("E8 edge %s evidence %d: incomplete direction spans" % (edge.get("edge_id"), index))
                continue
            subject_span = norm_text(evidence["subject_span"])
            relation_span = norm_text(evidence["relation_span"])
            object_span = norm_text(evidence["object_span"])
            positions = [quote.find(span) for span in (subject_span, relation_span, object_span)]
            if any(position < 0 for position in positions):
                errors.append("E8 edge %s evidence %d: direction span absent from quote" % (edge.get("edge_id"), index))
                continue
            if not span_matches_node(subject_span, subject) or not span_matches_node(object_span, object_):
                errors.append("E8 edge %s evidence %d: direction spans do not match edge endpoints" % (edge.get("edge_id"), index))
                continue
            if not cue.search(relation_span):
                errors.append("E8 edge %s evidence %d: relation_span lacks the %s cue" %
                              (edge.get("edge_id"), index, relation))
                continue
            if negated_before(quote, positions[1]) or negated_before(relation_span, cue.search(relation_span).start()):
                errors.append("E8 edge %s evidence %d: relation is negated" % (edge.get("edge_id"), index))
            elif positions[0] < positions[1] < positions[2]:
                verified += 1
            elif positions[2] < positions[1] < positions[0]:
                errors.append("E8 edge %s: evidence expresses the reverse direction" % edge.get("edge_id"))
            else:
                errors.append("E8 edge %s evidence %d: direction spans are not in subject-relation-object order" %
                              (edge.get("edge_id"), index))
            continue

        clauses = [clause for clause in re.split(r";|\bbut\b|\bhowever\b", quote, flags=re.I)
                   if clause.strip()]
        conditions = norm_text(edge.get("conditions", ""))
        if conditions:
            applicable = [clause for clause in clauses if conditions.casefold() in clause.casefold()]
            if not applicable:
                unresolved += 1
                continue
        else:
            applicable = clauses
        evidence_verified = 0
        matched = False
        for clause in applicable:
            subject_positions = alias_positions(clause, subject)
            object_positions = alias_positions(clause, object_)
            for match in cue.finditer(clause):
                before_subject = [p for p in subject_positions if p < match.start()]
                after_object = [p for p in object_positions if p > match.start()]
                before_object = [p for p in object_positions if p < match.start()]
                after_subject = [p for p in subject_positions if p > match.start()]
                forward = bool(before_subject and after_object)
                reverse = bool(before_object and after_subject)
                passive_by = bool(re.match(r"\s+by\b", clause[match.end():], re.I))
                if passive_by:
                    forward, reverse = reverse, forward
                if not (forward or reverse):
                    continue
                matched = True
                if negated_before(clause, match.start()):
                    errors.append("E8 edge %s: evidence negates %s" % (edge.get("edge_id"), relation))
                elif reverse and not forward:
                    errors.append("E8 edge %s: evidence expresses %s in the reverse direction" %
                                  (edge.get("edge_id"), relation))
                elif forward and not reverse:
                    evidence_verified += 1
                else:
                    unresolved += 1
        if not matched:
            unresolved += 1
        verified += evidence_verified
    return verified, unresolved, errors


def verify_graph(graph, corpus, alignment=None, graph_sha256=None):
    """Return a fresh verification report for in-memory graph/corpus/alignment.

    The function performs no file I/O and never trusts an existing report.
    ``graph_sha256`` is supplied by callers that loaded graph.json from disk.
    """
    para_index = {}
    for p in corpus.get("paragraphs", []):
        para_index[(p["source_id"], p["paragraph_id"])] = p.get("text", "")
    source_ids = {s["source_id"] for s in corpus.get("sources", [])}
    paragraph_ids = {p.get("paragraph_id") for p in corpus.get("paragraphs", [])}

    errors, warnings = [], []
    quote_counter = Counter()
    checked_quotes = [0, 0]  # [ok, total]

    def check_evidence(owner, ev_list):
        if not ev_list:
            errors.append("E7 %s: no evidence bound" % owner)
            return
        for ev in ev_list:
            sid, pid, quote = ev.get("source_id"), ev.get("paragraph_id"), ev.get("quote", "")
            if sid not in source_ids:
                errors.append("E2 %s: unknown source_id '%s'" % (owner, sid))
                continue
            text = para_index.get((sid, pid))
            if text is None:
                errors.append("E2 %s: paragraph '%s' not found in %s" % (owner, pid, sid))
                continue
            checked_quotes[1] += 1
            if norm_text(quote) and norm_text(quote) in norm_text(text):
                checked_quotes[0] += 1
                quote_counter[(sid, pid, norm_text(quote))] += 1
            else:
                errors.append("E1 %s: quote not verbatim in %s/%s: %.80r"
                              % (owner, sid, pid, quote))

    node_ids = set()
    for n in graph.get("nodes", []):
        nid = n.get("node_id", "?")
        if nid in node_ids:
            errors.append("E4 duplicate node identifier %s" % nid)
        node_ids.add(nid)
        if n.get("type") not in ENTITY_TYPES:
            errors.append("E4 node %s: unknown type '%s'" % (nid, n.get("type")))
        check_evidence("node %s (%s)" % (nid, n.get("name", "")), n.get("evidence", []))
        evid_sources = {ev.get("source_id") for ev in n.get("evidence", [])}
        if n.get("type") in CROSS_SOURCE_NEVER_MERGE and len(evid_sources) > 1:
            errors.append("E5 node %s: case-specific concept merges different papers" % nid)

    used_nodes = set()
    nodes_by_id = {node.get("node_id"): node for node in graph.get("nodes", [])}
    direction_stats = {"applicable_edges": 0, "verified_evidence": 0,
                       "unresolved_evidence": 0, "reversed_edges": 0}
    for e in graph.get("edges", []):
        eid = e.get("edge_id", "?")
        if e.get("type") not in RELATION_TYPES:
            errors.append("E4 edge %s: unknown type '%s'" % (eid, e.get("type")))
        for end in ("subject", "object"):
            if e.get(end) not in node_ids:
                errors.append("E3 edge %s: %s '%s' not a node" % (eid, end, e.get(end)))
            else:
                used_nodes.add(e[end])
        check_evidence("edge %s (%s)" % (eid, e.get("type", "")), e.get("evidence", []))
        if len({ev.get("source_id") for ev in e.get("evidence", [])}) > 1:
            warnings.append("W1 edge %s: cross-source evidence; confirm no conflation "
                            "of different papers' conditions/samples/values" % eid)
        if e.get("type") in DIRECTION_CUES:
            direction_stats["applicable_edges"] += 1
            verified, unresolved, direction_errors = check_edge_direction(e, nodes_by_id)
            direction_stats["verified_evidence"] += verified
            direction_stats["unresolved_evidence"] += unresolved
            if any("reverse direction" in message for message in direction_errors):
                direction_stats["reversed_edges"] += 1
            errors.extend(direction_errors)
            if not verified and not direction_errors:
                warnings.append("W4 edge %s: relation direction could not be established "
                                "from explicit spans or A-relation-B wording" % eid)

    for n in graph.get("nodes", []):
        if n["node_id"] not in used_nodes:
            warnings.append("W2 node %s (%s): orphan, no edges" % (n["node_id"], n["name"]))

    # E5: candidate pairs covered by merge_log
    if alignment:
        logged = set()
        logged_uids = set()
        for m in graph.get("merge_log", []):
            pair_uids = m.get("pair_uids") or []
            if len(pair_uids) == 2:
                logged_uids.add(frozenset(pair_uids))
            pair = m.get("pair", [])
            if len(pair) >= 2:
                logged.add((pair[0], pair[-1]))
                logged.add((pair[-1], pair[0]))
            elif len(pair) == 1:
                logged.add((pair[0], pair[0]))
        for pair in alignment.get("candidate_pairs", []):
            a, b = pair.get("a"), pair.get("b")
            uid_pair = [pair.get("a_uid"), pair.get("b_uid")]
            if all(uid_pair):
                found = frozenset(uid_pair) in logged_uids
            else:
                found = (a, b) in logged or any(
                    a in (m.get("pair") or []) and b in (m.get("pair") or [])
                    for m in graph.get("merge_log", []))
            if not found:
                errors.append("E5 candidate pair %s/%s has no merge_log entry" % (a, b))

    # A kept-separate pair contradicts an actual path of merges between its
    # endpoints. Sharing just one endpoint with a merge is consistent.
    known_pairs, named_pairs, ids_for_names = [], [], {}
    for m in graph.get("merge_log", []):
        decision = m.get("decision")
        keys = tuple(sorted(set(m.get("pair_uids") or [])))
        names = tuple(sorted(set(m.get("pair") or [])))
        if len(keys) == 2:
            known_pairs.append((keys, decision))
            if len(names) == 2:
                ids_for_names.setdefault(names, set()).add(keys)
        elif len(names) == 2 or decision == "merged":
            named_pairs.extend((pair, decision) for pair in combinations(names, 2))
    for names, decision in named_pairs:
        ids = ids_for_names.get(names, set())
        if len(ids) <= 1:
            known_pairs.append((next(iter(ids), names), decision))

    connected = {}

    def representative(node):
        while node in connected:
            node = connected[node]
        return node

    for (left, right), decision in known_pairs:
        if decision == "merged" and representative(left) != representative(right):
            connected[representative(left)] = representative(right)
    for (left, right), decision in known_pairs:
        if decision == "kept_separate" and representative(left) == representative(right):
            errors.append("E5 contradictory merge_log: pair %s recorded both "
                          "merged and kept_separate" % [left, right])

    for merge in graph.get("merge_log", []):
        if merge.get("decision") != "merged":
            continue
        pair = merge.get("pair") or []
        if not merge.get("auto", False):
            evidence_refs = merge.get("evidence_paragraph_ids") or []
            if not merge.get("rationale", "").strip() or not evidence_refs:
                errors.append("E5 manual merge %s: rationale and evidence_paragraph_ids required" % pair)
            elif any(ref not in paragraph_ids for ref in evidence_refs):
                errors.append("E5 manual merge %s: unknown evidence paragraph" % pair)
            else:
                evidence_text = norm_text(" ".join(
                    text for (_sid, pid), text in para_index.items() if pid in evidence_refs))
                names = {re.sub(r"#\d+$", "", str(name)).strip() for name in pair if str(name).strip()}
                if not names or any(normalize_name(name) not in normalize_name(evidence_text)
                                    for name in names):
                    errors.append("E5 manual merge %s: evidence paragraphs must mention the entities being merged" % pair)
        else:
            for node in graph.get("nodes", []):
                names = {node.get("name"), *(node.get("aliases") or [])}
                if (pair and any(name in names for name in pair) and
                        node.get("type") == "Material" and len(node.get("sources", [])) > 1):
                    errors.append("E5 node %s: cross-source %s auto-merge requires manual adjudication" %
                                  (node.get("node_id"), node.get("type")))

    # E6: root metadata isolation (root DOI/title/authors belong to paper 1 only)
    root_doi = (graph.get("root_metadata") or {}).get("doi")
    for s in graph.get("sources", []):
        if s.get("source_id") != "S1" and root_doi and s.get("doi") == root_doi:
            errors.append("E6 source %s carries paper-1 root DOI %s" % (s["source_id"], root_doi))

    for (sid, pid, _q), cnt in quote_counter.items():
        if cnt > 5:
            warnings.append("W3 quote reused %d times (%s/%s)" % (cnt, sid, pid))

    n_nodes = len(graph.get("nodes", []))
    return {
        "graph_sha256": graph_sha256,
        "status": "pass" if not errors else "fail",
        "errors": errors,
        "warnings": warnings,
        "quote_check": {"verbatim_ok": checked_quotes[0], "total": checked_quotes[1]},
        "direction_check": direction_stats,
        "coverage": {
            "nodes_with_evidence": sum(1 for n in graph.get("nodes", []) if n.get("evidence")),
            "nodes_total": n_nodes,
            "edges_with_evidence": sum(1 for e in graph.get("edges", []) if e.get("evidence")),
            "edges_total": len(graph.get("edges", [])),
            "orphan_nodes": n_nodes - len(used_nodes),
        },
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--graph", required=True)
    ap.add_argument("--corpus", required=True)
    ap.add_argument("--alignment")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    graph = load_json(args.graph)
    corpus = load_json(args.corpus)
    alignment = load_json(args.alignment) if args.alignment else None
    report = verify_graph(graph, corpus, alignment, file_digest(args.graph))
    dump_json(report, args.out)
    checked_quotes = report["quote_check"]
    print("status=%s errors=%d warnings=%d quotes=%d/%d verbatim -> %s"
          % (report["status"], len(report["errors"]), len(report["warnings"]),
             checked_quotes["verbatim_ok"], checked_quotes["total"], args.out))
    for error in report["errors"]:
        print("ERROR: %s" % error)
    return 1 if report["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
