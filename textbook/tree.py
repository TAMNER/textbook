"""The document tree: one schema, three adapters, and the chunks cut from it.

A tree is the section structure of one raw document: nodes with ids,
titles, one-line summaries, and a range into the text. Text formats get
their tree from a deterministic heading parser. A PDF gets it from its own
bookmarks where it has them — the publisher's division of the document,
pointing at pages, free and the same every run — and from PageIndex where it
has none, which is a model reasoning the sections out and is the only place
in ingest a model is needed. All three emit the schema below, which is what
makes the seam real: nothing downstream knows which adapter ran.

Ranges are pages for a PDF and lines for text. A chunk is a node's own
text — what sits under its heading before its first child — cut to a token
bound, carrying the node id and its range so a citation can be exact.
"""

from __future__ import annotations

import json
import re
from collections import Counter as Tally
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, model_validator

from textbook.extract import PAGE_MARKER
from textbook.tokens import Counter, default_counter

TREES_DIR = Path("_meta") / "trees"
CHUNKS_DIR = Path("_meta") / "chunks"

RangeKind = Literal["page", "line"]


class TreeError(ValueError):
    """A tree that must not be stored."""


NodeKind = Literal["section", "exhibit"]


class Node(BaseModel):
    id: str
    title: str
    summary: str = ""
    start: int
    end: int
    nodes: list["Node"] = []
    #: A section is text under a heading. An exhibit is a chart, figure, or
    #: table lifted out at ingest: its title is the caption, its range the
    #: lines (or page) it sits on, and `asset` the vault-relative path of the
    #: image, or None for a table, whose rows are its text.
    kind: NodeKind = "section"
    asset: str | None = None

    @property
    def sections(self) -> list["Node"]:
        return [n for n in self.nodes if n.kind == "section"]

    @property
    def exhibits(self) -> list["Node"]:
        return [n for n in self.nodes if n.kind == "exhibit"]

    @model_validator(mode="after")
    def _range_is_sane(self) -> "Node":
        if self.start < 1 or self.end < self.start:
            raise ValueError(f"node {self.id!r}: range {self.start}-{self.end} is not a range")
        for child in self.nodes:
            if child.start < self.start or child.end > self.end:
                raise ValueError(
                    f"node {child.id!r} ({child.start}-{child.end}) lies outside its parent {self.id!r} ({self.start}-{self.end})"
                )
        return self

    def walk(self) -> Iterable["Node"]:
        yield self
        for child in self.nodes:
            yield from child.walk()


class DocumentTree(BaseModel):
    doc_id: str
    unit: str
    source: str
    adapter: Literal["pageindex", "headings", "bookmarks"]
    #: Path of the extracted text, relative to the vault root.
    text: str
    range_kind: RangeKind
    nodes: list[Node]

    @model_validator(mode="after")
    def _ids_unique(self) -> "DocumentTree":
        seen: set[str] = set()
        for node in self.walk():
            if node.id in seen:
                raise ValueError(f"node id {node.id!r} appears twice")
            seen.add(node.id)
        return self

    def walk(self) -> Iterable[Node]:
        for node in self.nodes:
            yield from node.walk()

    def node(self, node_id: str) -> Node | None:
        return next((n for n in self.walk() if n.id == node_id), None)

    def dump(self) -> str:
        return json.dumps(self.model_dump(), indent=2, ensure_ascii=False) + "\n"

    @classmethod
    def read(cls, path: Path) -> "DocumentTree":
        return cls.model_validate_json(path.read_text(encoding="utf-8"))


class Chunk(BaseModel):
    id: str
    doc_id: str
    node_id: str
    range_kind: RangeKind
    start: int
    end: int
    tokens: int
    text: str


# -- text access -----------------------------------------------------------------

def _lines(text: str) -> list[str]:
    return text.splitlines()


