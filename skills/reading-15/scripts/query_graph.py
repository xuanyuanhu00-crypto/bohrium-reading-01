"""Query graph.json. Every answer returns the subgraph AND its evidence, so
each result can be traced back to the original paragraphs.

Exactly one query selector per run:
  --entity NAME      entity-centric subgraph (node + incident edges + evidence)
  --relation TYPE    all edges of a relation type + endpoint nodes + evidence
  --source SID       nodes/edges attributed to one paper (S1/S2)
  --conflicts        conflicts, kept_separate merge decisions, unresolved items
  --stats            graph statistics

Usage:
  python query_graph.py --graph graph.json --entity " graphite " [--out q1.json]
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from kgutil import dump_json, file_digest, load_json, normalize_name  # noqa: E402


QUERY_KINDS = {"entity", "relation", "source", "conflicts", "stats"}


def node_brief(n):
    return {"node_id": n["node_id"], "name": n["name"], "type": n["type"],
            "aliases": n.get("aliases", []), "attributes": n.get("attributes", {}),
            "sources": n.get("sources", []), "evidence": n.get("evidence", [])}


def edge_brief(e, names):
    return {"edge_id": e["edge_id"], "type": e["type"],
            "subject": e["subject"], "subject_name": names.get(e["subject"]),
            "object": e["object"], "object_name": names.get(e["object"]),
            "conditions": e.get("conditions", ""), "source_role": e.get("source_role"),
            "evidence": e.get("evidence", [])}


def query_graph(graph, selector, graph_sha256=None):
    """Execute a selector against an in-memory graph and return the full payload.

    This is the single query implementation used by both the CLI and result
    assembly. The caller supplies the current file digest when the payload is
    persisted; no status or digest is read from an existing query record.
    """
    if not isinstance(selector, dict):
        raise ValueError("query selector must be an object")
    kind = selector.get("kind")
    if kind not in QUERY_KINDS:
        raise ValueError("unknown query kind: %r" % (kind,))
    value = selector.get("value")
    if kind in {"entity", "relation", "source"} and not isinstance(value, str):
        raise ValueError("query kind %s requires a string value" % kind)

    nodes = graph.get("nodes", [])
    edges = graph.get("edges", [])
    names = {n["node_id"]: n["name"] for n in nodes}

    if kind == "entity":
        key = normalize_name(value)
        hits = [n for n in nodes
                if key and (key == normalize_name(n["name"])
                            or key in {normalize_name(a) for a in n.get("aliases", [])}
                            or key in normalize_name(n["name"]))]
        hit_ids = {n["node_id"] for n in hits}
        sub_edges = [e for e in edges if e["subject"] in hit_ids or e["object"] in hit_ids]
        neighbor_ids = {e["subject"] for e in sub_edges} | {e["object"] for e in sub_edges}
        result = {
            "query": {"kind": "entity", "value": value},
            "status": "ok" if hits else "no_result",
            "matched_nodes": [node_brief(n) for n in hits],
            "subgraph_edges": [edge_brief(e, names) for e in sub_edges],
            "neighbor_nodes": [node_brief(n) for n in nodes
                               if n["node_id"] in neighbor_ids - hit_ids],
        }
    elif kind == "relation":
        sub = [e for e in edges if e["type"] == value]
        involved = {e["subject"] for e in sub} | {e["object"] for e in sub}
        result = {
            "query": {"kind": "relation", "value": value},
            "status": "ok" if sub else "no_result",
            "edges": [edge_brief(e, names) for e in sub],
            "endpoint_nodes": [node_brief(n) for n in nodes if n["node_id"] in involved],
        }
    elif kind == "source":
        sub_nodes = [n for n in nodes if value in n.get("sources", [])]
        sub_edges = [e for e in edges if value in e.get("sources", [])]
        only = [n for n in sub_nodes if n.get("sources") == [value]]
        result = {
            "query": {"kind": "source", "value": value},
            "status": "ok" if sub_nodes or sub_edges else "no_result",
            "n_nodes_with_source": len(sub_nodes),
            "n_nodes_exclusive_to_source": len(only),
            "nodes": [node_brief(n) for n in sub_nodes],
            "edges": [edge_brief(e, names) for e in sub_edges],
        }
    elif kind == "conflicts":
        kept = [m for m in graph.get("merge_log", []) if m.get("decision") == "kept_separate"]
        result = {
            "query": {"kind": "conflicts"},
            "status": "ok",
            "conflicts": graph.get("conflicts", []),
            "kept_separate_decisions": kept,
            "unresolved": graph.get("unresolved", []),
        }
    else:
        result = {"query": {"kind": "stats"}, "status": "ok",
                  "stats": graph.get("stats", {})}

    if graph_sha256 is not None:
        result["graph_sha256"] = graph_sha256
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--graph", required=True)
    selectors = ap.add_mutually_exclusive_group(required=True)
    selectors.add_argument("--entity")
    selectors.add_argument("--relation")
    selectors.add_argument("--source")
    selectors.add_argument("--conflicts", action="store_true")
    selectors.add_argument("--stats", action="store_true")
    ap.add_argument("--out")
    args = ap.parse_args()

    graph = load_json(args.graph)
    if args.entity is not None:
        selector = {"kind": "entity", "value": args.entity}
    elif args.relation is not None:
        selector = {"kind": "relation", "value": args.relation}
    elif args.source is not None:
        selector = {"kind": "source", "value": args.source}
    elif args.conflicts:
        selector = {"kind": "conflicts"}
    else:
        selector = {"kind": "stats"}
    result = query_graph(graph, selector, file_digest(args.graph))
    if args.out:
        dump_json(result, args.out)
        print("query=%s status=%s -> %s" % (result["query"]["kind"], result["status"], args.out))
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
