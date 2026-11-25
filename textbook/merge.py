"""Reconcile a compiled outcome draft with the note already in the wiki.

Compile hands over a whole outcome note: the model has read every tagged
chunk from every ingested source, the existing note, and the outcome's
statement, and written the sections in the wiki's own words. What the
model cannot be trusted with is the bookkeeping, and that is what lives
here, in code:

- The identity fields (id, level, unit, statement, year, pathway) are the
  taxonomy's and the existing note's; a draft that changes one is refused.
- `sources` is the union of what the note already listed and what this
  compile read. A second source grows the note; it never overwrites it.
- A Discrepancies section may exist only when two or more sources have
  been merged, and it may not be blank. One source cannot disagree with
  itself, and an empty section would tell the reader nothing.
- Existing cards survive when the draft brings none: card ids are the key
  to the owner's review history and are assigned by a later compiler.
- Any change to the body puts the note back to `draft`; only an unchanged
  note keeps the `reviewed` the owner gave it.

Writing goes through the write gate, so the five-link cap and the note
contract are enforced before anything lands on disk, and an unchanged
result is not rewritten: re-running a merge on unchanged input changes
nothing.
"""

from __future__ import annotations

from pathlib import Path
from typing import Sequence

import frontmatter

from textbook.cards import CardError, find_card_blocks, parse_card
from textbook.layout import TYPED_DIRS
from textbook.navigation import SECTION as NAVIGATION, drop_footer, with_footer
from textbook.notes import Note, NoteError, OutcomeMeta, parse_note
from textbook.write import (
    WriteRefused, get_section, render_frontmatter, set_section, split_frontmatter, write_note,
)

IDENTITY = ("id", "level", "unit", "statement", "year", "pathway")


class MergeRefused(ValueError):
    """A draft that must not become the note. Nothing was written."""


def _ordered_union(*lists: Sequence[str]) -> list[str]:
    seen: list[str] = []
    for items in lists:
        for item in items:
            if item not in seen:
                seen.append(item)
    return seen


def _same(a: object, b: object) -> bool:
    if isinstance(a, str) and isinstance(b, str):
        return " ".join(a.split()) == " ".join(b.split())
    return a == b


def _outcome(text: str, what: str) -> Note:
    try:
        note = parse_note(text)
    except NoteError as exc:
        raise MergeRefused(f"{what}: {exc}") from exc
    if not isinstance(note.meta, OutcomeMeta):
        raise MergeRefused(f"{what}: not an outcome note (type {note.type!r})")
    return note


def reconcile_outcome(existing: str | None, draft: str, *, sources: Sequence[str]) -> str:
    """The note text that should be on disk after merging `draft` into
    `existing` (None for a first compile). Raises MergeRefused."""
    new = _outcome(draft, "draft")
    old = _outcome(existing, "existing note") if existing is not None else None
    meta: OutcomeMeta = new.meta  # type: ignore[assignment]

    if old is not None:
        for name in IDENTITY:
            if not _same(getattr(old.meta, name), getattr(meta, name)):
                raise MergeRefused(
                    f"draft changes {name} from {getattr(old.meta, name)!r} to {getattr(meta, name)!r}; "
                    "identity fields belong to the taxonomy, not the compile"
                )

    merged_sources = _ordered_union(old.meta.sources if old else [], meta.sources, list(sources))
    if not merged_sources:
        raise MergeRefused("no sources: a compiled note must say what it was compiled from")

    _, body = split_frontmatter(draft)
    discrepancies = get_section(body, "Discrepancies")
    if discrepancies is not None:
        if len(merged_sources) < 2:
            raise MergeRefused(
                "a Discrepancies section needs two sources to disagree; "
                f"this note has one ({merged_sources[0]})"
            )
        if not discrepancies.strip():
            raise MergeRefused("Discrepancies section is blank; drop it when the sources agree")

    if old is not None and old.cards:
        old_cards = get_section(split_frontmatter(existing)[1], "Cards") or ""
        if not new.cards:
            body = set_section(body, "Cards", old_cards)
        else:
            # The draft's cards carry no ids (the prompt forbids inventing
            # them); the ids on disk are the owner's review history, so each
            # is carried onto the draft card that says the same thing, or,
            # failing that, the one in the same position.
            body = set_section(body, "Cards", carry_card_ids(old_cards, get_section(body, "Cards") or ""))

    old_body = split_frontmatter(existing)[1] if existing is not None else None
    # The Navigation footer is generated, not compiled: the draft never
    # carries one, so the note keeps the one on disk until `textbook index`
    # refreshes it, and it plays no part in deciding whether the text moved.
    body = drop_footer(body)
    footer = get_section(old_body, NAVIGATION) if old_body is not None else None
    if footer is not None:
        body = split_frontmatter(with_footer(body, footer))[1]
    if (
        old is not None and old.meta.status == "reviewed" and old_body is not None
        and drop_footer(old_body).strip() == drop_footer(body).strip()
    ):
        status = "reviewed"
    else:
        status = "draft"

    known = [
        ("type", "outcome"),
        ("id", meta.id),
        ("level", meta.level),
        ("pathway", meta.pathway),
        ("unit", meta.unit),
        ("statement", " ".join(meta.statement.split())),
        ("year", meta.year),
        ("sources", merged_sources),
        ("status", status),
        ("aliases", _ordered_union(old.meta.aliases if old else [], meta.aliases)),
        ("provenance", list(meta.provenance)),
        ("compiled", meta.compiled),
    ]
    # A key the contract does not know (one the owner added) is carried, not dropped.
    named = {k for k, _ in known}
    extras = [(k, v) for k, v in frontmatter.loads(draft).metadata.items() if k not in named]
    head = render_frontmatter(known + extras)
    text = head + "\n" + body.lstrip("\n")
    _outcome(text, "merged note")  # the draft may be valid only as `empty`; check the result as `draft`
    return text


