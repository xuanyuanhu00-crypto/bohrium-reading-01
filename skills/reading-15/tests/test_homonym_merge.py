# -*- coding: utf-8 -*-
"""reading-15 同名异义（homonym）合并回归。

验收点：同名不同对象（如 SEM = 扫描电镜 vs 结构方程模型）即使类型相同、
属性为空，也不应被自动合并；智能体 `keep_separate` 裁决必须真正生效——
merge_log 记录 kept_separate，图中保留两个节点，且同一对实体不得同时
出现 merged 与 kept_separate 的矛盾记录（verify_graph E5 拒绝）。

运行：python -m pytest tests/test_homonym_merge.py -v
"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

SCRIPT_DIR = Path(__file__).resolve().parents[1] / "scripts"


def ev(source, paragraph, quote):
    return {"source_id": source, "paragraph_id": paragraph, "quote": quote}


def homonym_inputs(root):
    """两个同名 SEM 实体：S1 指扫描电镜，S2 指结构方程模型。"""
    corpus = {
        "case_id": "homonym-test",
        "sources": [{"source_id": "S1", "role": "primary"},
                    {"source_id": "S2", "role": "secondary"}],
        "paragraphs": [
            {"source_id": "S1", "paragraph_id": "p1",
             "text": "SEM revealed the fracture surface morphology."},
            {"source_id": "S2", "paragraph_id": "p2",
             "text": "SEM estimated the latent variable loadings."},
        ],
    }
    entities = [
        {"name": "SEM", "type": "Method", "aliases": [], "attributes": {},
         "evidence": [ev("S1", "p1", "SEM revealed the fracture surface morphology.")]},
        {"name": "SEM", "type": "Method", "aliases": [], "attributes": {},
         "evidence": [ev("S2", "p2", "SEM estimated the latent variable loadings.")]},
    ]
    relations = []
    alignment = {
        "merge_groups": [{"members": ["SEM", "SEM#2"],
                          "member_uids": ["SEM", "SEM#2"],
                          "survivor_uid": "SEM"}],
        "candidate_pairs": [{"a": "SEM", "b": "SEM#2", "a_uid": "SEM",
                             "b_uid": "SEM#2", "reason": "same normalized name"}],
    }
    (root / "corpus.json").write_text(json.dumps(corpus), encoding="utf-8")
    (root / "entities.jsonl").write_text(
        "\n".join(json.dumps(e, ensure_ascii=False) for e in entities), encoding="utf-8")
    (root / "relations.jsonl").write_text("", encoding="utf-8")
    (root / "alignment.json").write_text(json.dumps(alignment), encoding="utf-8")


def run_build(root, decisions=None):
    cmd = [sys.executable, str(SCRIPT_DIR / "build_graph.py"),
           "--corpus", str(root / "corpus.json"),
           "--entities", str(root / "entities.jsonl"),
           "--relations", str(root / "relations.jsonl"),
           "--alignment", str(root / "alignment.json"),
           "--out", str(root / "graph.json")]
    if decisions is not None:
        (root / "decisions.jsonl").write_text(
            "\n".join(json.dumps(d, ensure_ascii=False) for d in decisions),
            encoding="utf-8")
        cmd += ["--decisions", str(root / "decisions.jsonl")]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    assert proc.returncode in (0, 1), proc.stderr
    return proc.returncode, json.loads((root / "graph.json").read_text(encoding="utf-8"))


def run_verify(root):
    proc = subprocess.run(
        [sys.executable, str(SCRIPT_DIR / "verify_graph.py"),
         "--graph", str(root / "graph.json"),
         "--corpus", str(root / "corpus.json"),
         "--alignment", str(root / "alignment.json"),
         "--out", str(root / "verification.json")],
        capture_output=True, text=True)
    assert proc.returncode in (0, 1), proc.stderr
    return proc.returncode, json.loads((root / "verification.json").read_text(encoding="utf-8"))


def test_keep_separate_decision_overrides_auto_merge(tmp_path):
    """keep_separate 裁决：图保留两个 SEM 节点，日志无矛盾记录，核验通过。"""
    root = tmp_path
    homonym_inputs(root)
    decisions = [{"a": "SEM", "b": "SEM#2", "decision": "keep_separate",
                  "rationale": "SEM 在 S1 为扫描电镜，在 S2 为结构方程模型，同名不同对象。"}]
    code, graph = run_build(root, decisions)
    assert code == 0
    sem_nodes = [n for n in graph["nodes"]
                 if n["name"] == "SEM" or "SEM" in n.get("aliases", [])]
    assert len(sem_nodes) == 2, \
        f"同名异义不得合并为一节点: {[n['name'] for n in graph['nodes']]}"
    logged = [(frozenset(m.get("pair_uids") or m.get("pair", [])), m["decision"])
              for m in graph["merge_log"]]
    pair = frozenset(["SEM", "SEM#2"])
    pair_decisions = [d for k, d in logged if k == pair]
    assert "merged" not in pair_decisions, f"矛盾记录: {pair_decisions}"
    assert "kept_separate" in pair_decisions
    vcode, report = run_verify(root)
    assert vcode == 0, report["errors"]


def test_auto_merge_without_decision_still_merges(tmp_path):
    """无裁决时自动合并行为不变（同类型 Method 概念节点）。"""
    root = tmp_path
    homonym_inputs(root)
    code, graph = run_build(root)
    assert code == 0
    sem_nodes = [n for n in graph["nodes"]
                 if n["name"] == "SEM" or "SEM" in n.get("aliases", [])]
    assert len(sem_nodes) == 1, "无裁决时同名同类型仍自动合并"


def test_contradictory_merge_log_rejected(tmp_path):
    """同一对实体同时记录 merged 与 kept_separate -> verify_graph E5 拒绝。"""
    root = tmp_path
    homonym_inputs(root)
    code, graph = run_build(root)
    assert code == 0
    graph["merge_log"].append({
        "pair": ["SEM", "SEM#2"], "pair_uids": ["SEM", "SEM#2"],
        "decision": "kept_separate", "rationale": "manual review", "auto": False})
    (root / "graph.json").write_text(json.dumps(graph, ensure_ascii=False),
                                     encoding="utf-8")
    vcode, report = run_verify(root)
    assert vcode == 1
    assert any("contradictory" in e for e in report["errors"]), report["errors"]
