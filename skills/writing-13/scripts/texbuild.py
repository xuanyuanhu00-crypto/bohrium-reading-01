#!/usr/bin/env python3
"""texbuild.py -- deterministic LaTeX build driver and log analyzer.

Stdlib-only, cross-platform (Windows/Linux/macOS), Python >= 3.8.

Usage:
  python texbuild.py --project DIR [--main FILE] [--engine ENG]
                     [--report build-report.json] [--clean] [--list]

Exit codes:
  0  build succeeded, no LaTeX errors, no undefined refs/citations
  2  LaTeX errors or unresolved references remain (see report)
  1  infrastructure failure (no TeX toolchain, main file not found, ...)
  3  usage error

The JSON report contains: project, main_file, engine, engine_version,
commands (exact argv per pass), passes, bib_tool, success, errors[],
warnings[], undefined_references[], undefined_citations[],
overfull_boxes (count + worst), log_path, pdf_path.

Toolchain resolution order: the detected engine binary (pdflatex/xelatex/
lualatex) first, with latexmk preferred when present; if the engine binary
is missing but `tectonic` is on PATH, tectonic is used as a fallback engine
(single invocation, internal multi-pass + bibtex). The report records
engine_fallback so the reviewer can see which path produced the PDF.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys

AUX_EXT = (".aux", ".bbl", ".bcf", ".blg", ".fdb_latexmk", ".fls", ".idx",
           ".ilg", ".ind", ".lof", ".log", ".lot", ".out", ".run.xml",
           ".synctex.gz", ".toc", ".nav", ".snm", ".vrb", ".xdv")

MAIN_NAMES = ("main.tex", "paper.tex", "manuscript.tex", "thesis.tex",
              "article.tex", "report.tex", "index.tex")


def find_main(project):
    """Return path of the main .tex file (contains \\documentclass)."""
    candidates = []
    for root, dirs, files in os.walk(project):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for f in files:
            if not f.endswith(".tex"):
                continue
            p = os.path.join(root, f)
            try:
                with open(p, "r", encoding="utf-8", errors="replace") as fh:
                    head = fh.read(65536)
            except OSError:
                continue
            if re.search(r"\\documentclass\b", head):
                depth = os.path.relpath(p, project).count(os.sep)
                candidates.append((depth, p))
    if not candidates:
        return None
    candidates.sort(key=lambda t: (t[0], t[1]))
    for depth, p in candidates:
        if os.path.basename(p).lower() in MAIN_NAMES:
            return p
    return candidates[0][1]


def detect_engine(main_path):
    """Choose xelatex/lualatex/pdflatex from the preamble."""
    try:
        with open(main_path, "r", encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except OSError:
        return "pdflatex"
    directive = re.search(r"^\s*%\s*!\s*TeX\s+(?:TS-)?program\s*=\s*(pdflatex|xelatex|lualatex)\b",
                          text[:4096], re.I | re.M)
    if directive:
        return directive[1].lower()
    preamble = text.split("\\begin{document}", 1)[0]
    if re.search(r"\\usepackage(\[[^\]]*\])?\{(fontspec|xeCJK|unicode-math|ctex|ctexart|ctexrep|ctexbook)\}", preamble) \
            or re.search(r"\\documentclass(\[[^\]]*\])?\{(ctexart|ctexrep|ctexbook|ctexbeamer)\}", preamble):
        return "xelatex"
    if re.search(r"\\usepackage(\[[^\]]*\])?\{(luacode|luatextra|luaotfload)\}", preamble):
        return "lualatex"
    if re.search(r"\\directlua|\\luaexec", text):
        return "lualatex"
    return "pdflatex"


def detect_bib_tool(main_path, project):
    """Return 'biber', 'bibtex', or None."""
    try:
        with open(main_path, "r", encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except OSError:
        return None
    biblatex = re.search(r"\\usepackage\s*(?:\[([^\]]*)\])?\s*\{biblatex\}", text)
    if biblatex:
        backend = re.search(r"\bbackend\s*=\s*(bibtex|biber)\b", biblatex[1] or "", re.I)
        return backend[1].lower() if backend else "biber"
    if "\\addbibresource" in text:
        return "biber"
    if re.search(r"\\bibliography\{", text) or re.search(r"\\bibliographystyle\{", text):
        return "bibtex"
    # subfiles may carry the bibliography; scan quickly
    for root, dirs, files in os.walk(project):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for f in files:
            if f.endswith(".tex"):
                p = os.path.join(root, f)
                try:
                    with open(p, "r", encoding="utf-8", errors="replace") as fh:
                        t = fh.read()
                except OSError:
                    continue
                if re.search(r"\\bibliography\{|\\addbibresource", t):
                    return "biber" if "\\addbibresource" in t else "bibtex"
    return None


def which(cmd):
    return shutil.which(cmd)


def run(cmd, cwd, timeout=300):
    """Run a command, return (returncode, combined_output). Never raises."""
    try:
        proc = subprocess.run(
            cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=timeout, env=dict(os.environ, max_print_line="10000"))
        out = proc.stdout.decode("utf-8", errors="replace") if proc.stdout else ""
        return proc.returncode, out
    except FileNotFoundError:
        return 127, "command not found: %s" % cmd[0]
    except subprocess.TimeoutExpired:
        return 124, "timeout after %ds: %s" % (timeout, " ".join(cmd))
    except OSError as exc:
        return 126, "OS error: %s" % exc


def tool_version(tool):
    rc, out = run([tool, "--version"], cwd=os.getcwd(), timeout=30)
    if rc in (0, 1) and out:
        return out.splitlines()[0].strip()
    return "unavailable"


# ----------------------------- log parsing ---------------------------------

FILELINE_RE = re.compile(r"^(?P<file>[.\w\\/\-:() ]+\.(?:tex|sty|cls|bib|bst|def|clo))"
                         r":(?P<line>\d+):\s*(?P<msg>.*)$")
ERR_RE = re.compile(r"^!\s*(?P<msg>.*)$")
LINENO_RE = re.compile(r"^l\.(?P<line>\d+)\s*(?P<ctx>.*)$")
REF_UNDEF_RE = re.compile(r"LaTeX Warning: Reference `(?P<key>[^']+)' on page "
                          r"(?P<page>\S+) undefined")
CITE_UNDEF_RE = re.compile(r"(?:LaTeX|Package biblatex) Warning: "
                           r"[Cc]itation [`'](?P<key>[^']+)'.*undefined")
OVERFULL_RE = re.compile(r"Overfull \\hbox \((?P<pt>[\d.]+)pt too wide\)")
MULTIPLY_RE = re.compile(r"multiply[ -]defined|already defined")
RERUN_RE = re.compile(r"Rerun to get|Label\(s\) may have changed|"
                      r"There were undefined references|"
                      r"Please \(re\)run (Biber|biber|BibTeX|bibtex)")

ERROR_CLASSES = [
    ("missing-package",     r"File `(?P<x>[^']+\.(?:sty|cls|def))' not found",
     "Required package/class file missing. Install it or remove the dependency; check the template ships its own .sty/.cls."),
    ("file-not-found",      r"(?:File|I can't find file) [`']?(?P<x>[^'\s]+)'? not found",
     "Input/include/graphics file not found. Check path, extension, and case sensitivity."),
    ("undefined-control-sequence", r"Undefined control sequence",
     "Typo in command name, missing \\usepackage providing it, or a class that forbids it. The last line of the context shows the exact command."),
    ("missing-dollar",      r"Missing \$ inserted|Display math should end with \$\$",
     "Math content used in text mode (or vice versa). Wrap in $...$ / \\[...\\]; check for stray _ or ^ in text."),
    ("unbalanced-braces",   r"Too many \}'s|Missing \} inserted|Missing \{ inserted|Runaway argument|Extra \}, or forgotten",
     "Brace mismatch. The l.<n> line points at the symptom; the cause is usually the nearest preceding { without }."),
    ("environment-mismatch", r"\\begin\{(?P<x>[^}]*)\}.*ended by \\end\{(?P<y>[^}]*)\}|Missing \\endgroup|Extra \\end",
     "\\begin/\\end mismatch or missing \\end{...}. Check environment nesting from the reported line upward."),
    ("missing-enddoc",      r"\\begin\{document\} ended by|Missing \\end\{document\}|Emergency stop",
     "Document ended unexpectedly: missing \\end{document}, unclosed environment, or an earlier fatal error."),
    ("option-clash",        r"Option clash for package (?P<x>\w+)",
     "Package loaded twice with different options (often class + preamble). Load it once, pass options via \\PassOptionsToPackage or the class options."),
    ("duplicate-definition", r"already defined|multiply[ -]defined",
     "Command/label defined twice. Remove the duplicate or rename; duplicate \\label breaks \\ref."),
    ("bib-error",           r"(?:bibtex|biber).*(?:error|failed)|I found no \\citation|I found no \\bibdata|Empty bibliography",
     "Bibliography step failed: missing .bib, wrong bibtex/biber choice, or \\cite keys absent from the .bib. Check the .blg/.bcf."),
    ("font-error",          r"font.*not found|Font .* at .* not loaded|Missing character|package (?:fontspec|xeCJK) error",
     "Font unavailable in this distribution. Use a font the template ships, or a widely available fallback; do not fake glyphs."),
    ("graphics-error",      r"Unknown graphics extension|Cannot determine size of graphic|Package pdftex Error",
     "Wrong graphics format for the engine (e.g. .eps with pdflatex) or corrupt file. Convert the figure or add the right driver."),
    ("table-error",         r"Extra alignment tab|Misplaced \\cr|Misplaced \\noalign|Missing # inserted",
     "Table column count mismatch or misplaced \\\\. Check & count per row against the column spec and \\hline/booktabs placement."),
    ("capacity",            r"TeX capacity exceeded|main memory size",
     "Capacity overflow, usually a runaway macro or infinite loop from an earlier error. Fix the first real error."),
    ("generic",             r".*",
     "See message and l.<n> context."),
]


def classify(msg, ctx):
    for name, pat, hint in ERROR_CLASSES:
        m = re.search(pat, msg + "\n" + ctx, re.IGNORECASE)
        if m:
            extra = m.groupdict().get("x") or ""
            return name, hint, extra
    return "generic", "See message and l.<n> context.", ""


def parse_log(log_text):
    """Parse a TeX log into structured errors and warnings."""
    errors, warnings, undefined_refs, undefined_cites = [], [], [], []
    overfull = []
    lines = log_text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        m = ERR_RE.match(line)
        if m:
            msg = m.group("msg").strip()
            ctx_lines, lineno, fname = [], None, None
            j = i + 1
            while j < len(lines) and j < i + 25:
                lm = LINENO_RE.match(lines[j])
                if lm:
                    lineno = int(lm.group("line"))
                    ctx_lines.append(lm.group("ctx"))
                    j += 1
                    # file-line-error style: ./file.tex:12: msg already in msg
                    break
                if ERR_RE.match(lines[j]) or FILELINE_RE.match(lines[j]):
                    break
                ctx_lines.append(lines[j])
                j += 1
            flm = FILELINE_RE.match(line)
            if flm:
                fname, lineno = flm.group("file"), int(flm.group("line"))
            cat, hint, extra = classify(msg, "\n".join(ctx_lines[:6]))
            errors.append({"category": cat, "message": msg[:400],
                           "file": fname, "line": lineno, "hint": hint,
                           "affects": extra,
                           "context": "\n".join(ctx_lines[:6])[:400]})
            i = max(j, i + 1)
            continue
        flm = FILELINE_RE.match(line)
        if flm:
            fmsg = flm.group("msg")
            if fmsg.startswith("!"):
                fmsg = fmsg[1:].strip()
            if "warning" not in fmsg.lower():
                # -file-line-error style: file.tex:NN: <error message>
                ctx_lines, lineno2 = [], None
                j = i + 1
                while j < len(lines) and j < i + 15:
                    lm = LINENO_RE.match(lines[j])
                    if lm:
                        lineno2 = int(lm.group("line"))
                        ctx_lines.append(lm.group("ctx"))
                        break
                    if ERR_RE.match(lines[j]) or FILELINE_RE.match(lines[j]):
                        break
                    ctx_lines.append(lines[j])
                    j += 1
                cat, hint, extra = classify(fmsg, "\n".join(ctx_lines[:6]))
                errors.append({"category": cat, "message": fmsg[:400],
                               "file": flm.group("file"),
                               "line": lineno2 or int(flm.group("line")),
                               "hint": hint, "affects": extra,
                               "context": "\n".join(ctx_lines[:6])[:400]})
            else:
                warnings.append(line.strip()[:300])
            i += 1
            continue
        rm = REF_UNDEF_RE.search(line)
        if rm:
            undefined_refs.append(rm.group("key"))
        cm = CITE_UNDEF_RE.search(line)
        if cm:
            undefined_cites.append(cm.group("key"))
        om = OVERFULL_RE.search(line)
        if om:
            overfull.append(float(om.group("pt")))
        if "LaTeX Warning:" in line:
            warnings.append(line.strip()[:300])
        i += 1
    # dedupe: -file-line-error and '!' styles can both record one error
    seen, uniq = set(), []
    for e in errors:
        key = (e["file"], e["line"], e["message"][:60])
        if key not in seen:
            seen.add(key)
            uniq.append(e)
    return {
        "errors": uniq,
        "warnings": warnings[:100],
        "undefined_references": sorted(set(undefined_refs)),
        "undefined_citations": sorted(set(undefined_cites)),
        "overfull_count": len(overfull),
        "overfull_worst_pt": max(overfull) if overfull else 0.0,
    }


# ----------------------------- build driver --------------------------------

def aux_files(project):
    for root, dirs, files in os.walk(project):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for f in files:
            if f.lower().endswith(AUX_EXT):
                yield os.path.join(root, f)


def clean_aux(project):
    removed = 0
    for p in list(aux_files(project)):
        try:
            os.remove(p)
            removed += 1
        except OSError:
            pass
    return removed


def read_log(project, main_path):
    base = os.path.splitext(os.path.basename(main_path))[0]
    log_path = os.path.join(project, base + ".log")
    try:
        with open(log_path, "r", encoding="utf-8", errors="replace") as fh:
            return log_path, fh.read()
    except OSError:
        return log_path, ""


def file_stamp(path):
    try:
        info = os.stat(path)
        return info.st_size, info.st_mtime_ns
    except OSError:
        return None


def build_with_tectonic(build_dir, main_path, commands):
    """Fallback build via tectonic (XeTeX-based, self-contained).

    One invocation performs all passes, including bibtex, and writes
    <base>.log / <base>.aux next to the main file so the standard
    log-parsing and freshness checks apply unchanged.
    """
    cmd = ["tectonic", "--keep-logs", "--keep-intermediates", "--print",
           "--color", "never", os.path.basename(main_path)]
    rc, out = run(cmd, cwd=build_dir, timeout=900)
    commands.append(cmd)
    return 1, rc, out


def build_with_latexmk(project, main_path, engine, commands):
    flags = {"pdflatex": "-pdf", "xelatex": "-xelatex", "lualatex": "-lualatex"}[engine]
    cmd = ["latexmk", flags, "-g", "-interaction=nonstopmode", "-halt-on-error", "-file-line-error",
           "-synctex=0", os.path.basename(main_path)]
    rc, out = run(cmd, cwd=project, timeout=600)
    commands.append(cmd)
    return rc, out


def build_manually(project, main_path, engine, bib_tool, commands):
    base = os.path.splitext(os.path.basename(main_path))[0]
    eng = [engine, "-interaction=nonstopmode", "-halt-on-error", "-file-line-error",
           "-synctex=0", os.path.basename(main_path)]
    passes = 0
    last_out = ""
    for attempt in range(4):
        rc, out = run(eng, cwd=project, timeout=600)
        commands.append(list(eng))
        passes += 1
        last_out = out
        log_path, log_text = read_log(project, main_path)
        parsed = parse_log(log_text)
        if rc != 0 or parsed["errors"]:
            return passes, rc or 1, last_out
        need_bib = (bib_tool and attempt == 0 and
                    (parsed["undefined_citations"] or
                     re.search(r"No file %s\.bbl" % re.escape(base), log_text)))
        need_rerun = bool(RERUN_RE.search(log_text)) or \
            bool(parsed["undefined_references"])
        if need_bib:
            tool = bib_tool if which(bib_tool) else (
                "biber" if bib_tool == "biber" else "bibtex")
            brc, bout = run([tool, base], cwd=project, timeout=300)
            commands.append([tool, base])
            if brc != 0:
                last_out += "\n[%s rc=%d]\n%s" % (tool, brc, bout[-2000:])
                return passes, brc, last_out
            continue
        if not need_rerun:
            break
    return passes, rc, last_out


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", default=".", help="project root directory")
    ap.add_argument("--main", default=None, help="main .tex file (else auto-detect)")
    ap.add_argument("--engine", default=None,
                    choices=["pdflatex", "xelatex", "lualatex"])
    ap.add_argument("--report", default=None, help="write JSON report here")
    ap.add_argument("--clean", action="store_true",
                    help="delete aux files, then build from scratch (verification mode)")
    ap.add_argument("--list", action="store_true",
                    help="list project inventory and exit")
    args = ap.parse_args()

    project = os.path.abspath(args.project)
    if not os.path.isdir(project):
        print("project directory not found: %s" % project, file=sys.stderr)
        return 3

    if args.list:
        inventory = {}
        for root, dirs, files in os.walk(project):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for f in files:
                ext = os.path.splitext(f)[1].lower() or "(none)"
                inventory.setdefault(ext, []).append(
                    os.path.relpath(os.path.join(root, f), project))
        print(json.dumps({k: sorted(v) for k, v in sorted(inventory.items())},
                         indent=2, ensure_ascii=False))
        return 0

    main_path = args.main
    if main_path:
        main_path = main_path if os.path.isabs(main_path) else \
            os.path.join(project, main_path)
        if not os.path.isfile(main_path):
            print("main file not found: %s" % main_path, file=sys.stderr)
            return 1
    else:
        main_path = find_main(project)
        if not main_path:
            print("no main .tex (with \\documentclass) found under %s" % project,
                  file=sys.stderr)
            return 1

    main_path = os.path.realpath(main_path)
    project = os.path.realpath(project)
    if os.path.commonpath([project, main_path]) != project:
        ap.error("the main source must be inside --project")
    engine = args.engine or detect_engine(main_path)
    build_dir = os.path.dirname(main_path)
    bib_tool = detect_bib_tool(main_path, build_dir)

    if args.clean:
        clean_aux(project)

    engine_path = which(engine)
    tectonic_path = None if engine_path else which("tectonic")
    if not engine_path and not tectonic_path:
        print("TeX engine not found on PATH: %s" % engine, file=sys.stderr)
        print("install a TeX distribution (TeX Live / MiKTeX / tectonic) "
              "or fix PATH.", file=sys.stderr)
        return 1

    report = {
        "project": project,
        "main_file": os.path.relpath(main_path, project),
        "build_directory": os.path.relpath(build_dir, project),
        "engine": engine,
        "engine_version": tool_version(engine) if engine_path
                          else tool_version("tectonic"),
        "engine_fallback": None if engine_path else "tectonic",
        "bib_tool": bib_tool,
        "clean_build": bool(args.clean),
        "commands": [],
        "passes": 0,
    }
    if tectonic_path and bib_tool == "biber":
        report.setdefault("notes", []).append(
            "tectonic fallback runs bibtex only; biblatex/biber projects "
            "need a full TeX distribution for the bibliography step")

    base = os.path.splitext(main_path)[0]
    pdf_path = base + ".pdf"
    log_path = base + ".log"
    previous_pdf, previous_log = file_stamp(pdf_path), file_stamp(log_path)
    if tectonic_path and not engine_path:
        passes, rc, build_out = build_with_tectonic(build_dir, main_path,
                                                    report["commands"])
        report["passes"] = passes
    elif which("latexmk") and not args.engine:
        rc, out = build_with_latexmk(build_dir, main_path, engine,
                                     report["commands"])
        report["passes"] = len(report["commands"])
        build_out = out
    else:
        passes, rc, build_out = build_manually(build_dir, main_path, engine,
                                           bib_tool, report["commands"])
        report["passes"] = passes

    log_path, log_text = read_log(build_dir, main_path)
    log_fresh = bool(log_text and file_stamp(log_path) != previous_log)
    pdf_fresh = file_stamp(pdf_path) is not None and file_stamp(pdf_path) != previous_pdf
    pdf_signature = False
    if pdf_fresh:
        with open(pdf_path, "rb") as stream:
            pdf_signature = stream.read(5) == b"%PDF-"
    parsed = parse_log(log_text if log_fresh else build_out)
    report.update(parsed)
    report["log_path"] = log_path
    report["pdf_path"] = pdf_path if pdf_signature else None
    report["compiler_exit_code"] = rc
    report["fresh_log"] = log_fresh
    if rc or not log_fresh:
        report["compiler_output_tail"] = build_out[-4000:]

    ok = (rc == 0 and log_fresh and not parsed["errors"] and not parsed["undefined_references"]
          and not parsed["undefined_citations"] and report["pdf_path"])
    report["success"] = bool(ok)

    if args.report:
        os.makedirs(os.path.dirname(os.path.abspath(args.report)), exist_ok=True)
        with open(args.report, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2, ensure_ascii=False)

    # concise console summary for the calling agent
    print("main: %s | engine: %s%s | passes: %d | bib: %s"
          % (report["main_file"], engine,
             " (via tectonic fallback)" if report.get("engine_fallback") else "",
             report["passes"], bib_tool))
    if parsed["errors"]:
        print("ERRORS (%d):" % len(parsed["errors"]))
        for n, e in enumerate(parsed["errors"][:15], 1):
            loc = "%s:%s" % (e["file"] or "?", e["line"] or "?")
            print("  [%d] %s %s -- %s" % (n, loc, e["category"], e["message"][:120]))
            print("      hint: %s" % e["hint"][:160])
    if parsed["undefined_references"]:
        print("undefined refs (%d): %s" % (len(parsed["undefined_references"]),
              ", ".join(parsed["undefined_references"][:10])))
    if parsed["undefined_citations"]:
        print("undefined citations (%d): %s" % (len(parsed["undefined_citations"]),
              ", ".join(parsed["undefined_citations"][:10])))
    if parsed["overfull_count"]:
        print("overfull hboxes: %d (worst %.1fpt)"
              % (parsed["overfull_count"], parsed["overfull_worst_pt"]))
    print("RESULT: %s" % ("OK" if ok else "NEEDS FIXES"))
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())