def _card_key(block) -> tuple | None:
    try:
        card = parse_card(block)
    except CardError:
        return None
    fields = {k: " ".join(v.split()) for k, v in card.fields.items() if k != "id"}
    return (card.type, tuple(sorted(fields.items())))


def _block_id(block) -> str | None:
    for raw in block.lines:
        if raw.strip().startswith("id:"):
            return raw.strip()[3:].strip() or None
    return None


def carry_card_ids(old_section: str, new_section: str) -> str:
    """Give the id-less cards in `new_section` the ids of `old_section`'s
    cards: by identical content first, then by position among what is left.
    A card that keeps its id keeps the owner's review history."""
    old_blocks = [b for b in find_card_blocks(old_section) if _block_id(b)]
    used: set[str] = set()
    by_key: dict[tuple, list[str]] = {}
    for block in old_blocks:
        key = _card_key(block)
        if key is not None:
            by_key.setdefault(key, []).append(_block_id(block))
    new_blocks = find_card_blocks(new_section)
    inserts: list[tuple[int, str]] = []
    unmatched: list = []
    for block in new_blocks:
        if _block_id(block):
            used.add(_block_id(block))
            continue
        key = _card_key(block)
        candidates = [i for i in by_key.get(key, []) if i not in used] if key is not None else []
        if candidates:
            used.add(candidates[0])
            inserts.append((block.line, candidates[0]))
        else:
            unmatched.append(block)
    leftover = [i for i in (_block_id(b) for b in old_blocks) if i not in used]
    for block, card_id in zip(unmatched, leftover):
        used.add(card_id)
        inserts.append((block.line, card_id))
    if not inserts:
        return new_section
    lines = new_section.splitlines()
    for fence_line, card_id in sorted(inserts, reverse=True):
        # fence_line is the 1-based line of the opening fence; put the id after `type:` when present.
        at = fence_line
        for offset in range(fence_line, min(fence_line + 3, len(lines))):
            if lines[offset].strip().startswith("type:"):
                at = offset + 1
                break
        lines.insert(at, f"id: {card_id}")
    return "\n".join(lines) + ("\n" if new_section.endswith("\n") else "")


def write_outcome(root: Path, outcome_id: str, draft: str, *, sources: Sequence[str]) -> bool:
    """Merge `draft` into `outcomes/<id>.md` and write through the gate.
    Returns whether the file changed."""
    path = root / TYPED_DIRS["outcome"] / f"{outcome_id}.md"
    existing = path.read_text(encoding="utf-8") if path.is_file() else None
    text = reconcile_outcome(existing, draft, sources=sources)
    ident = parse_note(text).meta.id  # type: ignore[union-attr]
    if ident != outcome_id:
        raise MergeRefused(f"draft is for {ident}, not {outcome_id}")
    try:
        return write_note(path, text, root=root)
    except WriteRefused as exc:
        raise MergeRefused(str(exc)) from exc