def page_texts(text: str) -> dict[int, str]:
    """Split extracted PDF text back into pages by its markers."""
    pages: dict[int, list[str]] = {}
    current: int | None = None
    for line in _lines(text):
        marker = PAGE_MARKER.match(line.strip())
        if marker:
            current = int(marker["n"])
            pages[current] = []
        elif current is not None:
            pages[current].append(line)
    return {n: "\n".join(body).strip() for n, body in pages.items()}


def node_text(tree: DocumentTree, node: Node, text: str) -> str:
    """The whole text under a node, children included."""
    if tree.range_kind == "page":
        pages = page_texts(text)
        return "\n\n".join(pages.get(n, "") for n in range(node.start, node.end + 1)).strip()
    return "\n".join(_lines(text)[node.start - 1 : node.end]).strip()


def own_range(node: Node) -> tuple[int, int] | None:
    """The part of a node's range before its first section child, if any.
    Exhibit children sit inside that text and do not cut it short."""
    sections = node.sections
    if not sections:
        return node.start, node.end
    first = min(child.start for child in sections)
    return (node.start, first - 1) if first > node.start else None


def exhibit_text(node: Node, lines: list[str] | None) -> str:
    """What an exhibit node says: its image line, or its caption and rows."""
    if node.asset:
        return f"![{node.title}]({node.asset})"
    if lines is not None:
        return "\n".join(lines[node.start - 1 : node.end]).strip()
    return f"Table: {node.title}"


# -- heading parser adapter ------------------------------------------------------

_HEADING = re.compile(r"^(?P<hashes>#{1,6})\s+(?P<title>.+?)\s*#*\s*$")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
SUMMARY_CHARS = 160


def first_sentence(text: str, limit: int = SUMMARY_CHARS) -> str:
    """A deterministic one-line summary: the first sentence of the prose,
    skipping list markers, table rows, fences, and page markers."""
    for paragraph in re.split(r"\n\s*\n", text):
        line = " ".join(paragraph.split())
        if not line or line.startswith(("|", "```", "<!--", "$$", "#")):
            continue
        line = re.sub(r"^(?:[-*]|\d+\.)\s+", "", line)
        sentence = _SENTENCE_END.split(line, 1)[0]
        return sentence if len(sentence) <= limit else sentence[: limit - 1].rstrip() + "…"
    return ""


def headings_tree(text: str, *, doc_id: str, unit: str, source: str, text_path: str) -> DocumentTree:
    """Build a tree from `#` headings outside fences. Ranges are line numbers."""
    lines = _lines(text)
    found: list[tuple[int, int, str]] = []  # (line, depth, title)
    in_fence = False
    for number, line in enumerate(lines, start=1):
        if line.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        match = _HEADING.match(line)
        if match:
            found.append((number, len(match["hashes"]), match["title"]))

    total = len(lines)
    entries: list[dict] = []
    if found and found[0][0] > 1 and any(l.strip() for l in lines[: found[0][0] - 1]):
        entries.append({"depth": 0, "title": "Preamble", "start": 1, "end": found[0][0] - 1})
    if not found:
        entries.append({"depth": 0, "title": "Document", "start": 1, "end": max(total, 1)})
    for i, (line, depth, title) in enumerate(found):
        # A node runs to the line before the next heading of the same or a shallower depth.
        end = total
        for later_line, later_depth, _ in found[i + 1 :]:
            if later_depth <= depth:
                end = later_line - 1
                break
        entries.append({"depth": depth, "title": title, "start": line, "end": end})

    counter = 0
    roots: list[Node] = []
    stack: list[tuple[Node, int]] = []
    for entry in entries:
        counter += 1
        body = "\n".join(lines[entry["start"] : entry["end"]]) if entry["depth"] else "\n".join(lines[entry["start"] - 1 : entry["end"]])
        node = Node(
            id=f"{counter:04d}", title=entry["title"], summary=first_sentence(body),
            start=entry["start"], end=entry["end"],
        )
        if entry["depth"] == 0:
            # Preamble and headingless documents are roots that never take children.
            roots.append(node)
            continue
        while stack and stack[-1][1] >= entry["depth"]:
            stack.pop()
        if stack:
            stack[-1][0].nodes.append(node)
        else:
            roots.append(node)
        stack.append((node, entry["depth"]))

    # Exhibits: an image line, or a `Table:` caption with the rows under it,
    # becomes a node of the innermost section whose range holds it.
    for start, end, title, asset in find_exhibits(lines):
        counter += 1
        parent = _innermost(roots, start)
        exhibit = Node(id=f"{counter:04d}", title=title, summary=title, start=start, end=end, kind="exhibit", asset=asset)
        (parent.nodes if parent is not None else roots).append(exhibit)
    try:
        return DocumentTree(
            doc_id=doc_id, unit=unit, source=source, adapter="headings",
            text=text_path, range_kind="line", nodes=_revalidate(roots),
        )
    except ValueError as exc:
        raise TreeError(str(exc)) from exc


