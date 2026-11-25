"""Library: the tree, rendered notes, the Source panel, search and the drawer.

Reading is the half of the app that never writes. Every page here is built
from the state's notes and tree and from the note file the state already
knows the path of: a stem or id arriving in a URL is only ever a key into
those dictionaries, so a request cannot name a file. An id the taxonomy
holds but no note answers to is still a page (it says there is nothing here
yet); an id nothing holds is a 404.

Backlinks need every note in the vault parsed, which is slow the first time,
so the note page never asks for them: it leaves a placeholder that fetches
`/backlinks/<stem>` once the page is on screen. The Source panel is fetched
the same way, since it reads document trees and extracted text.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

import frontmatter
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

from textbook.notes import Note, split_sections
from textbook.study import catalogue
from textbook.study.catalogue import CatalogueError, Node
from textbook.study.render import RenderedSection, render_cloze, render_markdown, render_note
from textbook.study.schedule import CardState
from textbook.study.state import NoteRef, StudyState
from textbook.study.web import page, templates
from textbook.tree import TREES_DIR, DocumentTree, node_text

router = APIRouter()

DRAWER_MODES = ("library", "practice")


# -- lookups ---------------------------------------------------------------------


def _state(request: Request) -> StudyState:
    return request.app.state.study


def _fragment(request: Request, template: str, **context) -> HTMLResponse:
    """A piece of a page for htmx to swap in: no frame, the shared context."""
    return templates.TemplateResponse(request, template, {**_state(request).common, **context, "request": request})


def _trees(state: StudyState) -> list[Node]:
    """The tree of every level in the taxonomy, current level first."""
    numbers = [number for number, _ in state.common.get("levels") or []]
    numbers.sort(key=lambda n: n != state.settings.level)
    found = []
    for number in numbers:
        try:
            found.append(state.tree(number))
        except CatalogueError:
            continue
    return found


def _locate(state: StudyState, node_id: str) -> list[Node] | None:
    """The chain level → … → node for an id in any level's tree, or None."""

    def walk(node: Node, trail: list[Node]) -> list[Node] | None:
        trail = [*trail, node]
        if node.id == node_id:
            return trail
        for child in node.children:
            hit = walk(child, trail)
            if hit is not None:
                return hit
        return None

    for tree in _trees(state):
        hit = walk(tree, [])
        if hit is not None:
            return hit
    return None


def _read(ref: NoteRef) -> tuple[dict, str]:
    """A note's frontmatter and body. A note that will not parse is shown
    as its raw text with no frontmatter; lint is the one to refuse it."""
    try:
        text = ref.path.read_text(encoding="utf-8")
    except OSError:
        return {}, ""
    try:
        post = frontmatter.loads(text)
        return dict(post.metadata), post.content
    except Exception:
        return {}, text


def _status(state: StudyState, outcome_id: str, fallback: str | None = None) -> str:
    """An outcome's status as its note's frontmatter says it now, so a flip
    made while the app runs shows everywhere the note page shows it. The
    catalogue tree is cached per level and goes stale; it is only the
    fallback for a note that says nothing."""
    ref = state.note(outcome_id)
    if ref is None or ref.kind != "outcome" or ref.stem != outcome_id:
        return fallback or "empty"
    meta, _ = _read(ref)
    return str(meta.get("status") or fallback or "empty")


def _rel(state: StudyState, ref: NoteRef) -> str:
    return ref.path.resolve().relative_to(state.root).as_posix()


def _obsidian(path: Path) -> str:
    return "obsidian://open?path=" + quote(str(path.resolve()), safe="")


def _title(ref: NoteRef, meta: dict, node: Node | None = None) -> str:
    if ref.kind == "outcome":
        return str(meta.get("statement") or (node.title if node else ref.stem))
    if ref.kind == "unit":
        return str(meta.get("title") or (node.title if node else ref.stem))
    if ref.kind == "query":
        return " ".join(str(meta.get("question") or "").split()) or ref.stem
    return ref.stem


def _render(state: StudyState, ref: NoteRef, body: str):
    # `render_note` reads only the body; the frontmatter model is not needed.
    return render_note(Note(type=ref.kind, meta=None, body=body), resolve=state.resolve)  # type: ignore[arg-type]


def _visible(sections: list[RenderedSection]) -> list[RenderedSection]:
    """Sections with something in them; an empty shell's headings are not reading matter."""
    return [s for s in sections if s.html.strip()]


def _link(state: StudyState, stem: str | None) -> dict | None:
    """A footer stem as a control: its URL and stem, or None for no note."""
    if not stem:
        return None
    ref = state.note(stem)
    if ref is None:
        return None
    return {"href": f"/note/{ref.stem}", "stem": ref.stem}


