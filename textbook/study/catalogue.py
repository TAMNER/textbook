"""The curriculum as the study app walks it: the tree, coverage, and search.

The generated index files are written for a reader descending by reasoning;
the app needs the same tree as data, with each outcome's status, note path
and cards attached, so the curriculum tree, the Home coverage table and the
practice queues all count from one structure. Titles and order come from the
taxonomy and status from note frontmatter, as in `textbook.index`, so the app and
the catalogue never disagree about what a node is called or where it sits.

Nothing here writes: cards are compiled in memory (`write=False`), so the
list is always current and the vault is left as it was found.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import frontmatter

from textbook.cardlist import compile_cards
from textbook.layout import TYPED_DIRS, PROSE_FILES
from textbook.notes import STATUSES
from textbook.taxonomy import Labels, Taxonomy, read_taxonomy

NodeKind = Literal["level", "topic", "unit", "outcome"]


class CatalogueError(ValueError):
    """The tree asked for cannot be built."""


@dataclass
class Node:
    id: str
    kind: NodeKind
    title: str
    children: list[Node] = field(default_factory=list)
    #: Outcome nodes only. An outcome with no note file is `empty`.
    status: str | None = None
    #: Outcome nodes only: the note's path relative to the vault root, POSIX
    #: separators, exactly as `cards.json` writes its `note` key.
    note: str | None = None
    #: Outcome nodes only, in file order.
    card_ids: list[str] = field(default_factory=list)


@dataclass
class Coverage:
    notes_reviewed: int
    notes_total: int
    cards_seen: int
    cards_total: int
    answers: int
    correct: int

    @property
    def accuracy(self) -> float | None:
        return None if self.answers == 0 else self.correct / self.answers


@dataclass
class Hit:
    stem: str
    title: str
    kind: str


# -- reading ------------------------------------------------------------------


def _taxonomy(root: Path) -> Taxonomy:
    taxonomy = read_taxonomy(root)
    if taxonomy is None:
        raise CatalogueError("no taxonomy is loaded; run `textbook taxonomy load` first")
    return taxonomy


def _notes_of(root: Path, note_type: str) -> dict[str, tuple[str, dict]]:
    """Every note of a type, keyed by file stem: its vault-relative POSIX
    path and its frontmatter. Unparseable notes are skipped; lint names them."""
    found: dict[str, tuple[str, dict]] = {}
    directory = root / TYPED_DIRS[note_type]
    if not directory.is_dir():
        return found
    for path in sorted(directory.rglob("*.md")):
        if path.name in PROSE_FILES:
            continue
        try:
            meta = dict(frontmatter.load(path).metadata)
        except Exception:
            continue
        if meta.get("type") == note_type:
            found[path.stem] = (path.relative_to(root).as_posix(), meta)
    return found


def load_cards(root: Path) -> list[dict]:
    """Every card in the vault, compiled now and never written back."""
    return compile_cards(root, write=False).cards


def labels(root: Path) -> Labels:
    """The taxonomy's own words for level, topic, unit and outcome; the
    generic words when no taxonomy is loaded."""
    taxonomy = read_taxonomy(root)
    return Labels() if taxonomy is None else taxonomy.labels


def levels(root: Path) -> list[tuple[int, str]]:
    """Number and title of each level, lowest first."""
    taxonomy = read_taxonomy(root)
    if taxonomy is None:
        return []
    return [(lv.number, lv.title) for lv in sorted(taxonomy.levels, key=lambda lv: lv.number)]


# -- the tree -----------------------------------------------------------------


def build_tree(root: Path, level: int, cards: list[dict]) -> Node:
    """One level as a tree, in catalogue order: topics as the taxonomy lists
    them, units by number, outcomes as their unit lists them."""
    taxonomy = _taxonomy(root)
    lv = taxonomy.level(level)
    if lv is None:
        raise CatalogueError(f"level {level} is not in the taxonomy")
    outcomes = _notes_of(root, "outcome")
    units = _notes_of(root, "unit")
    by_note: dict[str, list[str]] = {}
    for card in cards:  # cards.json is sorted by note, then line: file order
        by_note.setdefault(card["note"], []).append(card["id"])

    tree = Node(id=f"L{level}", kind="level", title=lv.title)
    for topic in taxonomy.topics_in(level):
        topic_node = Node(id=f"L{level}-{topic.code}", kind="topic", title=topic.title)
        for unit in sorted(taxonomy.units_in(level, topic.code), key=lambda u: u.number):
            unit_meta = units.get(unit.id, ("", {}))[1]
            unit_node = Node(id=unit.id, kind="unit", title=unit_meta.get("title") or unit.title)
            for oid in unit.outcomes:
                unit_node.children.append(_outcome_node(taxonomy, oid, outcomes.get(oid), by_note))
            topic_node.children.append(unit_node)
        tree.children.append(topic_node)
    return tree


def _outcome_node(
    taxonomy: Taxonomy, oid: str, found: tuple[str, dict] | None, by_note: dict[str, list[str]],
) -> Node:
    outcome = taxonomy.outcome(oid)
    statement = outcome.statement if outcome else oid
    if found is None:
        return Node(id=oid, kind="outcome", title=statement, status="empty")
    note, meta = found
    status = meta.get("status")
    return Node(
        id=oid, kind="outcome", title=meta.get("statement") or statement,
        status=status if status in STATUSES else "empty",
        note=note, card_ids=list(by_note.get(note, [])),
    )


def find(node: Node, node_id: str) -> Node | None:
    if node.id == node_id:
        return node
    for child in node.children:
        hit = find(child, node_id)
        if hit is not None:
            return hit
    return None


def outcomes_under(node: Node) -> list[Node]:
    if node.kind == "outcome":
        return [node]
    return [o for child in node.children for o in outcomes_under(child)]


def cards_under(node: Node) -> list[str]:
    return [card_id for o in outcomes_under(node) for card_id in o.card_ids]


def approved_notes(tree: Node, new_cards_from: str = "reviewed") -> set[str]:
    """The notes whose cards may be introduced: those the owner has reviewed,
    or every note in the tree when new cards are drawn from all of them."""
    return {o.note for o in outcomes_under(tree) if o.note and (new_cards_from == "all" or o.status == "reviewed")}


# -- coverage -----------------------------------------------------------------


def coverage(node: Node, answered: Mapping[str, tuple[int, int]]) -> Coverage:
    """Counts for one node. `answered` maps a card id to (answers, correct);
    ids not under the node — including cards that no longer exist — are
    ignored."""
    outcomes = outcomes_under(node)
    card_ids = cards_under(node)
    seen = answers = correct = 0
    for card_id in card_ids:
        n, ok = answered.get(card_id, (0, 0))
        if n > 0:
            seen += 1
        answers += n
        correct += ok
    return Coverage(
        notes_reviewed=sum(1 for o in outcomes if o.status == "reviewed"),
        notes_total=len(outcomes),
        cards_seen=seen,
        cards_total=len(card_ids),
        answers=answers,
        correct=correct,
    )


# -- search -------------------------------------------------------------------

_ID, _ALIAS, _STATEMENT = 0, 1, 2


def search(root: Path, query: str, limit: int = 20) -> list[Hit]:
    """Case-insensitive substring match over outcome ids and statements,
    concept and filed-answer filenames, filed answers' questions, and every
    note's aliases. Id and filename matches come
    first, then aliases, then statements; ties keep catalogue order."""
    needle = query.strip().casefold()
    if not needle:
        return []
    taxonomy = read_taxonomy(root)
    best: dict[str, tuple[int, int, Hit]] = {}  # stem -> (rank, order, hit)

    def offer(rank: int, hit: Hit) -> None:
        current = best.get(hit.stem)
        if current is None:
            best[hit.stem] = (rank, len(best), hit)
        elif rank < current[0]:
            best[hit.stem] = (rank, current[1], hit)

    def aliases_of(meta: dict) -> list[str]:
        value = meta.get("aliases") or []
        return [str(a) for a in value] if isinstance(value, list) else [str(value)]

    outcome_notes = _notes_of(root, "outcome")
    taxonomy_outcomes = taxonomy.outcomes if taxonomy else []
    for o in taxonomy_outcomes:
        meta = outcome_notes.get(o.id, ("", {}))[1]
        statement = meta.get("statement") or o.statement
        hit = Hit(stem=o.id, title=statement, kind="outcome")
        if needle in o.id.casefold():
            offer(_ID, hit)
        if any(needle in a.casefold() for a in aliases_of(meta)):
            offer(_ALIAS, hit)
        if needle in statement.casefold():
            offer(_STATEMENT, hit)
    known = {o.id for o in taxonomy_outcomes}
    for stem, (_, meta) in outcome_notes.items():
        if stem not in known and any(needle in a.casefold() for a in aliases_of(meta)):
            offer(_ALIAS, Hit(stem=stem, title=meta.get("statement") or stem, kind="outcome"))

    for stem, (_, meta) in _notes_of(root, "concept").items():
        hit = Hit(stem=stem, title=stem, kind="concept")
        if needle in stem.casefold():
            offer(_ID, hit)
        if any(needle in a.casefold() for a in aliases_of(meta)):
            offer(_ALIAS, hit)

    for stem, (_, meta) in _notes_of(root, "unit").items():
        if any(needle in a.casefold() for a in aliases_of(meta)):
            unit = taxonomy.unit(stem) if taxonomy else None
            title = meta.get("title") or (unit.title if unit else stem)
            offer(_ALIAS, Hit(stem=stem, title=str(title), kind="unit"))

    # Filed answers last, by their filename, aliases and question.
    for stem, (_, meta) in _notes_of(root, "query").items():
        question = " ".join(str(meta.get("question") or "").split())
        hit = Hit(stem=stem, title=question or stem, kind="query")
        if needle in stem.casefold():
            offer(_ID, hit)
        if any(needle in a.casefold() for a in aliases_of(meta)):
            offer(_ALIAS, hit)
        if needle in question.casefold():
            offer(_STATEMENT, hit)

    ranked = sorted(best.values(), key=lambda entry: (entry[0], entry[1]))
    return [hit for _, _, hit in ranked[:limit]]
