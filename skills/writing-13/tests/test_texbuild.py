"""Real-engine regression tests for scripts/texbuild.py.

These tests run an actual TeX build (tectonic fallback path) and verify:
  * a normal build converges (figure/table/equation cross-refs + bibtex);
  * a broken source with a stale PDF in the directory is NOT reported as
    a successful build and the stale PDF is not reported as deliverable;
  * a nested entry point is built from its own directory;
  * a missing toolchain is reported as an infrastructure blocker (exit 1).

Run:  python -m pytest tests/ -v
Requires tectonic (or a real pdflatex/xelatex) on PATH; build tests are
skipped when no engine is available.
"""
import json
import os
import shutil
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
TEXBUILD = os.path.abspath(os.path.join(HERE, "..", "scripts", "texbuild.py"))
sys.path.insert(0, HERE)

from w13_fixture import build_fixture  # noqa: E402

HAS_ENGINE = bool(shutil.which("tectonic") or shutil.which("pdflatex")
                  or shutil.which("xelatex"))
needs_engine = pytest.mark.skipif(not HAS_ENGINE,
                                  reason="no TeX engine on PATH")


def run_texbuild(project, *extra, env=None):
    report = os.path.join(str(project), "build-report.json")
    cmd = [sys.executable, TEXBUILD, "--project", str(project),
           "--report", report] + list(extra)
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env)
    data = None
    if os.path.isfile(report):
        with open(report, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    return proc, data


@needs_engine
def test_normal_build_converges(tmp_path):
    build_fixture(tmp_path)
    proc, rep = run_texbuild(tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert rep["success"] is True
    assert rep["errors"] == []
    assert rep["undefined_references"] == []
    assert rep["undefined_citations"] == []
    assert rep["fresh_log"] is True
    assert rep["pdf_path"] and os.path.isfile(rep["pdf_path"])
    assert rep["passes"] >= 1


@needs_engine
def test_broken_source_with_stale_pdf_is_not_success(tmp_path):
    # First produce a good build so a stale PDF and stale aux remain.
    build_fixture(tmp_path)
    proc, rep = run_texbuild(tmp_path)
    assert proc.returncode == 0
    stale_pdf = rep["pdf_path"]
    assert os.path.isfile(stale_pdf)

    # Corrupt the source; the stale PDF stays in the directory.
    build_fixture(tmp_path, broken=True)
    proc2, rep2 = run_texbuild(tmp_path)
    assert proc2.returncode == 2, proc2.stdout
    assert rep2["success"] is False
    assert rep2["errors"], "broken source must surface parsed errors"
    # The stale PDF must NOT be reported as this build's product.
    assert rep2["pdf_path"] is None


@needs_engine
def test_nested_entry_point_builds_in_its_directory(tmp_path):
    build_fixture(tmp_path, layout="nested")
    proc, rep = run_texbuild(tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert rep["success"] is True
    assert rep["build_directory"] == "src"
    assert os.path.normpath(os.path.join("src", "main.pdf")) in \
        os.path.normpath(rep["pdf_path"])


@needs_engine
def test_chinese_ctexart_build_converges(tmp_path):
    """中文（ctexart）项目从干净目录构建成功：中文正文、交叉引用与
    引用收敛，报告 success 且 fresh_log。"""
    build_fixture(tmp_path, layout="zh")
    proc, rep = run_texbuild(tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert rep["success"] is True
    assert rep["errors"] == []
    assert rep["undefined_references"] == []
    assert rep["fresh_log"] is True
    assert rep["pdf_path"] and os.path.isfile(rep["pdf_path"])
    # 中文项目必须真实走支持 CJK 的引擎（xelatex/tectonic），不得靠
    # pdflatex 静默丢字后报成功。
    assert rep["engine"] in ("xelatex", "tectonic"), rep["engine"]


@needs_engine
def test_clean_rebuild_from_scratch(tmp_path):
    build_fixture(tmp_path)
    proc, rep = run_texbuild(tmp_path)
    assert proc.returncode == 0
    proc2, rep2 = run_texbuild(tmp_path, "--clean")
    assert proc2.returncode == 0, proc2.stdout
    assert rep2["success"] is True
    assert rep2["clean_build"] is True


def test_stale_pdf_and_stale_log_not_misjudged(tmp_path, monkeypatch):
    """Engine dies at startup (rc!=0, writes no log); directory still holds
    a good log and PDF from a previous build. The old scored version did not
    check the compiler exit code or artifact freshness and reported this as
    a successful build; the candidate must not.
    """
    (tmp_path / "main.tex").write_text(
        "\\documentclass{article}\n\\begin{document}\nx\n\\end{document}\n",
        encoding="utf-8")
    (tmp_path / "main.log").write_text(
        "This is pdfTeX, Version 3.14159265\nTranscript written on main.log.\n",
        encoding="utf-8")
    (tmp_path / "main.pdf").write_bytes(b"%PDF-stale-from-previous-build")

    import importlib.util
    spec = importlib.util.spec_from_file_location("texbuild", TEXBUILD)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    monkeypatch.setattr(mod, "which",
                        lambda c: "C:/fake/pdflatex.exe" if c == "pdflatex" else None)
    monkeypatch.setattr(mod, "run",
                        lambda *a, **k: (1, "simulated startup failure: "
                                            "format file missing, no log written"))
    report = tmp_path / "build-report.json"
    monkeypatch.setattr(sys, "argv",
                        ["texbuild.py", "--project", str(tmp_path),
                         "--report", str(report)])
    rc = mod.main()
    assert rc == 2, "stale artifacts must not yield a passing build"
    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["success"] is False
    assert data["fresh_log"] is False
    assert data["pdf_path"] is None


def test_missing_toolchain_is_infrastructure_blocker(tmp_path):
    """With no engine on PATH texbuild must exit 1, not fake a build."""
    build_fixture(tmp_path)
    empty_bin = tmp_path / "empty-bin"
    empty_bin.mkdir()
    env = {"PATH": str(empty_bin),
           "SYSTEMROOT": os.environ.get("SYSTEMROOT", "")}
    proc, rep = run_texbuild(tmp_path, env=env)
    assert proc.returncode == 1
    assert "not found" in proc.stderr
    assert rep is None, "no report may be written when the toolchain is missing"