def _seen(state: StudyState, card_ids: list[str]) -> int:
    answered = state.answered()
    return sum(1 for cid in card_ids if answered.get(cid, (0, 0))[0] > 0)


def _card_view(state: StudyState, card: dict) -> dict:
    resolve = state.resolve
    if card.get("type") == "cloze":
        front = render_cloze(card.get("front") or "", reveal=True, resolve=resolve)
    else:
        front = render_markdown(card.get("front") or "", resolve=resolve)
    back = card.get("back") or ""
    return {
        "id": card.get("id"),
        "type": card.get("type"),
        "front": front,
        "back": render_markdown(back, resolve=resolve) if back.strip() else "",
        "marks": card.get("marks"),
        "rubric": [
            {"marks": point.get("marks"), "html": render_markdown(str(point.get("point", "")), resolve=resolve)}
            for point in card.get("rubric") or []
        ],
    }


def _cards_of(state: StudyState, rel: str, now: datetime | None = None) -> list[dict]:
    """The note's own cards, in file order, from the state's compiled list,
    each with where it stands in the schedule."""
    now = now or datetime.now(timezone.utc)
    return [
        {**_card_view(state, c), **_card_standing(state.states.get(c.get("id") or ""), now)}
        for c in state.cards
        if c.get("note") == rel
    ]


