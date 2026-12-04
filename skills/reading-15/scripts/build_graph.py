"""Assemble graph.json from extraction JSONL + alignment report + decisions.

- Stable node IDs (N0001...) and edge IDs (E0001...); with --existing, IDs of
  previously built nodes are preserved (incremental update) and a change_log
  records added/updated/merged/conflicting items.
- Every auto-merge and every adjudicated candidate pair lands in merge_log
  with decision + rationale.
- Each 'contradicts' edge generates a conflicts entry automatically.

Usage:
  python build_graph.py --corpus corpus.json --entities entities.jsonl \
    --relations relations.jsonl --alignment alignment.json \
    [--decisions decisions.jsonl] [--conflicts conflicts.jsonl] \
    [--existing old_graph.json] --out graph.json
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from kgutil import (CROSS_SOURCE_NEVER_MERGE, ENTITY_TYPES, RELATION_TYPES, dump_json, evidence_ok,  # noqa: E402
                    load_json, load_jsonl, normalize_name)

SOURCE_ROLES = {"author_claim", "citation_report"}


def source_ids(evidence):
    return {item["source_id"] for item in evidence if evidence_ok(item)}


def node_key(name, entity_type, evidence):
    scope = tuple(sorted(source_ids(evidence))) if entity_type in CROSS_SOURCE_NEVER_MERGE else ()
    return normalize_name(name), entity_type, scope


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", required=True)
    ap.add_argument("--entities", required=True)
    ap.add_argument("--relations", required=True)
    ap.add_argument("--alignment", required=True)
    ap.add_argument("--decisions")
    ap.add_argument("--conflicts")
    ap.add_argument("--existing")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    corpus = load_json(args.corpus)
    corpus_paragraph_ids = {p.get("paragraph_id") for p in corpus.get("paragraphs", [])}
    alignment = load_json(args.alignment)
    entities, ent_errors = load_jsonl(args.entities)
    relations, rel_errors = load_jsonl(args.relations)
    decisions, dec_errors = load_jsonl(args.decisions) if args.decisions else ([], [])
    conflict_recs, con_errors = load_jsonl(args.conflicts) if args.conflicts else ([], [])
    errors = ent_errors + rel_errors + dec_errors + con_errors
    warnings = []
    merge_log = []

    # Stable unique ids, computed exactly as in align_entities.py.
    uids = []
    name_count = {}
    for e in entities:
        nm = e.get("name") or ""
        name_count[nm] = name_count.get(nm, 0) + 1
        uids.append(nm if name_count[nm] == 1 else "%s#%d" % (nm, name_count[nm]))
    by_uid = dict(zip(uids, entities))

    def uid_of(ref):
        """Resolve a name or uid to a uid; None if unknown, 'AMBIG' if duplicate name."""
        if ref in by_uid:
            return ref
        matches = [u for u in uids if u.split("#")[0] == ref or u == ref]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            return "AMBIG"
        return None

    # Agent keep_separate decisions override auto-merge: pre-resolve them so a
    # decided pair is never merged by alignment.merge_groups. A keep_separate
    # pair inside an auto-merge group is split out before the merge applies;
    # the merge_log then records kept_separate (agent adjudication) instead of
    # a contradictory merged entry.
    keep_separate_pairs = set()
    for d in decisions:
        if d.get("decision") == "keep_separate":
            pair = (uid_of(d.get("a")), uid_of(d.get("b")))
            if all(uid not in (None, "AMBIG") for uid in pair):
                keep_separate_pairs.add(frozenset(pair))

    def split_group(member_uids):
        """Partition member_uids so no keep_separate pair shares a group."""
        parts = []
        for uid in member_uids:
            target = next((part for part in parts
                           if not any(frozenset((uid, other)) in keep_separate_pairs
                                      for other in part)), None)
            if target is None:
                parts.append([uid])
            else:
                target.append(uid)
        return parts

    # --- groups from alignment.merge_groups (uid-based) ---
    assigned = set()
    groups = []  # list of {"survivor_uid": uid, "member_uids": [uids]}
    for g in alignment.get("merge_groups", []):
        member_uids = g.get("member_uids") or [uid_of(m) for m in g.get("members", [])]
        member_uids = [u for u in member_uids if u in by_uid]
        if not member_uids:
            continue
        survivor_uid = g.get("survivor_uid") or member_uids[0]
        if survivor_uid not in by_uid:
            survivor_uid = member_uids[0]
        parts = split_group(member_uids)
        overridden = len(parts) > 1
        for part in parts:
            part_survivor = survivor_uid if survivor_uid in part else part[0]
            groups.append({"survivor_uid": part_survivor, "member_uids": part})
            assigned.update(part)
        if overridden:
            merge_log.append({
                "pair": g.get("members") or [by_uid[u]["name"] for u in member_uids],
                "decision": "kept_separate",
                "rationale": "agent keep_separate decision overrides auto-merge "
                             "candidate (homonym/insufficient-attributes pair)",
                "auto": False,
            })
        else:
            merge_log.append({
                "pair": g.get("members") or [by_uid[u]["name"] for u in member_uids],
                "decision": "merged",
                "rationale": "auto-merge per alignment (normalized name/alias match)",
                "auto": True,
            })
    for u in uids:
        if u not in assigned:
            groups.append({"survivor_uid": u, "member_uids": [u]})
            assigned.add(u)

    def group_of(ref):
        u = uid_of(ref)
        if u in (None, "AMBIG"):
            return None
        for gi, g in enumerate(groups):
            if u in g["member_uids"]:
                return gi
        return None

    # --- agent decisions on candidate pairs ---
    decided = set()
    for d in decisions:
        a, b = d.get("a"), d.get("b")
        decision = d.get("decision")
        rationale = d.get("rationale", "")
        resolved_pair = (uid_of(a), uid_of(b))
        if all(uid not in (None, "AMBIG") for uid in resolved_pair):
            decided.add(frozenset(resolved_pair))
        else:
            errors.append("decision references unknown or ambiguous entity: %s / %s" % (a, b))
            continue
        if decision == "merge":
            merge_evidence = d.get("evidence_paragraph_ids", [])
            if not rationale.strip() or not merge_evidence:
                errors.append("manual merge %s / %s requires textual rationale and evidence_paragraph_ids" % (a, b))
                continue
            if any(paragraph_id not in corpus_paragraph_ids for paragraph_id in merge_evidence):
                errors.append("manual merge %s / %s cites an unknown evidence paragraph" % (a, b))
                continue
            gi, gj = group_of(a), group_of(b)
            if gi is None or gj is None:
                errors.append("decision references unknown entity: %s / %s" % (a, b))
                continue
            if gi != gj:
                members = [by_uid[uid] for uid in groups[gi]["member_uids"] + groups[gj]["member_uids"]]
                types = {m.get("type") for m in members}
                evidence_sources = set().union(*(source_ids(m.get("evidence", [])) for m in members))
                if len(types) > 1 or (types & CROSS_SOURCE_NEVER_MERGE and len(evidence_sources) > 1):
                    errors.append("decision cannot merge different types or source-specific objects: %s / %s" % (a, b))
                    continue
                keep, drop = (gi, gj) if len(groups[gi]["member_uids"]) >= len(groups[gj]["member_uids"]) else (gj, gi)
                groups[keep]["member_uids"].extend(groups[drop]["member_uids"])
                groups[drop]["member_uids"] = []
                merge_log.append({"pair": [a, b], "pair_uids": list(resolved_pair), "decision": "merged",
                                  "rationale": rationale or "agent decision (no rationale given)",
                                  "auto": False,
                                  "evidence_paragraph_ids": d.get("evidence_paragraph_ids", [])})
        elif decision == "keep_separate":
            merge_log.append({"pair": [a, b], "pair_uids": list(resolved_pair), "decision": "kept_separate",
                              "rationale": rationale or "agent decision (no rationale given)",
                              "auto": False,
                              "evidence_paragraph_ids": d.get("evidence_paragraph_ids", [])})
        else:
            errors.append("decision for %s/%s has invalid decision '%s'" % (a, b, decision))
    groups = [g for g in groups if g["member_uids"]]

    # candidate pairs left undecided -> default keep_separate (safe), logged
    for pair in alignment.get("candidate_pairs", []):
        a, b = pair.get("a"), pair.get("b")
        candidate_uids = [pair.get("a_uid") or uid_of(a), pair.get("b_uid") or uid_of(b)]
        if frozenset(candidate_uids) in decided:
            continue
        merge_log.append({"pair": [a, b], "pair_uids": candidate_uids, "decision": "kept_separate",
                          "rationale": "default keep_separate: %s; no agent decision recorded"
                                       % pair.get("reason", ""),
                          "auto": True})
        warnings.append("candidate pair %s/%s had no agent decision; kept separate by default"
                        % (a, b))

    # --- existing graph (incremental update) ---
    existing_nodes = {}
    next_num = 1
    if args.existing:
        old = load_json(args.existing)
        for node in old.get("nodes", []):
            key = node_key(node.get("name"), node.get("type"), node.get("evidence", []))
            existing_nodes.setdefault(key, []).append(node)
            try:
                next_num = max(next_num, int(str(node.get("node_id", "N0"))[1:]) + 1)
            except ValueError:
                pass

    change_log = {"incremental": bool(args.existing), "added_nodes": [],
                  "updated_nodes": [], "preserved_node_ids": 0, "merged": merge_log,
                  "added_edges": [], "conflicts": []}

    # --- build nodes ---
    nodes = []
    name_to_node = {}  # any member name or alias (normalized) -> node_id
    uid_to_node = {}

    for g in groups:
        survivor = by_uid[g["survivor_uid"]]
        canonical = survivor["name"]
        members = [by_uid[u] for u in g["member_uids"]]
        etype = survivor.get("type")
        if etype not in ENTITY_TYPES:
            errors.append("node '%s': unknown type '%s'" % (canonical, etype))
            continue
        aliases, evidence, attributes = [], [], {}
        for m in members:
            for al in m.get("aliases", []) or []:
                if al not in aliases and al != canonical:
                    aliases.append(al)
            if m["name"] != canonical and m["name"] not in aliases:
                aliases.append(m["name"])
            for ev in m.get("evidence", []):
                if ev not in evidence:
                    evidence.append(ev)
            for k, v in (m.get("attributes") or {}).items():
                attributes.setdefault(k, v)
        for ev in evidence:
            if not evidence_ok(ev):
                errors.append("node '%s': incomplete evidence %r" % (canonical, ev))
        key = node_key(canonical, etype, evidence)
        choices = existing_nodes.get(key, [])
        old_node = choices.pop(0) if choices else None
        if old_node is not None:
            node_id = old_node["node_id"]
            old_ev = old_node.get("evidence", [])
            old_al = old_node.get("aliases", [])
            new_ev = [ev for ev in evidence if ev not in old_ev]
            new_al = [al for al in aliases if al not in old_al]
            merged_ev = old_ev + new_ev
            merged_al = old_al + new_al
            change_log["preserved_node_ids"] += 1
            if new_ev or new_al:
                change_log["updated_nodes"].append(node_id)
            evidence, aliases = merged_ev, merged_al
        else:
            node_id = "N%04d" % next_num
            next_num += 1
            if args.existing:
                change_log["added_nodes"].append(node_id)
        node = {
            "node_id": node_id,
            "name": canonical,
            "type": etype,
            "aliases": aliases,
            "attributes": attributes,
            "sources": sorted(source_ids(evidence)),
            "evidence": evidence,
        }
        nodes.append(node)
        uid_to_node.update({uid: node_id for uid in g["member_uids"]})
        for m in members:
            name_to_node.setdefault(normalize_name(m["name"]), set()).add(node_id)
            for al in m.get("aliases", []) or []:
                name_to_node.setdefault(normalize_name(al), set()).add(node_id)

    # --- build edges ---
    edges = []
    edge_index = {}
    edge_num = 1
    if args.existing:
        old = load_json(args.existing)
        current_ids = {node["node_id"] for node in nodes}
        for e in old.get("edges", []):
            try:
                edge_num = max(edge_num, int(str(e.get("edge_id", "E0"))[1:]) + 1)
            except ValueError:
                pass
            if {e["subject"], e["object"]} - current_ids:
                warnings.append("prior edge %s skipped because an endpoint is absent from current entities" % e["edge_id"])
                continue
            edges.append(e)
            edge_index[(e["type"], e["subject"], e["object"],
                        normalize_name(e.get("conditions", "")), e.get("source_role", "author_claim"),
                        tuple(sorted(source_ids(e.get("evidence", [])))))] = e

    nodes_by_id = {node["node_id"]: node for node in nodes}
    entity_names = {item.get("name") for item in entities}

    def resolve(ref, lineno, evidence_sources):
        if not isinstance(ref, str) or not ref.strip():
            errors.append("relation %d: empty subject/object" % lineno)
            return None
        if ref in uid_to_node and ref not in entity_names:
            return uid_to_node[ref]
        ids = name_to_node.get(normalize_name(ref))
        if not ids:
            errors.append("relation %d: '%s' not found among extracted entities" % (lineno, ref))
            return None
        if len(ids) > 1:
            compatible = [node_id for node_id in sorted(ids)
                          if evidence_sources <= set(nodes_by_id[node_id]["sources"])]
            if len(compatible) == 1:
                return compatible[0]
            errors.append("relation %d: '%s' is ambiguous across nodes %s"
                          % (lineno, ref, sorted(ids)))
            return None
        return next(iter(ids))

    for lineno, r in enumerate(relations, 1):
        rtype = r.get("type")
        if rtype not in RELATION_TYPES:
            errors.append("relation %d: unknown type '%s'" % (lineno, rtype))
            continue
        role = r.get("source_role", "author_claim")
        if role not in SOURCE_ROLES:
            errors.append("relation %d: source_role must be one of %s"
                          % (lineno, sorted(SOURCE_ROLES)))
            continue
        ev_list = r.get("evidence", [])
        if not ev_list or not all(evidence_ok(ev) for ev in ev_list):
            errors.append("relation %d (%s): evidence missing or incomplete" % (lineno, rtype))
            continue
        origins = source_ids(ev_list)
        subj = resolve(r.get("subject"), lineno, origins)
        obj = resolve(r.get("object"), lineno, origins)
        if not subj or not obj:
            continue
        ev_sources = sorted(origins)
        key = (rtype, subj, obj, normalize_name(r.get("conditions", "")), role, tuple(ev_sources))
        if key in edge_index:
            edge_index[key]["evidence"].extend(
                ev for ev in ev_list if ev not in edge_index[key]["evidence"])
            continue
        edge = {
            "edge_id": "E%04d" % edge_num,
            "type": rtype,
            "subject": subj,
            "object": obj,
            "conditions": r.get("conditions", ""),
            "source_role": role,
            "evidence": ev_list,
            "sources": ev_sources,
        }
        if len(ev_sources) > 1:
            edge["cross_source_evidence"] = True
            warnings.append(
                "edge %s (%s %s->%s) cites evidence from multiple papers; confirm it does "
                "not merge conditions/samples/values of different papers into one conclusion"
                % (edge["edge_id"], rtype, subj, obj))
        edges.append(edge)
        edge_index[key] = edge
        edge_num += 1
        if args.existing:
            change_log["added_edges"].append(edge["edge_id"])

    # --- conflicts ---
    conflicts = []
    node_name = {n["node_id"]: n["name"] for n in nodes}
    for e in edges:
        if e["type"] == "contradicts":
            conflicts.append({
                "topic": "%s contradicts %s" % (node_name.get(e["subject"], e["subject"]),
                                                node_name.get(e["object"], e["object"])),
                "refs": [e["edge_id"]],
                "note": "auto-generated from contradicts edge",
                "sources": e["sources"],
            })
    for c in conflict_recs:
        conflicts.append({
            "topic": c.get("topic", ""),
            "refs": c.get("refs", []),
            "note": c.get("note", ""),
            "sources": c.get("sources", []),
        })
    change_log["conflicts"] = [c["topic"] for c in conflicts]

    stats = {
        "n_nodes": len(nodes),
        "n_edges": len(edges),
        "nodes_by_type": {},
        "edges_by_type": {},
        "n_merge_log": len(merge_log),
        "n_conflicts": len(conflicts),
        "n_warnings": len(warnings),
    }
    for n in nodes:
        stats["nodes_by_type"][n["type"]] = stats["nodes_by_type"].get(n["type"], 0) + 1
    for e in edges:
        stats["edges_by_type"][e["type"]] = stats["edges_by_type"].get(e["type"], 0) + 1

    graph = {
        "case_id": corpus.get("case_id"),
        "sources": corpus.get("sources", []),
        "root_metadata": corpus.get("root_metadata", {}),
        "nodes": nodes,
        "edges": edges,
        "merge_log": merge_log,
        "conflicts": conflicts,
        "unresolved": [w for w in warnings if "candidate pair" in w],
        "change_log": change_log,
        "stats": stats,
    }
    dump_json(graph, args.out)
    for e in errors:
        print("ERROR: %s" % e)
    for w in warnings:
        print("WARNING: %s" % w)
    print("nodes=%d edges=%d merge_log=%d conflicts=%d errors=%d -> %s"
          % (len(nodes), len(edges), len(merge_log), len(conflicts), len(errors), args.out))
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