def find_exhibits(lines: list[str]) -> list[tuple[int, int, str, str | None]]:
    """(start, end, caption, asset) for every exhibit in a text, outside fences."""
    from textbook.extract import IMAGE_LINE, TABLE_CAPTION

    found: list[tuple[int, int, str, str | None]] = []
    in_fence = False
    number = 0
    while number < len(lines):
        number += 1
        line = lines[number - 1]
        if line.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        image = IMAGE_LINE.match(line.strip())
        if image:
            found.append((number, number, image["caption"] or "Exhibit", image["target"]))
            continue
        table = TABLE_CAPTION.match(line.strip())
        if table and number < len(lines) and lines[number].lstrip().startswith("|"):
            end = number
            while end < len(lines) and lines[end].lstrip().startswith("|"):
                end += 1
            found.append((number, end, table["caption"], None))
            number = end
    return found


def _innermost(roots: list[Node], line: int) -> Node | None:
    best: Node | None = None
    for node in roots:
        for candidate in node.walk():
            if candidate.kind == "section" and candidate.start <= line <= candidate.end:
                if best is None or (candidate.end - candidate.start) <= (best.end - best.start):
                    best = candidate
    return best


def attach_page_exhibits(tree: DocumentTree, assets: list[tuple[int, str, str]]) -> None:
    """Add an exhibit node per (page, caption, asset) under the innermost
    section covering that page. For trees whose ranges are pages."""
    counter = sum(1 for _ in tree.walk())
    for page, caption, asset in assets:
        counter += 1
        parent = _innermost(tree.nodes, page)
        exhibit = Node(id=f"x{counter:04d}", title=caption, summary=caption, start=page, end=page, kind="exhibit", asset=asset)
        (parent.nodes if parent is not None else tree.nodes).append(exhibit)


def _revalidate(nodes: list[Node]) -> list[Node]:
    # Children were appended after construction; rebuild so the range checks run.
    return [Node.model_validate(n.model_dump()) for n in nodes]


# -- Bookmarks adapter -------------------------------------------------------------
#
# A PDF that carries its own bookmarks needs no model to be given a tree. The
# outline is the publisher's own division of the document into sections, each
# pointing at a page, which is the same thing PageIndex is asked to infer and
# a better one: it is stated rather than guessed, it is free, and it is the
# same every run. PageIndex remains the adapter for a PDF with no bookmarks —
# a scan, or anything exported without them — which is the only case that
# still needs `--model`.
#
# A bookmark gives a start and nothing else, so a node runs to the page before
# the next bookmark at its own depth or shallower, and the last one runs to the
# end of the document. Summaries are the first sentence of the node's own
# text, as the heading adapter's are; no summary is invented.

