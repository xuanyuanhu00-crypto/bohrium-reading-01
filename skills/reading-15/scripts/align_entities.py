"""Entity alignment: normalize names, auto-merge safe groups, emit cross-paper
candidate pairs for agent adjudication.

Rules (see resources/merge-rules.md):
- Same-paper duplicates (normalized name or alias match, same type): auto-merge.
- Cross-paper, type in CROSS_SOURCE_MERGEABLE, same normalized name, no
  conflicting shared attribute: auto-merge (concept-level identity).
- Cross-paper, type in CROSS_SOURCE_NEVER_MERGE: NEVER auto-merge; emit
  candidate pair with suggested=keep_separate (same term != same object).
- Type mismatch or attribute conflict: candidate pair, suggested=keep_separate.

Usage:
  python align_entities.py --entities entities.jsonl --out alignment.json
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from kgutil import (CROSS_SOURCE_MERGEABLE, ENTITY_TYPES, dump_json,  # noqa: E402
                    evidence_ok, load_jsonl, normalize_name)


def entry_sources(entry):
    return sorted({ev.get("source_id") for ev in entry.get("evidence", [])
                   if isinstance(ev, dict) and ev.get("source_id")})


def normalized_keys(entry):
    keys = {normalize_name(entry.get("name"))}
    for alias in entry.get("aliases", []) or []:
        keys.add(normalize_name(alias))
    return {k for k in keys if k}


def attr_conflict(a, b):
    """True if both define the same attribute key with different values."""
    aa, bb = a.get("attributes") or {}, b.get("attributes") or {}
    shared = set(aa) & set(bb)
    return [k for k in shared if str(aa[k]).strip() != str(bb[k]).strip()]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--entities", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    entries, errors = load_jsonl(args.entities)
    for err in errors:
        print("ERROR: %s" % err)
    if errors:
        sys.exit(2)

    warnings = []
    # Stable unique ids: name, or name#k for the k-th duplicate (file order).
    uids = []
    name_count = {}
    for e in entries:
        nm = e.get("name") or ""
        name_count[nm] = name_count.get(nm, 0) + 1
        uids.append(nm if name_count[nm] == 1 else "%s#%d" % (nm, name_count[nm]))

    for i, e in enumerate(entries):
        if not e.get("name"):
            print("ERROR: entry %d missing 'name'" % (i + 1))
            sys.exit(2)
        if e.get("type") not in ENTITY_TYPES:
            warnings.append("entry '%s': unknown type '%s'" % (e.get("name"), e.get("type")))
        if not e.get("evidence") or not all(evidence_ok(ev) for ev in e["evidence"]):
            warnings.append("entry '%s': missing or incomplete evidence "
                            "(need source_id+paragraph_id+quote)" % e.get("name"))

    # Union-find over entries.
    parent = list(range(len(entries)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        # Attach the higher root index to the lower one: the earliest entry
        # in file order (usually paper S1) stays the canonical survivor.
        ra, rb = find(a), find(b)
        if ra == rb:
            return
        if ra < rb:
            parent[rb] = ra
        else:
            parent[ra] = rb

    merges = []
    candidate_pairs = []

    def component_conflicts(i, j):
        ri, rj = find(i), find(j)
        left = [index for index in range(len(entries)) if find(index) == ri]
        right = [index for index in range(len(entries)) if find(index) == rj]
        return sorted({key for a in left for b in right
                       for key in attr_conflict(entries[a], entries[b])})

    def try_pair(i, j):
        a, b = entries[i], entries[j]
        keys_a, keys_b = normalized_keys(a), normalized_keys(b)
        if not (keys_a & keys_b):
            return
        same_type = a.get("type") == b.get("type")
        src_a, src_b = set(entry_sources(a)), set(entry_sources(b))
        cross_source = bool(src_a and src_b and not (src_a & src_b)) or src_a != src_b
        conflicts = attr_conflict(a, b) if same_type else []
        pair_base = {"a": a["name"], "b": b["name"], "a_uid": uids[i], "b_uid": uids[j],
                     "normalized": sorted(keys_a & keys_b)[0]}
        if not same_type:
            candidate_pairs.append(dict(pair_base, **{
                "reason": "type_mismatch (%s vs %s)" % (a.get("type"), b.get("type")),
                "suggested": "keep_separate"}))
            return
        if conflicts:
            candidate_pairs.append(dict(pair_base, **{
                "reason": "attribute_conflict on %s" % ", ".join(conflicts),
                "suggested": "keep_separate"}))
            return
        inherited = component_conflicts(i, j)
        if inherited:
            candidate_pairs.append(dict(pair_base, **{
                "reason": "component_attribute_conflict on %s" % ", ".join(inherited),
                "suggested": "keep_separate"}))
            return
        if not cross_source:
            union(i, j)
            merges.append({"survivor": a["name"], "absorbed": b["name"],
                           "rationale": "auto: same-paper duplicate (normalized name/alias match)",
                           "auto": True})
            return
        if a["type"] in CROSS_SOURCE_MERGEABLE:
            union(i, j)
            merges.append({
                "survivor": a["name"], "absorbed": b["name"],
                "rationale": "auto: cross-source normalized-name match, type %s is "
                             "concept-level mergeable; review recommended" % a["type"],
                "auto": True,
            })
        else:
            candidate_pairs.append(dict(pair_base, **{
                "reason": "type %s is never auto-merged across papers "
                          "(same term does not imply same object)" % a["type"],
                "suggested": "keep_separate"}))

    for i in range(len(entries)):
        for j in range(i + 1, len(entries)):
            try_pair(i, j)

    # Group survivors.
    groups = {}
    for i in range(len(entries)):
        groups.setdefault(find(i), []).append(i)
    merge_groups = []
    for root, members in groups.items():
        if len(members) > 1:
            merge_groups.append({
                "survivor": entries[root]["name"],
                "survivor_uid": uids[root],
                "members": [entries[m]["name"] for m in members],
                "member_uids": [uids[m] for m in members],
            })

    report = {
        "n_entries": len(entries),
        "entries": [{"uid": uids[i], "name": entries[i].get("name"),
                     "type": entries[i].get("type")} for i in range(len(entries))],
        "merge_groups": merge_groups,
        "merges": merges,
        "candidate_pairs": candidate_pairs,
        "warnings": warnings,
        "note": "candidate_pairs require agent decisions in decisions.jsonl "
                "(merge only with explicit textual rationale; default keep_separate)",
    }
    dump_json(report, args.out)
    print("entries=%d groups=%d auto_merges=%d candidate_pairs=%d warnings=%d -> %s"
          % (len(entries), len(merge_groups), len(merges),
             len(candidate_pairs), len(warnings), args.out))


if __name__ == "__main__":
    main()
