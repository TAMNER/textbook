"""The fenced `card` block: the single source of truth for spaced repetition.

A card lives inside a note as a fenced code block with language `card`.
Editing the note is the only way to fix a card, so the grammar is checked
here, in code, and a malformed block fails lint with its line number. The
compiler (a later command) assigns `id` on first compile and writes it back
into the block; that is the one case where tooling edits a note body.

    ```card
    type: basic
    id: <assigned by the compiler; leave out when writing a new card>
    Q: What does the front say?
    A: What the back says. A field may run over
       several lines; anything not starting a new field continues the last.
    ```

    ```card
    type: cloze
    Text: The {{c1::spring}} tide follows the {{c2::new and full}} moon.
    ```

    ```card
    type: essay
    Q: Discuss two reasons a foul stream costs more than a headwind.
    Marks: 4
    A: A model answer in prose.
    Rubric:
    - 2 | Names that the stream moves the water itself
    - 2 | Shows speed over ground falls by the full stream rate
    ```

An essay is a timed constructed response: its rubric points must sum to
its Marks, and it is left out of the Anki package and the quiz-bot feed.

Level and outcome are never written in the card. They are inherited from
the note, so a card can never disagree with the note it sits in.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

CARD_TYPES = ("basic", "cloze", "explain", "calc", "essay")
FIELDS = ("type", "id", "Q", "A", "Text", "Marks", "Rubric")
#: Fields only an essay card may carry.
_ESSAY_ONLY = ("Marks", "Rubric")
_MARKS = re.compile(r"^[0-9]+$")
_RUBRIC_LINE = re.compile(r"^- ([0-9]+) \| (.+)$")

_FENCE_OPEN = re.compile(r"^```\s*card\s*$")
_ANY_FENCE = re.compile(r"^```")
_FIELD = re.compile(r"^(?P<key>[A-Za-z]+):(?:\s+(?P<value>.*))?$")
_CLOZE = re.compile(r"\{\{c\d+::[^{}]+\}\}")
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")


class CardError(ValueError):
    """A card block that must not be compiled."""


@dataclass
class Card:
    type: str
    fields: dict[str, str]
    #: 1-based line of the opening fence within the text it was parsed from.
    line: int
    #: The `## ...` heading the block sits under, or None above any heading.
    section: str | None = None

    @property
    def id(self) -> str | None:
        return self.fields.get("id")


@dataclass
class CardBlock:
    """A raw block located in a note, before its grammar has been checked."""

    lines: list[str]
    line: int
    section: str | None = None
    problems: list[str] = field(default_factory=list)


def find_card_blocks(body: str) -> list[CardBlock]:
    """Locate every ```card fence, remembering the H2 section it sits under.

    A fence that is never closed is reported as a block with a problem rather
    than swallowed: a card the author forgot to close would otherwise eat the
    rest of the note silently.
    """
    blocks: list[CardBlock] = []
    section: str | None = None
    in_other_fence = False
    current: CardBlock | None = None
    for number, raw in enumerate(body.splitlines(), start=1):
        line = raw.rstrip()
        if current is not None:
            if _ANY_FENCE.match(line):
                blocks.append(current)
                current = None
            else:
                current.lines.append(raw)
            continue
        if in_other_fence:
            if _ANY_FENCE.match(line):
                in_other_fence = False
            continue
        if _FENCE_OPEN.match(line):
            current = CardBlock(lines=[], line=number, section=section)
        elif _ANY_FENCE.match(line):
            in_other_fence = True
        elif line.startswith("## "):
            section = line[3:].strip()
    if current is not None:
        current.problems.append("card block opened but never closed")
        blocks.append(current)
    return blocks


def parse_card(block: CardBlock) -> Card:
    """Check one block against the grammar. Raises CardError with the reason."""
    where = f"card at line {block.line}: "
    if block.problems:
        raise CardError(where + "; ".join(block.problems))

    fields: dict[str, str] = {}
    last: str | None = None
    for raw in block.lines:
        match = _FIELD.match(raw.strip()) if raw.strip() else None
        if match and match["key"] in FIELDS:
            key = match["key"]
            if key in fields:
                raise CardError(f"{where}field {key!r} given twice")
            fields[key] = (match["value"] or "").strip()
            last = key
        elif match and last is not None and raw[:1] not in (" ", "\t"):
            # `Answer:` at the start of a line is a typo for a field, not prose.
            # Indent a continuation line if it genuinely starts with `word:`.
            raise CardError(
                f"{where}unknown field {match['key']!r} (fields: {', '.join(FIELDS)})"
            )
        elif last is not None:
            fields[last] = (fields[last] + "\n" + raw.strip()).strip()
        elif raw.strip():
            raise CardError(f"{where}text before the first field: {raw.strip()!r}")

    kind = fields.get("type")
    if kind is None:
        raise CardError(f"{where}missing 'type' (one of {', '.join(CARD_TYPES)})")
    if kind not in CARD_TYPES:
        raise CardError(f"{where}unknown type {kind!r} (one of {', '.join(CARD_TYPES)})")

    card_id = fields.get("id")
    if card_id is not None and not _ID.match(card_id):
        raise CardError(f"{where}id {card_id!r} must be a single token of letters, digits, - or _")

    if kind == "essay":
        _check_essay(fields, where)
        return Card(type=kind, fields=fields, line=block.line, section=block.section)

    for name in _ESSAY_ONLY:
        if name in fields:
            raise CardError(f"{where}a {kind} card does not take {name!r}; only an essay does")
    if kind == "cloze":
        wanted, forbidden = ("Text",), ("Q", "A")
    else:
        wanted, forbidden = ("Q", "A"), ("Text",)
    for name in wanted:
        if not fields.get(name):
            raise CardError(f"{where}a {kind} card needs a non-empty {name!r}")
    for name in forbidden:
        if name in fields:
            raise CardError(f"{where}a {kind} card must not carry {name!r}")
    if kind == "cloze" and not _CLOZE.search(fields["Text"]):
        raise CardError(f"{where}a cloze card needs at least one {{{{c1::...}}}} deletion")

    return Card(type=kind, fields=fields, line=block.line, section=block.section)


def _check_essay(fields: dict[str, str], where: str) -> None:
    """An essay is a question, a model answer, a mark total and a rubric that adds up."""
    if "Text" in fields:
        raise CardError(f"{where}an essay card does not take 'Text'")
    for name in ("Q", "A", "Marks", "Rubric"):
        if not fields.get(name):
            raise CardError(f"{where}an essay card needs {name} (non-empty)")
    marks = fields["Marks"]
    if not _MARKS.match(marks) or int(marks) == 0:
        raise CardError(f"{where}Marks must be a positive whole number, not {marks!r}")
    try:
        rubric = parse_rubric(fields["Rubric"])
    except CardError as exc:
        raise CardError(where + str(exc)) from None
    total = sum(points for points, _ in rubric)
    if total != int(marks):
        raise CardError(f"{where}rubric sums to {total}, Marks says {marks}")


def parse_rubric(text: str) -> list[tuple[int, str]]:
    """An essay's rubric, one `(marks, point)` per `- <marks> | <point>` line.

    Raises CardError on a line of any other shape, a point worth nothing, or
    a rubric with no points at all.
    """
    rubric: list[tuple[int, str]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        match = _RUBRIC_LINE.match(line)
        if match is None:
            raise CardError(f"rubric line {line!r} must read '- <marks> | <point>'")
        marks = int(match[1])
        if marks == 0:
            raise CardError(f"rubric line {line!r} is worth 0 marks; every point must earn at least 1")
        rubric.append((marks, match[2].strip()))
    if not rubric:
        raise CardError("an essay card needs Rubric with at least one point")
    return rubric


def parse_cards(body: str) -> tuple[list[Card], list[str]]:
    """Every card in a body, plus the reasons for every block that failed.

    Collects rather than raises so one lint run names every bad card.
    """
    cards: list[Card] = []
    problems: list[str] = []
    for block in find_card_blocks(body):
        try:
            cards.append(parse_card(block))
        except CardError as exc:
            problems.append(str(exc))
    return cards, problems
