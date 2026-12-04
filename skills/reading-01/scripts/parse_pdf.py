"""Create an evidence-linked JSON and Markdown bundle from a local PDF."""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

from pdf_extract import extract_pdf
from validate_paper import validate_bundle


SKILL_VERSION = "0.2.0"
SCHEMA_VERSION = "0.1.0"
PROJECT_ROOT = Path(__file__).resolve().parents[4]


def new_bundle(source):
    bundle = {
        "schema_version": SCHEMA_VERSION,
        "bundle_id": f"bundle-{uuid4().hex}",
        "run": {
            "run_id": f"run-{uuid4().hex}",
            "skill": "literature-parsing",
            "skill_version": SKILL_VERSION,
            "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "scope": "解析单篇本地 PDF 的元数据和原生文本，保留结构与页级证据",
            "status": "failed",
            "parent_bundle_ids": [],
            "tools": [
                {"name": name, "version": version(name)}
                for name in ("pdfplumber", "pdfminer.six", "jsonschema")
            ],
        },
        "documents": [],
        "evidence": [],
        "claims": [],
        "artifacts": [],
        "issues": [],
    }

    if source.suffix.lower() != ".pdf":
        bundle["issues"].append({
            "code": "UNSUPPORTED_INPUT", "severity": "error", "message": "输入须为本地 PDF 文件。"
        })
        return bundle

    try:
        source_bytes = source.read_bytes()
    except OSError:
        bundle["issues"].append({
            "code": "PDF_READ_FAILED", "severity": "error", "message": "无法读取输入 PDF。请检查文件和访问权限。"
        })
        return bundle

    digest = sha256(source_bytes).hexdigest()
    document_id = f"doc-{digest}"
    result = extract_pdf(source_bytes, document_id, bundle["run"]["run_id"])
    file_record = {"media_type": "application/pdf", "sha256": digest}
    try:
        file_record["path"] = source.resolve().relative_to(PROJECT_ROOT).as_posix()
    except (OSError, ValueError):
        pass  # External paths stay out of shareable output.
    if result.page_count is not None:
        file_record["page_count"] = result.page_count

    bundle["documents"].append({
        "document_id": document_id,
        "kind": "literature",
        "metadata": result.metadata,
        "file": file_record,
        "blocks": result.blocks,
    })
    bundle["evidence"] = result.evidence
    bundle["issues"] = result.issues
    bundle["run"]["status"] = result.status
    return bundle


def escape_markdown(text):
    escaped = re.sub(r"([\\`*_\[\]<>|~])", r"\\\1", text)
    return re.sub(r"^( {0,3}(?:\d{1,9})?)([#+\-=.)])(?=\s|$)", r"\1\\\2", escaped, flags=re.MULTILINE)


def render_table(table):
    cells = {(cell["row_index"], cell["column_index"]): cell for cell in table["cells"]}
    columns = range(1, table["column_count"] + 1)
    first_row_is_header = all(cells.get((1, col), {}).get("role") == "header" for col in columns)
    rows = []
    for row in range(1, table["row_count"] + 1):
        entries = [cells.get((row, col), {}).get("text", "") for col in columns]
        rows.append([escape_markdown(" ".join(text.splitlines())) for text in entries])
    if not first_row_is_header:
        rows.insert(0, [f"第 {col} 列" for col in columns])
    rows.insert(1, ["---" for _ in columns])
    return "\n".join("| " + " | ".join(row) + " |" for row in rows)