#: A bookmark with no resolvable destination -- the books leave a glossary
#: that way -- cannot bound anything and is dropped.
def bookmark_entries(reader, depth: int = 0, items=None) -> list[tuple[int, int, str]]:
    """(page, depth, title) for every bookmark, in document order."""
    found: list[tuple[int, int, str]] = []
    for item in (reader.outline if items is None else items):
        if isinstance(item, list):
            found.extend(bookmark_entries(reader, depth + 1, item))
            continue
        try:
            page = reader.get_destination_page_number(item) + 1
        except Exception:
            continue
        title = " ".join(str(item.title).split())
        if title:
            found.append((page, depth, title))
    return found


def bookmarks_tree(
    pdf: Path, text: str, *, doc_id: str, unit: str, source: str, text_path: str, pages: int
) -> DocumentTree:
    """Build a tree from a PDF's own bookmarks. Ranges are pages.

    `text` is the extracted text, page by page behind its markers, and is
    what the summaries are taken from; `text_path` is only where it will be
    stored, as it is for every other adapter.
    """
    from pypdf import PdfReader

    try:
        entries = bookmark_entries(PdfReader(str(pdf)))
    except Exception as exc:
        raise TreeError(f"{doc_id}: cannot read the PDF's bookmarks: {exc}") from exc
    if not entries:
        raise TreeError(f"{doc_id}: has no bookmarks")

    by_page = page_texts(text)

    counter = 0
    roots: list[Node] = []
    stack: list[tuple[Node, int]] = []
    if entries[0][0] > 1:
        counter += 1
        roots.append(Node(
            id=f"{counter:04d}", title="Front matter",
            summary=first_sentence("\n\n".join(by_page.get(n, "") for n in range(1, entries[0][0]))),
            start=1, end=entries[0][0] - 1,
        ))
    for index, (page, depth, title) in enumerate(entries):
        end = pages
        for later_page, later_depth, _ in entries[index + 1:]:
            if later_depth <= depth:
                end = max(page, later_page - 1)
                break
        counter += 1
        node = Node(
            id=f"{counter:04d}", title=title,
            summary=first_sentence("\n\n".join(by_page.get(n, "") for n in range(page, end + 1))),
            start=page, end=end,
        )
        while stack and stack[-1][1] >= depth:
            stack.pop()
        # A bookmark nested under one that starts on the same page or later is
        # still its child; the depth is what the book says, not the geometry.
        if stack:
            stack[-1][0].nodes.append(node)
        else:
            roots.append(node)
        stack.append((node, depth))

    for node in roots:
        _cover_children(node)

    try:
        return DocumentTree(
            doc_id=doc_id, unit=unit, source=source, adapter="bookmarks",
            text=text_path, range_kind="page", nodes=_revalidate(roots),
        )
    except ValueError as exc:
        raise TreeError(f"{doc_id}: {exc}") from exc


def _cover_children(node: Node) -> None:
    """Stretch a node to the last page of its own subtree.

    A node ends the page before the next bookmark at its own depth or
    shallower, which is right until the book starts the next section on a
    page one of this section's own subsections also starts on -- two
    bookmarks, one page, the deeper one first. The parent then ends before a
    child it contains. Pages are the granularity, so the page is shared and
    the parent's own text still skips whatever its children hold.
    """
    for child in node.nodes:
        _cover_children(child)
    if node.nodes:
        node.end = max(node.end, max(c.end for c in node.nodes))


def has_bookmarks(pdf: Path) -> bool:
    """Whether a PDF carries an outline a tree can be built from."""
    from pypdf import PdfReader

    try:
        return bool(bookmark_entries(PdfReader(str(pdf))))
    except Exception:
        return False


# -- PageIndex adapter -------------------------------------------------------------

#: Runs PageIndex on a PDF and returns its result dict. Injected so tests
#: supply a canned result; the default calls the real package, which makes
#: its own model calls through LiteLLM with the model name it is given.
PageIndexRunner = Callable[[Path, str], dict]


def run_pageindex(pdf: Path, model: str) -> dict:
    import pageindex

    return pageindex.page_index(str(pdf), model=model, if_add_node_id="yes", if_add_node_summary="yes")


