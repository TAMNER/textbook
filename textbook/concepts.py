"""Concept notes: one per idea across every level, found before created.

A concept note is named by its human-readable title, so the risk is not a
wrong id but a near-duplicate: "Rebalancing" today, "rebalancing rules"
tomorrow, "Rebalance" next week, three notes where there should be one page
with a section per level. So the rule is grep before create. `find_concept`
matches a title against every concept's filename and aliases, ignoring
case, spacing, and punctuation, and `ensure_concept` appends to what it
finds rather than forking.

Appending is the only edit made to an existing concept note: a new
`## Level N` section slots into level order, or a paragraph joins the level
section that is already there. Nothing is reworded or removed; the note
grows the way a person's understanding of the idea does.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import frontmatter

from textbook.layout import TYPED_DIRS, Vault
from textbook.notes import NoteError, parse_note, split_sections
from textbook.write import (
    WriteRefused, get_section, insert_section_before, render_frontmatter, set_section,
    split_frontmatter, write_note,
)

_LEVEL = re.compile(r"^Level (\d)$")


class ConceptError(ValueError):
    pass


@dataclass(frozen=True)
class ConceptResult:
    path: Path
    #: The note's title as it must be linked: its filename stem.
    title: str
    created: bool
    changed: bool


def normalise(title: str) -> str:
    """The key two spellings of one concept share."""
    text = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text.lower()).split())


def concepts_dir(root: Path) -> Path:
    return root / TYPED_DIRS["concept"]


def find_concept(root: Path, title: str) -> Path | None:
    """The existing note for `title`, by filename or alias. Filename matches
    win over alias matches; among aliases, the first note in sorted order."""
    wanted = normalise(title)
    if not wanted:
        return None
    by_alias: Path | None = None
    # The same recursive walk lint and the index use, so a concept in a
    # subfolder is found here too and never counted dangling by one and
    # present by the other.
    for note_type, path in Vault(root).iter_notes():
        if note_type != "concept":
            continue
        if normalise(path.stem) == wanted:
            return path
        if by_alias is None:
            try:
                note = parse_note(path.read_text(encoding="utf-8"))
            except NoteError:
                continue
            if any(normalise(a) == wanted for a in getattr(note.meta, "aliases", [])):
                by_alias = path
    return by_alias


def _safe_title(title: str) -> str:
    cleaned = " ".join(title.replace("/", " ").replace("\\", " ").split()).strip(". ")
    if not cleaned or cleaned.startswith("."):
        raise ConceptError(f"{title!r} is not a usable concept title")
    return cleaned


def _head_with_levels(note_text: str, levels: list[int]) -> str:
    """The note's frontmatter re-rendered with `levels` updated. Goes through
    the YAML parser and the one renderer, so block-style lists, quoting, and
    any key the owner added all survive."""
    meta = dict(frontmatter.loads(note_text).metadata)
    meta["levels"] = sorted(set(levels))
    order = ["type", "levels", "aliases"]
    pairs = [(k, meta[k]) for k in order if k in meta] + [(k, v) for k, v in meta.items() if k not in order]
    return render_frontmatter(pairs)


_H2 = re.compile(r"^##(?=\s)", re.MULTILINE)
_LEADING_LEVEL_HEADING = re.compile(r"\A\s*##\s+Level\s+\d+\s*\n")


def _section_text(text: str) -> str:
    """Proposal text made safe to put inside a `## Level N` section. The model
    sometimes writes the section's own heading into the block, and pasted in
    as it stands that heading doubles the section and the write gate refuses
    the proposal. A leading level heading is dropped; any other second-level
    heading is demoted to third, so it stays in the text but cannot open a
    section of its own."""
    return _H2.sub("###", _LEADING_LEVEL_HEADING.sub("", text, count=1)).strip()


def new_concept(title: str, level: int, text: str, aliases: list[str] | None = None) -> str:
    head = render_frontmatter([("type", "concept"), ("levels", [level]), ("aliases", list(aliases or []))])
    return f"{head}\n## Level {level}\n\n{_section_text(text)}\n\n## Links\n"


def ensure_concept(
    root: Path, title: str, level: int, text: str, *, aliases: list[str] | None = None,
) -> ConceptResult:
    """Create the concept note for `title`, or append `text` to its Level
    section. Idempotent: text already present under that level is not added
    again, and an unchanged note is not rewritten."""
    if not _section_text(text):
        raise ConceptError("a concept section needs text")
    existing = find_concept(root, title)
    if existing is None:
        path = concepts_dir(root) / f"{_safe_title(title)}.md"
        try:
            write_note(path, new_concept(_safe_title(title), level, text, aliases), root=root)
        except WriteRefused as exc:
            raise ConceptError(str(exc)) from exc
        return ConceptResult(path=path, title=path.stem, created=True, changed=True)

    note_text = existing.read_text(encoding="utf-8")
    head, body = split_frontmatter(note_text)
    section_title = f"Level {level}"
    current = get_section(body, section_title)
    paragraph = _section_text(text)
    if current is None:
        # Slot the new level in order: before the first higher level, else
        # before Links, else before Cards, else at the end. Links and Cards
        # are optional in a concept note, so neither is assumed to exist.
        titles = [s.title for s in split_sections(body)[1]]
        before = next((t for t in titles if (m := _LEVEL.match(t)) and int(m[1]) > level), None)
        if before is None:
            before = next((t for t in ("Links", "Cards") if t in titles), None)
        if before is None:
            body = body.rstrip("\n") + f"\n\n## {section_title}\n\n{paragraph}\n"
        else:
            body = insert_section_before(body, before, section_title, paragraph)
        try:
            current_levels = list(parse_note(note_text).meta.levels)
        except NoteError as exc:
            raise ConceptError(f"{existing.name}: {exc}") from exc
        head = _head_with_levels(note_text, [*current_levels, level])
    elif normalise(paragraph) in normalise(current):
        return ConceptResult(path=existing, title=existing.stem, created=False, changed=False)
    else:
        body = set_section(body, section_title, f"{current}\n\n{paragraph}" if current else paragraph)
    try:
        changed = write_note(existing, head + body, root=root)
    except WriteRefused as exc:
        raise ConceptError(str(exc)) from exc
    return ConceptResult(path=existing, title=existing.stem, created=False, changed=changed)


# --- proposals from a compile reply ------------------------------------------------

_CONCEPT_BLOCK = re.compile(r"```concept[ \t]*\n(.*?)```", re.DOTALL)
_FIELD = re.compile(r"^(title|level):\s*(.*)$")


@dataclass(frozen=True)
class ConceptProposal:
    title: str
    level: int
    text: str


def extract_concepts(reply: str, default_level: int) -> list[ConceptProposal]:
    """Concept notes a compile reply proposes, as fenced ```concept blocks:

        ```concept
        title: Rebalancing
        level: 3
        Moving money between holdings to restore the planned split.
        ```

    `level` defaults to the unit's. A block with no title or no text is
    ignored; the note it would have made is not worth guessing at.
    """
    proposals: list[ConceptProposal] = []
    for block in _CONCEPT_BLOCK.findall(reply or ""):
        title, level, body = "", default_level, []
        for line in block.splitlines():
            match = _FIELD.match(line.strip()) if not body else None
            if match and match[1] == "title":
                title = match[2].strip()
            elif match and match[1] == "level":
                try:
                    level = int(match[2].strip())
                except ValueError:
                    pass
            elif line.strip() or body:
                body.append(line)
        text = "\n".join(body).strip()
        if title and text:
            proposals.append(ConceptProposal(title, level, text))
    return proposals