def _until(delta: timedelta) -> str:
    """A span ahead in the largest whole unit that fits: "in 3 days"."""
    minutes = max(1, int(delta.total_seconds() // 60))
    for size, word in ((60 * 24 * 365, "year"), (60 * 24 * 30, "month"), (60 * 24, "day"), (60, "hour"), (1, "minute")):
        if minutes >= size:
            count = minutes // size
            return f"in {count} {word}{'' if count == 1 else 's'}"
    return "in 1 minute"


def _card_standing(card_state: CardState | None, now: datetime) -> dict:
    """New, due, suspended, or when it is next due; and for an answered card
    its count of answers and share correct. From the replayed log only."""
    if card_state is None or card_state.is_new:
        suspended = card_state is not None and card_state.suspended
        return {
            "state": "suspended" if suspended else "new",
            "state_label": "Suspended" if suspended else "New",
            "due_at": "",
            "answers": 0,
            "correct_share": None,
        }
    if card_state.suspended:
        state, label = "suspended", "Suspended"
    elif card_state.due is None or card_state.due <= now:
        state, label = "due", "Due"
    else:
        state, label = "later", "Next due " + _until(card_state.due - now)
    # A suspended card is never due while it stays suspended: no date to give.
    local = card_state.due.astimezone() if card_state.due and not card_state.suspended else None
    due_at = f"{local.day} {local:%b %Y, %H:%M}" if local else ""
    return {
        "state": state,
        "state_label": label,
        "due_at": due_at,
        "answers": card_state.answers,
        "correct_share": round(100 * card_state.correct / card_state.answers),
    }


# -- the tree ----------------------------------------------------------------------


@dataclass
class Row:
    """One node of the drawer or the library tree, with the counts it shows."""

    node: Node
    href: str
    answered: int
    total: int
    children: list["Row"]

    @property
    def fill(self) -> float:
        return 0.0 if self.total == 0 else self.answered / self.total


def _rows(node: Node, mode: str, answered: dict[str, tuple[int, int]]) -> Row:
    card_ids = catalogue.cards_under(node)
    if mode == "practice":
        href = f"/practice/{node.id}"
    elif node.kind in ("outcome", "unit"):
        href = f"/note/{node.id}"
    else:
        href = ""
    return Row(
        node=node,
        href=href,
        answered=sum(1 for cid in card_ids if answered.get(cid, (0, 0))[0] > 0),
        total=len(card_ids),
        children=[_rows(child, mode, answered) for child in node.children],
    )


def _current_tree(state: StudyState) -> Node | None:
    try:
        return state.tree()
    except CatalogueError:
        return None


def _current_stem(request: Request) -> str | None:
    """The note the page behind an htmx request is showing, if any; only
    compared with ids, never used to look anything up."""
    path = unquote(urlsplit(request.headers.get("HX-Current-URL") or "").path)
    for marker in ("/note/", "/practice/"):
        if path.startswith(marker):
            return path[len(marker):] or None
    return None


@router.get("/library", response_class=HTMLResponse)
def library(request: Request) -> HTMLResponse:
    state = _state(request)
    tree = _current_tree(state)
    rows = _rows(tree, "library", state.answered()) if tree else None
    return page(request, "library.html", nav="library", rows=rows, card_problems=state.card_problems)


@router.get("/drawer", response_class=HTMLResponse)
def drawer(request: Request, mode: str = "library") -> HTMLResponse:
    if mode not in DRAWER_MODES:
        raise HTTPException(status_code=404)
    state = _state(request)
    tree = _current_tree(state)
    rows = _rows(tree, mode, state.answered()) if tree else None
    return _fragment(request, "_drawer.html", mode=mode, rows=rows, current=_current_stem(request))


# -- notes -------------------------------------------------------------------------


def _crumbs(trail: list[Node] | None) -> list[dict]:
    """Breadcrumbs above the note: topic and unit (the level is on the rail)."""
    if not trail:
        return []
    return [
        {"title": node.title, "id": node.id, "href": f"/note/{node.id}" if node.kind == "unit" else "/library"}
        for node in trail[1:-1]
    ]


def _note_context(**overrides) -> dict:
    context = dict(
        nav="library", kind="outcome", stem="", title="", status=None, sections=[], crumbs=[],
        previous=None, next=None, up=None, cards=[], card_count=0, obsidian=None, hub=None, routed=None,
    )
    context.update(overrides)
    return context


@router.get("/note/{stem}", response_class=HTMLResponse)
def note(request: Request, stem: str) -> HTMLResponse:
    state = _state(request)
    ref = state.note(stem)
    trail = _locate(state, ref.stem if ref else stem)
    if ref is None:
        node = trail[-1] if trail else None
        if node is None or node.kind != "outcome":
            raise HTTPException(status_code=404)
        # An outcome the taxonomy holds and no note file answers to yet.
        unit = trail[-2]
        return page(request, "note.html", **_note_context(
            stem=node.id, title=node.title, status="empty", crumbs=_crumbs(trail), up=_link(state, unit.id),
        ))
    if ref.kind == "unit":
        return _unit_page(request, state, ref, trail)
    return _note_page(request, state, ref, trail)


def _routed(state: StudyState, meta: dict) -> list[dict]:
    """The outcomes, then the concepts, a filed answer was routed through,
    as links to the notes that exist; a name no note answers to is left out."""
    found: list[dict] = []
    for key in ("outcomes", "concepts"):
        value = meta.get(key) or []
        for target in value if isinstance(value, list) else []:
            name = str(target).strip().removeprefix("[[").removesuffix("]]")
            ref = state.note(name.split("|", 1)[0].split("#", 1)[0].strip())
            if ref is None or any(r["stem"] == ref.stem for r in found):
                continue
            title = ref.stem if ref.kind == "concept" else _title(ref, _read(ref)[0])
            found.append({"stem": ref.stem, "kind": ref.kind, "title": title})
    return found


def _note_page(request: Request, state: StudyState, ref: NoteRef, trail: list[Node] | None) -> HTMLResponse:
    meta, body = _read(ref)
    node = trail[-1] if trail else None
    rendered = _render(state, ref, body)
    # A filed answer holds no cards: the parser refuses them in a query.
    cards = [] if ref.kind == "query" else _cards_of(state, _rel(state, ref))
    status = None
    if ref.kind == "outcome":
        status = str(meta.get("status") or (node.status if node else "empty"))
    return page(request, "note.html", **_note_context(
        kind=ref.kind,
        stem=ref.stem,
        title=_title(ref, meta, node),
        status=status,
        sections=_visible(rendered.sections),
        crumbs=_crumbs(trail),
        previous=_link(state, rendered.previous),
        next=_link(state, rendered.next),
        up=_link(state, rendered.up),
        cards=cards,
        card_count=len(cards),
        obsidian=_obsidian(ref.path),
        routed=_routed(state, meta) if ref.kind == "query" else None,
    ))


def _unit_page(request: Request, state: StudyState, ref: NoteRef, trail: list[Node] | None) -> HTMLResponse:
    meta, body = _read(ref)
    node = trail[-1] if trail and trail[-1].kind == "unit" else None
    rendered = _render(state, ref, body)
    hub = [
        {
            "id": child.id,
            "title": child.title,
            "status": _status(state, child.id, child.status),
            "cards": len(child.card_ids),
            "answered": _seen(state, child.card_ids),
        }
        for child in (node.children if node else [])
    ]
    return page(request, "note.html", **_note_context(
        kind="unit",
        stem=ref.stem,
        title=_title(ref, meta, node),
        sections=_visible(rendered.sections),
        crumbs=_crumbs(trail),
        card_count=len(catalogue.cards_under(node)) if node else 0,
        obsidian=_obsidian(ref.path),
        hub=hub,
    ))


@router.get("/backlinks/{stem}", response_class=HTMLResponse)
def backlinks(request: Request, stem: str) -> HTMLResponse:
    state = _state(request)
    if stem not in state.notes:
        raise HTTPException(status_code=404)
    links = []
    for source in state.backlinks.get(stem, []):
        ref = state.notes.get(source)
        if ref is None:
            continue  # a note the app has no page for
        meta = {} if ref.kind == "concept" else _read(ref)[0]
        links.append({"stem": ref.stem, "kind": ref.kind, "title": _title(ref, meta)})
    return _fragment(request, "_backlinks.html", links=links)


@router.get("/hover/{stem}", response_class=HTMLResponse)
def hover(request: Request, stem: str) -> HTMLResponse:
    state = _state(request)
    ref = state.note(stem)
    if ref is None:
        raise HTTPException(status_code=404)
    meta, body = _read(ref)
    sections = [s for s in _visible(_render(state, ref, body).sections) if s.title != "Links"]
    return _fragment(
        request, "_hover.html",
        stem=ref.stem, kind=ref.kind, title=_title(ref, meta), section=sections[0] if sections else None,
    )


# -- Source --------------------------------------------------------------------------


def _known_trees(root: Path) -> dict[str, Path]:
    """Document id → its tree file, for every tree in the vault. A ref's doc
    id is looked up here, never joined onto a path."""
    base = root / TREES_DIR
    return {p.stem: p for p in base.glob("*.json")} if base.is_dir() else {}


def _passages(root: Path, refs: list[str]) -> list[dict]:
    """Each provenance ref with its title, range and text, read the way
    `textbook tree show <doc> <node>` reads it, or with why it could not be."""
    trees = _known_trees(root)
    loaded: dict[str, tuple[DocumentTree, str] | None] = {}
    out: list[dict] = []
    for ref in refs:
        doc_id, _, node_id = ref.partition(":")
        entry = {"ref": ref, "title": "", "range": "", "text": "", "problem": None}
        out.append(entry)
        if doc_id not in loaded:
            loaded[doc_id] = None
            path = trees.get(doc_id)
            if path is not None:
                try:
                    tree = DocumentTree.read(path)
                    text_path = (root / tree.text).resolve()
                    if text_path.is_relative_to(root) and text_path.is_file():
                        loaded[doc_id] = (tree, text_path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    loaded[doc_id] = None
        found = loaded[doc_id]
        if found is None:
            entry["problem"] = "No document tree or text for this reference."
            continue
        tree, text = found
        node = tree.node(node_id)
        if node is None:
            entry["problem"] = "The document has no such section."
            continue
        unit = "pages" if tree.range_kind == "page" else "lines"
        entry["title"] = node.title
        entry["range"] = f"{unit} {node.start}-{node.end}"
        entry["text"] = node_text(tree, node, text)
    return out


@router.get("/source/{outcome_id}", response_class=HTMLResponse)
def source(request: Request, outcome_id: str, beside: str = "") -> HTMLResponse:
    """The outcome's statement, key points and source passages. Beside the
    note (`?beside=note`) the note already shows the first two, so the panel
    is the passages alone; in practice it is all three."""
    state = _state(request)
    ref = state.notes.get(outcome_id)
    if ref is not None and ref.kind != "outcome":
        raise HTTPException(status_code=404)
    trail = _locate(state, outcome_id)
    node = trail[-1] if trail and trail[-1].kind == "outcome" else None
    if ref is None and node is None:
        raise HTTPException(status_code=404)
    meta, body = _read(ref) if ref is not None else ({}, "")
    statement = str(meta.get("statement") or (node.title if node else outcome_id))
    _, sections = split_sections(body)
    key_points = next((s.body for s in sections if s.title == "Key points"), "")
    refs = meta.get("provenance") or []
    if not isinstance(refs, list):
        refs = []
    return _fragment(
        request, "_source.html",
        outcome_id=outcome_id,
        beside_note=beside == "note",
        statement=statement,
        key_points=render_markdown(key_points, resolve=state.resolve) if key_points.strip() else "",
        passages=_passages(state.root, [str(r) for r in refs]),
    )


# -- search ---------------------------------------------------------------------------


@router.get("/search", response_class=HTMLResponse)
def search(request: Request, q: str = "") -> HTMLResponse:
    state = _state(request)
    hits = catalogue.search(state.root, q)
    rows = [
        {"stem": hit.stem, "title": hit.title, "kind": hit.kind, "status": _status(state, hit.stem) if hit.kind == "outcome" else None}
        for hit in hits
    ]
    return _fragment(request, "_search.html", hits=rows, q=q)
