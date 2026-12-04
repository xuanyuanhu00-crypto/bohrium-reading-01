"""Shared helpers for the literature-knowledge-graph skill. Stdlib only."""
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
import unicodedata

ENTITY_TYPES = [
    "Researcher", "Material", "Method", "Task", "Metric",
    "Conclusion", "Sample", "Dataset", "Condition", "Value",
]

# Types that may be merged ACROSS papers when normalized names/aliases match
# and shared attributes do not conflict. Method denotes the reusable concept,
# not a paper-specific implementation or model instance.
# Material remains excluded: identical labels may denote different formulations
# or physical instances and therefore require explicit adjudication.
CROSS_SOURCE_MERGEABLE = {"Researcher", "Task", "Metric", "Method"}
# Types never auto-merged across papers: same term does not imply same object.
CROSS_SOURCE_NEVER_MERGE = {"Conclusion", "Sample", "Dataset", "Condition", "Value"}

# Controlled relation vocabulary: type -> (subject_types, object_types) guidance.
RELATION_TYPES = {
    "uses": "A uses B (e.g., Method uses Material/Method; Task uses Dataset)",
    "applies_to": "Method/Model applies_to Task/Material system",
    "evaluates_on": "Method evaluates_on Dataset/Task/Benchmark",
    "measures": "Metric measures Method/Task performance",
    "reports_value": "Conclusion/Value reports_value Metric, numeric result in attributes",
    "outperforms": "Method outperforms Method, conditions required",
    "compares_with": "A compares_with B, comparison stated in text",
    "supports": "Conclusion/evidence supports Conclusion",
    "contradicts": "Conclusion contradicts Conclusion (generates conflict entry)",
    "extends": "Method extends Method (builds on prior work)",
}

_GREEK = {
    "α": "alpha", "β": "beta", "γ": "gamma", "δ": "delta", "ε": "epsilon",
    "θ": "theta", "λ": "lambda", "μ": "mu", "π": "pi", "σ": "sigma",
    "φ": "phi", "ω": "omega", "ν": "nu", "ρ": "rho", "τ": "tau",
}


def normalize_name(name):
    """Deterministic name normalization for alignment.

    NFKC folds subscript/superscript unicode digits (e.g. ZnI₂ -> ZnI2),
    then case-folding, greek-letter spelling, dash/space unification and
    punctuation stripping. Naive singular 's' removal at the end.
    """
    if name is None:
        return ""
    s = unicodedata.normalize("NFKC", str(name))
    for g, latin in _GREEK.items():
        s = s.replace(g, latin)
    s = s.lower()
    s = re.sub(r"[\u2010-\u2015]", "-", s)      # unicode dashes -> '-'
    s = re.sub(r"[-_\s]+", " ", s)              # unify separators
    s = "".join(char for char in s if char.isalnum() or char in " .+/")
    s = s.strip()
    s = re.sub(r"\s+", " ", s)
    if len(s) > 3 and s.endswith("s") and not s.endswith("ss"):
        s = s[:-1]
    return s


def load_json(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def file_digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def dump_json(obj, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def load_jsonl(path):
    """Load JSONL; skips blank lines. Returns (records, errors)."""
    records, errors = [], []
    try:
        with open(path, "r", encoding="utf-8") as fh:
            for lineno, line in enumerate(fh, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError as exc:
                    errors.append("line %d: %s" % (lineno, exc))
    except FileNotFoundError:
        errors.append("file not found: %s" % path)
    return records, errors


def evidence_ok(ev):
    """Minimal structural check for one evidence object."""
    return (
        isinstance(ev, dict)
        and isinstance(ev.get("source_id"), str) and ev["source_id"]
        and isinstance(ev.get("paragraph_id"), str) and ev["paragraph_id"]
        and isinstance(ev.get("quote"), str) and ev["quote"].strip()
    )


def fail(msg):
    print("ERROR: %s" % msg, file=sys.stderr)
    sys.exit(2)