def render_markdown(bundle):
    document = next(iter(bundle["documents"]), {})
    metadata = document.get("metadata", {})
    evidence = {record["evidence_id"]: record for record in bundle["evidence"]}
    rendered_ids = {}

    def source_note(evidence_ids):
        notes = []
        for evidence_id in dict.fromkeys(evidence_ids):
            locator = evidence[evidence_id]["locator"]
            page = f"来源 PDF 第 {locator['page_index']} 页"
            if "page_label" in locator:
                page += f"（印刷页码 {escape_markdown(locator['page_label'])}）"
            notes.append(f"{page} · `{evidence_id}`")
            rendered_ids[evidence_id] = None
        return " · ".join(notes)

    title = escape_markdown(" ".join(metadata.get("title", "文献解析").splitlines()))
    parts = [f"# {title}", f"- 解析状态 `{bundle['run']['status']}`"]
    if metadata.get("authors"):
        parts.append("- 作者 " + ", ".join(escape_markdown(name) for name in metadata["authors"]))
    if "publication_year" in metadata:
        parts.append(f"- 出版年份 {metadata['publication_year']}")
    if "doi" in metadata:
        doi = metadata["doi"]
        value = f" {escape_markdown(doi['value'])}" if "value" in doi else ""
        parts.append(f"- DOI{value}（`{doi['status']}`）")
    if "file" in document:
        file_record = document["file"]
        if "page_count" in file_record:
            parts.append(f"- PDF 总页数 {file_record['page_count']}")
        parts.append(f"- 原始文件 SHA-256 `{file_record['sha256']}`")

    if document.get("blocks"):
        parts.extend(("", "## 正文", ""))
    for block in document.get("blocks", []):
        block_ids = block["evidence_ids"]
        ids = list(block_ids)
        if "table" in block:
            table = block["table"]
            parts.append(render_table(table))
            ids.extend(ev_id for cell in table["cells"] for ev_id in cell["evidence_ids"])
        else:
            text = "\n".join(
                evidence[evidence_id].get("excerpt", {}).get("text", "") for evidence_id in block_ids
            ).strip()
            text = escape_markdown(text)
            if block["role"] == "heading":
                level = min(2 + block.get("heading_level", 1), 6)
                text = f"{'#' * level} " + " ".join(text.splitlines())
            elif block["role"] == "title":
                text = "**" + " ".join(text.splitlines()) + "**"
            if text:
                parts.append(text)
        parts.extend(("", source_note(ids), ""))

    if bundle["issues"]:
        parts.extend(("", "## 提取诊断", ""))
        for issue in bundle["issues"]:
            location = issue.get("locator")
            page = f" PDF 第 {location['page_index']} 页" if location else ""
            parts.append(f"- `{issue['code']}`{page} · {escape_markdown(issue['message'])}")
    return "\n".join(parts).rstrip() + "\n", list(rendered_ids)


def write_bundle(output_dir, bundle, markdown):
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    # Stage both files before claiming the destination. Publish JSON last.
    files = {
        "paper.md": markdown,
        "paper.json": json.dumps(bundle, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
    }
    with TemporaryDirectory(prefix=".literature-parsing-", dir=output_dir.parent) as staging_dir:
        staging = Path(staging_dir)
        for name, content in files.items():
            (staging / name).write_text(content, encoding="utf-8", newline="\n")
        output_dir.mkdir()
        published = []
        try:
            for name in files:
                destination = output_dir / name
                (staging / name).rename(destination)
                published.append(destination)
        except OSError:
            for destination in published:
                destination.unlink(missing_ok=True)
            output_dir.rmdir()
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, metavar="INPUT.pdf")
    parser.add_argument("--out-dir", required=True, type=Path, help="New directory for paper.json and paper.md")
    args = parser.parse_args()
    if args.out_dir.exists() or args.out_dir.is_symlink():
        parser.error("--out-dir must be a new path; existing files are left intact")

    bundle = new_bundle(args.source)
    markdown, evidence_ids = render_markdown(bundle)
    run = bundle["run"]
    run["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    bundle["artifacts"].append({
        "artifact_id": f"artifact-{run['run_id']}-markdown",
        "created_by_run_id": run["run_id"],
        "media_type": "text/markdown",
        "path": "paper.md",
        "evidence_ids": evidence_ids,
        "claim_ids": [],
    })
    try:
        validate_bundle(bundle)
        write_bundle(args.out_dir, bundle, markdown)
    except (ValueError, OSError) as error:
        print(f"Could not write the bundle: {error}", file=sys.stderr)
        return 2
    print(f"{run['status']}: {args.out_dir}")
    return 1 if run["status"] == "failed" else 0


if __name__ == "__main__":
    raise SystemExit(main())