def pageindex_tree(
    pdf: Path, *, doc_id: str, unit: str, source: str, text_path: str, model: str,
    runner: PageIndexRunner = run_pageindex,
) -> DocumentTree:
    """Convert PageIndex's structure to the shared schema. Ranges are pages."""
    result = runner(pdf, model)
    structure = result.get("structure") if isinstance(result, dict) else None
    if not isinstance(structure, list) or not structure:
        raise TreeError(f"{doc_id}: PageIndex returned no structure")
    counter = 0

    def convert(raw: dict, parent: tuple[int, int] | None) -> Node:
        nonlocal counter
        counter += 1
        start = _int(raw.get("start_index"))
        end = _int(raw.get("end_index"), start)
        if start is None:
            raise TreeError(f"{doc_id}: node {raw.get('title')!r} has no start_index")
        node_id = str(raw.get("node_id") or f"{counter:04d}")
        children = [convert(child, (start, end)) for child in raw.get("nodes") or []]
        if children:
            end = max(end, max(c.end for c in children))
        return Node(
            id=node_id, title=str(raw.get("title") or "").strip() or f"Section {node_id}",
            summary=" ".join(str(raw.get("summary") or "").split()), start=start, end=end, nodes=children,
        )

    try:
        nodes = [convert(raw, None) for raw in structure]
        return DocumentTree(
            doc_id=doc_id, unit=unit, source=source, adapter="pageindex",
            text=text_path, range_kind="page", nodes=nodes,
        )
    except ValueError as exc:
        raise TreeError(f"{doc_id}: {exc}") from exc


def _int(value, default=None):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


# -- chunks -----------------------------------------------------------------------

DEFAULT_CHUNK_TOKENS = 1200


def chunk_tree(tree: DocumentTree, text: str, *, max_tokens: int = DEFAULT_CHUNK_TOKENS, count: Counter | None = None) -> list[Chunk]:
    """Cut every node's own text into chunks of at most `max_tokens`.

    A node's own text is the part before its first child; a leaf's own
    text is all of it. Paragraphs are packed greedily; a single paragraph
    over the bound is split on sentences, and a single sentence over the
    bound is split on words, so the bound is never exceeded.
    """
    count = count or default_counter()
    chunks: list[Chunk] = []
    per_node: Tally = Tally()
    if tree.range_kind == "page":
        pages = page_texts(text)
        # Page ranges are coarse: two sibling sections often share a page. A
        # page is chunked once, under the first node in document order that
        # covers it, so no paragraph is tagged or compiled twice.
        claimed: set[int] = set()
    lines = _lines(text)

    for node in tree.walk():
        if node.kind == "exhibit":
            # An exhibit's text is its image line or its caption and rows; a
            # picture is not cut into pieces.
            body = exhibit_text(node, lines if tree.range_kind == "line" else None)
            chunks.append(Chunk(
                id=f"{tree.doc_id}:{node.id}:01", doc_id=tree.doc_id, node_id=node.id,
                range_kind=tree.range_kind, start=node.start, end=node.end, tokens=count(body), text=body,
            ))
            continue
        span = own_range(node)
        if span is None:
            continue
        start, end = span
        skip = {(x.start, x.end) for x in node.exhibits}
        if tree.range_kind == "page":
            fresh = [n for n in range(start, end + 1) if n not in claimed]
            claimed.update(fresh)
            pieces = [(n, n, p) for n in fresh for p in _paragraphs(pages.get(n, "")) if not p.startswith("![")]
        else:
            pieces = [
                piece for piece in _line_paragraphs(lines, start, end)
                if not any(a <= piece[0] <= b for a, b in skip)
            ]
        for piece_start, piece_end, body in _pack(pieces, max_tokens, count):
            per_node[node.id] += 1
            chunks.append(Chunk(
                id=f"{tree.doc_id}:{node.id}:{per_node[node.id]:02d}",
                doc_id=tree.doc_id, node_id=node.id, range_kind=tree.range_kind,
                start=piece_start, end=piece_end, tokens=count(body), text=body,
            ))
    return chunks


