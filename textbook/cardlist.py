"""`textbook cards compile`: every card block in the vault, as one canonical list.

Cards live inline in notes and are the single source of truth. This stage
walks every note, assigns each block an id the first time it is seen and
writes that id back into the block (the one case where tooling edits a note
body), and emits `_build/cards.json`: one entry per card with id, outcome,
unit, level, type, front, back, tags, and note path, and for an essay card
its marks and rubric (None on every other type). Adapters — the Anki
package, the quiz-bot feed — consume only that list.

Ids are assigned once and never recomputed: `<note stem>-<nn>`, where nn is
the lowest ordinal not yet used in that note. Because the id is written into
the block, editing a card's answer keeps its id, and that id is what keeps
the owner's review history across re-exports. A malformed block, or an id
that appears twice, fails the whole compile with path and line; nothing is
written.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from textbook.cards import Card, find_card_blocks, parse_rubric
from textbook.layout import Vault
from textbook.lint import Problem
from textbook.notes import NoteError, parse_note

CARDS_JSON = Path("_build") / "cards.json"

_ID_ORDINAL = re.compile(r"-(\d+)$")


class CardListError(ValueError):
    """The compile could not complete. Nothing was written."""


@dataclass
class CardListReport:
    cards: list[dict] = field(default_factory=list)
    assigned: list[tuple[Path, str]] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)
    json_changed: bool = False

    @property
    def ok(self) -> bool:
        return not self.problems

    @property
    def changed(self) -> bool:
        return bool(self.assigned) or self.json_changed


def id_stem(note_stem: str) -> str:
    """A note's stem as a card-id prefix: letters, digits, `-` and `_` only."""
    return re.sub(r"[^A-Za-z0-9_-]+", "-", note_stem).strip("-") or "card"


def assign_ids(text: str, note_stem: str) -> tuple[str, list[str]]:
    """Write an `id:` line into every card block that lacks one.

    Returns the new text and the ids assigned, in block order. Blocks are
    edited bottom-up so earlier line numbers stay valid. The id line goes
    directly after `type:` when the block has one, else first in the block.
    """
    blocks = find_card_blocks(text)
    stem = id_stem(note_stem)
    used: set[int] = set()
    for block in blocks:
        for raw in block.lines:
            m = re.match(r"^id:\s*(\S+)\s*$", raw.strip())
            if m and m.group(1).startswith(stem + "-"):
                ordinal = _ID_ORDINAL.search(m.group(1))
                if ordinal:
                    used.add(int(ordinal.group(1)))
    lines = text.splitlines(keepends=True)
    assigned: list[str] = []
    pending: list[tuple[int, str]] = []
    for block in blocks:
        if any(re.match(r"^id:", raw.strip()) for raw in block.lines):
            continue
        n = 1
        while n in used:
            n += 1
        used.add(n)
        card_id = f"{stem}-{n:02d}"
        assigned.append(card_id)
        # block.line is the 1-based line of the fence; block.lines follow it.
        insert_at = block.line  # 0-based index of the first line inside the block
        for offset, raw in enumerate(block.lines):
            if re.match(r"^type:", raw.strip()):
                insert_at = block.line + offset + 1
                break
        pending.append((insert_at, f"id: {card_id}\n"))
    for insert_at, line in sorted(pending, reverse=True):
        lines.insert(insert_at, line)
    return "".join(lines), assigned


def _latex_of(text: str) -> str | None:
    from textbook.formulas import find

    latex = [f.latex for f in find(text)]
    return "\n".join(latex) if latex else None


def _entry(card: Card, note_type: str, meta, rel_path: str) -> dict:
    if card.type == "cloze":
        front, back = card.fields["Text"], ""
    else:
        front, back = card.fields["Q"], card.fields["A"]
    marks: int | None = None
    rubric: list[dict] | None = None
    if card.type == "essay":
        marks = int(card.fields["Marks"])
        rubric = [{"marks": m, "point": point} for m, point in parse_rubric(card.fields["Rubric"])]
    if note_type == "outcome":
        level = meta.level
        levels = [meta.level]
        outcome = meta.id
        unit = meta.id[:-1]
        concept = None
        tags = {f"L{meta.level}", unit, outcome, f"type-{card.type}"}
        if meta.pathway:
            tags.add(meta.pathway)
    else:
        level = None
        levels = sorted(meta.levels)
        outcome = unit = None
        concept = Path(rel_path).stem
        tags = {f"L{n}" for n in levels} | {"concept", id_stem(concept), f"type-{card.type}"}
    return {
        "id": card.id,
        "outcome": outcome,
        "unit": unit,
        "concept": concept,
        "level": level,
        "levels": levels,
        "type": card.type,
        "front": front,
        "back": back,
        "front_latex": _latex_of(front),
        "back_latex": _latex_of(back),
        "tags": sorted(tags),
        "note": rel_path,
        "line": card.line,
        "marks": marks,
        "rubric": rubric,
    }


def compile_cards(root: Path, *, write: bool = True) -> CardListReport:
    """Assign ids, then emit the list. Two passes on purpose: the first
    refuses anything malformed before a single file is touched."""
    vault = Vault(root)
    report = CardListReport()
    notes: list[tuple[str, Path, str]] = []
    for note_type, path in vault.iter_notes():
        text = path.read_text(encoding="utf-8")
        try:
            note = parse_note(text)
        except NoteError as exc:
            report.problems.append(Problem(path, str(exc)))
            continue
        if note.type != note_type or note.type not in ("outcome", "concept") or not note.cards:
            continue
        notes.append((note.type, path, text))
    if report.problems:
        return report

    entries: list[dict] = []
    seen: dict[str, Path] = {}
    pending: list[tuple[Path, str]] = []  # every write, held until every check has passed
    for note_type, path, text in notes:
        new_text, assigned = assign_ids(text, path.stem)
        rel = path.relative_to(root).as_posix()  # content: every adapter reads it
        if assigned:
            pending.append((path, new_text))
            report.assigned.extend((path, card_id) for card_id in assigned)
        note = parse_note(new_text) if assigned else parse_note(text)
        for card in note.cards:
            if card.id in seen:
                report.problems.append(Problem(path, f"card at line {card.line}: id {card.id!r} is already used in {seen[card.id].relative_to(root).as_posix()}"))
                continue
            seen[card.id] = path
            entries.append(_entry(card, note.type, note.meta, rel))
    if report.problems:
        report.assigned.clear()
        return report
    if write:
        for path, new_text in pending:
            path.write_text(new_text, encoding="utf-8")

    entries.sort(key=lambda e: (e["note"], e["line"]))
    report.cards = entries
    if write:
        report.json_changed = write_cards_json(root, entries)
    return report


def dumps_cards(cards: list[dict]) -> str:
    return json.dumps(cards, indent=2, ensure_ascii=False, sort_keys=True) + "\n"


def write_cards_json(root: Path, cards: list[dict]) -> bool:
    path = root / CARDS_JSON
    path.parent.mkdir(parents=True, exist_ok=True)
    text = dumps_cards(cards)
    if path.is_file() and path.read_text(encoding="utf-8") == text:
        return False
    path.write_text(text, encoding="utf-8")
    return True


def read_cards_json(root: Path) -> list[dict]:
    path = root / CARDS_JSON
    if not path.is_file():
        raise CardListError(f"{CARDS_JSON.as_posix()} does not exist; run `textbook cards compile` first")
    return json.loads(path.read_text(encoding="utf-8"))
