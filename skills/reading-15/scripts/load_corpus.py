"""Load the two-paper corpus into a normalized corpus.json.

Discovers corpus-manifest.json / material.json / primary-material.json /
secondary-material.json under --input-dir (names may vary slightly; matched by
substring). Paragraph location IDs are the organizer's JATS paragraph IDs --
NOT PDF page numbers. Stdlib only.

Usage:
  python load_corpus.py --input-dir /input --out /app/work/corpus.json
"""
import argparse
import hashlib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from kgutil import dump_json, fail, load_json  # noqa: E402

ID_KEYS = ("paragraph_id", "jats_id", "pid", "p_id", "para_id", "id", "@id")
TEXT_KEYS = ("text", "content", "paragraph", "body", "paragraph_text")


def find_file(input_dir, *substrings):
    """First regular file whose lowercase name contains all substrings."""
    best = None
    for root, _dirs, files in os.walk(input_dir):
        for name in sorted(files):
            low = name.lower()
            if not low.endswith(".json"):
                continue
            if all(s in low for s in substrings):
                path = os.path.join(root, name)
                if best is None or len(path) < len(best):
                    best = path
    return best


def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def collect_paragraphs(node, out, path=""):
    """Recursively collect dicts having an id-like and a text-like key."""
    if isinstance(node, dict):
        id_val = next((node[k] for k in ID_KEYS if isinstance(node.get(k), str)), None)
        text_val = next((node[k] for k in TEXT_KEYS if isinstance(node.get(k), str)), None)
        if id_val is not None and text_val is not None:
            out.append({"paragraph_id": id_val.strip(), "text": text_val})
            return  # do not descend into a paragraph's own metadata
        for key, val in node.items():
            collect_paragraphs(val, out, "%s/%s" % (path, key))
    elif isinstance(node, list):
        for i, item in enumerate(node):
            collect_paragraphs(item, out, "%s[%d]" % (path, i))