def _paragraphs(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]


def _line_paragraphs(lines: list[str], start: int, end: int) -> list[tuple[int, int, str]]:
    """Paragraphs within lines start..end (1-based, inclusive) with their line ranges.
    The heading line itself is skipped: it is the node's title, not its text."""
    pieces: list[tuple[int, int, str]] = []
    current: list[str] = []
    first = 0
    for number in range(start, end + 1):
        line = lines[number - 1]
        if _HEADING.match(line) and number == start:
            continue
        if line.strip():
            if not current:
                first = number
            current.append(line)
        elif current:
            pieces.append((first, number - 1, "\n".join(current)))
            current = []
    if current:
        pieces.append((first, end, "\n".join(current)))
    return pieces


def _pack(pieces: list[tuple[int, int, str]], max_tokens: int, count: Counter) -> list[tuple[int, int, str]]:
    packed: list[tuple[int, int, str]] = []
    buf: list[tuple[int, int, str]] = []
    buf_tokens = 0

    def flush() -> None:
        nonlocal buf, buf_tokens
        if buf:
            packed.append((buf[0][0], buf[-1][1], "\n\n".join(b[2] for b in buf)))
            buf, buf_tokens = [], 0

    for start, end, body in pieces:
        for part in _split_to_fit(body, max_tokens, count):
            tokens = count(part)
            if buf and buf_tokens + tokens + 1 > max_tokens:
                flush()
            buf.append((start, end, part))
            buf_tokens += tokens + 1
    flush()
    return packed


def _split_to_fit(body: str, max_tokens: int, count: Counter) -> list[str]:
    if count(body) <= max_tokens:
        return [body]
    parts: list[str] = []
    for sentence in _SENTENCE_END.split(" ".join(body.split())):
        if count(sentence) <= max_tokens:
            parts.append(sentence)
            continue
        words = sentence.split()
        current: list[str] = []
        for word in words:
            if current and count(" ".join(current + [word])) > max_tokens:
                parts.append(" ".join(current))
                current = []
            current.append(word)
        if current:
            parts.append(" ".join(current))
    # Re-pack sentences greedily so we do not emit one chunk per sentence.
    merged: list[str] = []
    for part in parts:
        if merged and count(merged[-1] + " " + part) <= max_tokens:
            merged[-1] = merged[-1] + " " + part
        else:
            merged.append(part)
    return merged


# -- display ------------------------------------------------------------------------

def render_tree(tree: DocumentTree) -> str:
    unit = "p." if tree.range_kind == "page" else "l."
    out = [f"{tree.doc_id}  ({tree.adapter}; {tree.source}; unit {tree.unit}; text {tree.text})"]

    def walk(nodes: list[Node], depth: int) -> None:
        for node in nodes:
            span = f"{unit}{node.start}" if node.start == node.end else f"{unit}{node.start}-{node.end}"
            summary = f"  — {node.summary}" if node.summary and node.kind == "section" else ""
            kind = "  [exhibit]" + (f" {node.asset}" if node.asset else " (table)") if node.kind == "exhibit" else ""
            out.append(f"{'  ' * depth}{node.id}  {node.title}  [{span}]{kind}{summary}")
            walk(node.nodes, depth + 1)

    walk(tree.nodes, 1)
    return "\n".join(out) + "\n"


@dataclass(frozen=True)
class StoredTree:
    tree: DocumentTree
    path: Path


def tree_path(root: Path, doc_id: str) -> Path:
    return root / TREES_DIR / f"{doc_id}.json"


def chunks_path(root: Path, doc_id: str) -> Path:
    return root / CHUNKS_DIR / f"{doc_id}.jsonl"


def write_chunks(path: Path, chunks: list[Chunk]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(c.model_dump(), ensure_ascii=False) + "\n" for c in chunks), encoding="utf-8")


def read_chunks(path: Path) -> list[Chunk]:
    return [Chunk.model_validate_json(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
