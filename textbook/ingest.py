"""Ingest, first half: capture a raw document and build its tree and chunks.

One command, one document, one unit, one source. The stages here are the
deterministic ones — hash and skip if seen, extract text into raw, build the
document tree, cut chunks — and each leaves a file the next stage reads.
Tagging and compiling are later stages and start from the chunks.

Raw is immutable: this module writes a document's files once and never
edits them. The manifest is append-only and is the record of what was
captured, from where, and with which hash.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from textbook.extract import EXHIBIT_PREFIX, Extracted, ExtractError, extract, format_of
from textbook.locking import append_line
from textbook.taxonomy import read_taxonomy
from textbook.tree import (
    attach_page_exhibits,
    DEFAULT_CHUNK_TOKENS,
    Chunk,
    DocumentTree,
    PageIndexRunner,
    TreeError,
    bookmarks_tree,
    chunk_tree,
    chunks_path,
    has_bookmarks,
    headings_tree,
    pageindex_tree,
    run_pageindex,
    tree_path,
    write_chunks,
)

RAW_DIR = Path("raw")
MANIFEST = RAW_DIR / "manifest.jsonl"

_SOURCE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


class IngestError(ValueError):
    """A document that could not be ingested. Nothing was written."""


@dataclass
class IngestReport:
    doc_id: str
    sha256: str
    skipped: bool = False
    original: Path | None = None
    text: Path | None = None
    tree: Path | None = None
    chunks: Path | None = None
    chunk_count: int = 0
    node_count: int = 0
    warnings: list[str] = field(default_factory=list)


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def read_manifest(root: Path) -> list[dict]:
    path = root / MANIFEST
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "document"


def ingest(
    root: Path,
    file: Path,
    *,
    unit: str,
    source: str,
    model: str | None = None,
    max_tokens: int = DEFAULT_CHUNK_TOKENS,
    runner: PageIndexRunner = run_pageindex,
    now: datetime | None = None,
) -> IngestReport:
    if not file.is_file():
        raise IngestError(f"{file}: no such file")
    if not _SOURCE.match(source):
        raise IngestError(f"source {source!r} must be a short lower-case token")
    try:
        fmt = format_of(file)
    except ExtractError as exc:
        raise IngestError(str(exc)) from exc
    taxonomy = read_taxonomy(root)
    if taxonomy is None:
        raise IngestError("no taxonomy loaded; run `textbook taxonomy load` first")
    if taxonomy.unit(unit) is None:
        raise IngestError(f"unit {unit!r} is not in the taxonomy")
    # A PDF that carries its own bookmarks is given a tree from them, which
    # is deterministic and free. Only one with none falls back to PageIndex,
    # and only that case needs a model.
    bookmarked = fmt == "pdf" and has_bookmarks(file)
    if fmt == "pdf" and model is None and not bookmarked:
        raise IngestError(
            "a PDF with no bookmarks needs --model: its tree is built by PageIndex, "
            "which needs a model"
        )

    digest = sha256_of(file)
    for line in read_manifest(root):
        if line.get("sha256") == digest:
            return IngestReport(doc_id=line["doc_id"], sha256=digest, skipped=True,
                                text=root / line["text"], tree=tree_path(root, line["doc_id"]))

    doc_id = f"{slug(file.stem)}-{digest[:8]}"
    raw_dir = root / RAW_DIR / source
    original = raw_dir / f"{doc_id}{file.suffix.lower()}"
    # The original keeps its own suffix; the extracted text gets its own
    # name, so a Markdown original is never overwritten by its tidied copy.
    text_file = raw_dir / f"{doc_id}.text.md"
    exhibits_dir = raw_dir / f"{doc_id}-exhibits"

    # Everything that can fail runs before the first write.
    try:
        extracted: Extracted = extract(file)
    except ExtractError as exc:
        raise IngestError(str(exc)) from exc
    # POSIX, never the platform separator: these become content — the tree's
    # `text`, the manifest, and the exhibit links inside the extracted text —
    # and are read back on a machine other than the one that wrote them.
    text_rel = text_file.relative_to(root).as_posix()
    exhibits_rel = exhibits_dir.relative_to(root).as_posix()
    # Exhibit references become vault-relative, so the text and the tree name
    # the file exactly where it will live under raw.
    text = extracted.text.replace(f"]({EXHIBIT_PREFIX}", f"]({exhibits_rel}/")
    try:
        if bookmarked:
            tree = bookmarks_tree(file, text, doc_id=doc_id, unit=unit, source=source,
                                  text_path=text_rel, pages=len(extracted.pages))
        elif fmt == "pdf":
            tree = pageindex_tree(file, doc_id=doc_id, unit=unit, source=source, text_path=text_rel,
                                  model=model, runner=runner)
        else:
            tree = headings_tree(text, doc_id=doc_id, unit=unit, source=source, text_path=text_rel)
    except TreeError as exc:
        raise IngestError(str(exc)) from exc
    report = IngestReport(doc_id=doc_id, sha256=digest)
    if fmt == "pdf":
        _clip_to_pages(tree, len(extracted.pages), report)
        attach_page_exhibits(tree, [(a.page, a.caption, f"{exhibits_rel}/{a.name}") for a in extracted.assets if a.page])
    chunks: list[Chunk] = chunk_tree(tree, text, max_tokens=max_tokens)

    raw_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(file, original)
    text_file.write_text(text, encoding="utf-8")
    if extracted.assets:
        exhibits_dir.mkdir(parents=True, exist_ok=True)
        for asset in extracted.assets:
            (exhibits_dir / asset.name).write_bytes(asset.data)
    tree_file = tree_path(root, doc_id)
    tree_file.parent.mkdir(parents=True, exist_ok=True)
    tree_file.write_text(tree.dump(), encoding="utf-8")
    chunk_file = chunks_path(root, doc_id)
    write_chunks(chunk_file, chunks)
    stamp = (now or datetime.now(timezone.utc)).replace(microsecond=0).isoformat()
    # Under the lock: every worker of a fan-out appends here, and a torn line
    # would break `read_manifest`, which parses every one of them.
    append_line(root / MANIFEST, json.dumps({
        "doc_id": doc_id, "sha256": digest, "captured": stamp, "from": file.name,
        "format": fmt, "source": source, "unit": unit,
        "original": original.relative_to(root).as_posix(), "text": text_rel,
        "adapter": tree.adapter, "nodes": sum(1 for _ in tree.walk()), "chunks": len(chunks),
        "exhibits": sum(1 for n in tree.walk() if n.kind == "exhibit"),
    }, ensure_ascii=False) + "\n")

    report.original, report.text, report.tree, report.chunks = original, text_file, tree_file, chunk_file
    report.chunk_count, report.node_count = len(chunks), sum(1 for _ in tree.walk())
    from textbook.log import append_log

    append_log(root, "ingest", doc_id, [
        f"from {file.name} ({fmt}, sha256 {digest[:12]}) as {source} for {unit}",
        f"tree {tree.adapter}: {report.node_count} nodes; {report.chunk_count} chunks; "
        f"{sum(1 for n in tree.walk() if n.kind == 'exhibit')} exhibits",
        *report.warnings,
    ], now=now)
    return report


def _clip_to_pages(tree: DocumentTree, page_count: int, report: IngestReport) -> None:
    """PageIndex occasionally cites a page past the end; clip rather than refuse."""
    for node in tree.walk():
        if node.end > page_count:
            report.warnings.append(f"node {node.id} ({node.title!r}) ends at page {node.end} of {page_count}; clipped")
            node.end = page_count
            node.start = min(node.start, page_count)