def source_meta_from_manifest(manifest, role):
    """Best-effort per-source metadata for role ('primary'/'secondary')."""
    meta = {}
    if not isinstance(manifest, dict):
        return meta
    for key in ("sources", "materials", "files", "documents", "papers"):
        entries = manifest.get(key)
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            role_hint = str(entry.get("role", "") or entry.get("kind", "")).lower()
            fname = str(entry.get("file", "") or entry.get("path", "") or entry.get("name", "")).lower()
            if role in role_hint or role in fname:
                for mkey in ("doi", "title", "authors", "license", "sha256", "hash"):
                    if mkey in entry:
                        meta[mkey] = entry[mkey]
                return meta
    return meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input-dir", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    warnings = []
    manifest_path = find_file(args.input_dir, "manifest")
    material_path = find_file(args.input_dir, "material") or find_file(args.input_dir, ".json")
    primary_path = find_file(args.input_dir, "primary")
    secondary_path = find_file(args.input_dir, "secondary")

    manifest = load_json(manifest_path) if manifest_path else None
    if manifest is None:
        warnings.append("no corpus-manifest.json found; source metadata may be incomplete")

    # Root metadata belongs to the FIRST paper only (S1). Never applied to S2.
    root_meta = {"assigned_to": "S1"}
    if isinstance(manifest, dict):
        for key in ("doi", "title", "authors"):
            if key in manifest:
                root_meta[key] = manifest[key]

    sources = []
    paragraphs = []

    def add_source(source_id, role, path):
        meta = {"source_id": source_id, "role": role}
        if path:
            meta["file"] = os.path.basename(path)
            meta["sha256"] = sha256_of(path)
        if role == "primary":
            for key in ("doi", "title", "authors"):
                if key in root_meta:
                    meta[key] = root_meta[key]
        extra = source_meta_from_manifest(manifest, role)
        for key, val in extra.items():
            if key not in meta:
                meta[key] = val
        if role == "secondary":
            root_doi = root_meta.get("doi")
            if root_doi and meta.get("doi") == root_doi:
                warnings.append(
                    "secondary source carries the ROOT DOI of paper 1; removed "
                    "(root DOI/title/authors belong to paper 1 only)")
                meta.pop("doi", None)
        sources.append(meta)

    def extract(path, source_id):
        data = load_json(path)
        found = []
        collect_paragraphs(data, found)
        for rec in found:
            if not rec["paragraph_id"]:
                warnings.append("%s: paragraph with empty id kept with generated id" % source_id)
                rec["paragraph_id"] = "%s-auto-%d" % (source_id, len(paragraphs) + 1)
            paragraphs.append({
                "source_id": source_id,
                "paragraph_id": rec["paragraph_id"],
                "text": rec["text"],
            })
        return len(found)

    if primary_path and secondary_path and primary_path != secondary_path:
        add_source("S1", "primary", primary_path)
        add_source("S2", "secondary", secondary_path)
        n1 = extract(primary_path, "S1")
        n2 = extract(secondary_path, "S2")
        if n1 == 0 or n2 == 0:
            warnings.append("primary/secondary file yielded 0 paragraphs; inspect file structure")
        if material_path and material_path not in (primary_path, secondary_path):
            idx = []
            collect_paragraphs(load_json(material_path), idx)
            if idx and abs(len(idx) - (n1 + n2)) > 2:
                warnings.append(
                    "material.json index lists %d paragraphs vs %d extracted; "
                    "primary/secondary files treated as authoritative" % (len(idx), n1 + n2))
    elif material_path:
        # Fallback: split the combined index by its own per-record source labels.
        data = load_json(material_path)
        add_source("S1", "primary", material_path)
        add_source("S2", "secondary", material_path)
        raw = []
        collect_paragraphs(data, raw)
        if not raw:
            fail("no paragraph-like records found under %s" % args.input_dir)
        # detect per-record source labels in the original structure
        labelled = []

        def walk(node):
            if isinstance(node, dict):
                id_val = next((node[k] for k in ID_KEYS if isinstance(node.get(k), str)), None)
                text_val = next((node[k] for k in TEXT_KEYS if isinstance(node.get(k), str)), None)
                if id_val is not None and text_val is not None:
                    src = next((node[k] for k in ("source_id", "source", "paper", "doc")
                                if isinstance(node.get(k), str)), None)
                    labelled.append((src, id_val.strip(), text_val))
                    return
                for val in node.values():
                    walk(val)
            elif isinstance(node, list):
                for item in node:
                    walk(item)

        walk(data)
        labels = []
        for src, _pid, _text in labelled:
            if src and src not in labels:
                labels.append(src)
        mapping = {}
        for i, lab in enumerate(labels[:2]):
            mapping[lab] = "S%d" % (i + 1)
        for src, pid, text in labelled:
            sid = mapping.get(src, "S1" if len(paragraphs) < len(labelled) // 2 else "S2")
            paragraphs.append({"source_id": sid, "paragraph_id": pid, "text": text})
        warnings.append("single combined material file; split by embedded source labels: %s"
                        % (mapping or "none found, split by order"))
    else:
        fail("no usable corpus JSON files found under %s" % args.input_dir)

    seen = set()
    for rec in paragraphs:
        key = (rec["source_id"], rec["paragraph_id"])
        if key in seen:
            warnings.append("duplicate paragraph id %s in %s" % (rec["paragraph_id"], rec["source_id"]))
        seen.add(key)

    corpus = {
        "case_id": (manifest.get("case_id") or manifest.get("case") or manifest.get("id"))
                   if isinstance(manifest, dict) else None,
        "sources": sources,
        "root_metadata": root_meta,
        "paragraphs": paragraphs,
        "stats": {
            "n_sources": len(sources),
            "n_paragraphs": len(paragraphs),
            "per_source": {s["source_id"]: sum(1 for p in paragraphs
                                               if p["source_id"] == s["source_id"])
                           for s in sources},
        },
        "warnings": warnings,
    }
    dump_json(corpus, args.out)
    print("sources=%d paragraphs=%d warnings=%d -> %s"
          % (len(sources), len(paragraphs), len(warnings), args.out))
    for w in warnings:
        print("WARNING: %s" % w)


if __name__ == "__main__":
    main()
