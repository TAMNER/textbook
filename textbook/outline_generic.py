"""The generic outline: any subject with a four-deep outcome tree.

    subject: Coastal navigation
    year: 2026
    labels: level=Course, topic=Section, unit=Lesson, outcome=Objective
    level 1: Day Skipper
    pathway: coastal
    topic NAV: Navigation
    unit 1: Tides
    - work out the height of tide at a given time from a tide table
    - explain why springs and neaps differ

Outcomes are lettered a, b, c in the order written. Ids follow the note
contract, `L{level}-{TOPIC}-{unit:02}{letter}`, so the two outcomes above are
L1-NAV-01a and L1-NAV-01b. Levels are single digits and topic codes two to
six letters, because that is what the contract's id regex admits.

A `pathway:` line after a level names the stream every following unit
belongs to, until the next `pathway:` or level line. A subject without
streams never writes one, and its units carry none.
"""

from __future__ import annotations

import re
import string

from textbook.outline import OutlineError, content_lines
from textbook.taxonomy import Labels, Level, Outcome, Taxonomy, Topic, Unit

_HEADER = re.compile(r"^(?P<key>subject|year|labels|pathway)\s*:\s*(?P<value>.*)$", re.IGNORECASE)
_LEVEL = re.compile(r"^level\s+(?P<number>\d)\s*:\s*(?P<title>\S.*)$", re.IGNORECASE)
_TOPIC = re.compile(r"^topic\s+(?P<code>[A-Za-z]{2,6})\s*:\s*(?P<title>\S.*)$", re.IGNORECASE)
_UNIT = re.compile(r"^unit\s+(?P<number>\d{1,2})\s*:\s*(?P<title>\S.*)$", re.IGNORECASE)
_OUTCOME = re.compile(r"^-\s+(?P<statement>\S.*)$")
_LABEL_PAIR = re.compile(r"^(?P<key>level|topic|unit|outcome)\s*=\s*(?P<value>\S.*)$")

_EXPECTED = (
    "subject:, year:, labels:, pathway:, level <digit>: <title>, "
    "topic <CODE>: <title>, unit <n>: <title>, or - <outcome statement>"
)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.strip().lower()).strip("-")


def parse(text: str) -> Taxonomy:  # noqa: C901 — one pass, one state machine
    subject: str | None = None
    year: int | None = None
    labels: dict[str, str] = {}
    levels: list[Level] = []
    topics: list[Topic] = []
    units: list[Unit] = []
    outcomes: list[Outcome] = []
    level: Level | None = None
    topic: Topic | None = None
    unit: Unit | None = None
    pathway: str | None = None

    for no, line in content_lines(text):
        if m := _HEADER.match(line):
            key, value = m["key"].lower(), m["value"].strip()
            if key == "subject":
                if not value:
                    raise OutlineError(no, "subject: needs a name")
                subject = value
            elif key == "year":
                if not re.fullmatch(r"\d{4}", value):
                    raise OutlineError(no, f"year must be four digits, got {value!r}")
                year = int(value)
            elif key == "labels":
                for pair in filter(None, (p.strip() for p in value.split(","))):
                    pm = _LABEL_PAIR.match(pair)
                    if not pm:
                        raise OutlineError(
                            no, f"label {pair!r} must be level=, topic=, unit= or outcome="
                        )
                    labels[pm["key"]] = pm["value"].strip()
            elif key == "pathway":
                if level is None:
                    raise OutlineError(no, "pathway before any level")
                if not value:
                    raise OutlineError(no, "pathway: needs a name")
                pathway = _slug(value)
                topic = unit = None
            continue

        if m := _LEVEL.match(line):
            number = int(m["number"])
            if any(lv.number == number for lv in levels):
                raise OutlineError(no, f"level {number} appears twice")
            level = Level(number=number, title=m["title"].strip(), year=year or 0)
            levels.append(level)
            topic = unit = None
            pathway = None
            continue

        if m := _TOPIC.match(line):
            if level is None:
                raise OutlineError(no, "topic before any level")
            code = m["code"].upper()
            if any(t.level == level.number and t.code == code for t in topics):
                raise OutlineError(no, f"topic {code} appears twice in level {level.number}")
            topic = Topic(code=code, level=level.number, title=m["title"].strip())
            topics.append(topic)
            unit = None
            continue

        if m := _UNIT.match(line):
            if topic is None or level is None:
                raise OutlineError(no, "unit before any topic")
            number = int(m["number"])
            unit_id = f"L{level.number}-{topic.code}-{number:02d}"
            if any(u.id == unit_id for u in units):
                raise OutlineError(no, f"unit {unit_id} appears twice")
            unit = Unit(
                id=unit_id, level=level.number, topic=topic.code, number=number,
                title=m["title"].strip(), pathway=pathway,
            )
            units.append(unit)
            continue

        if m := _OUTCOME.match(line):
            if unit is None:
                raise OutlineError(no, "outcome before any unit")
            if len(unit.outcomes) >= len(string.ascii_lowercase):
                raise OutlineError(no, f"unit {unit.id} has more than 26 outcomes")
            letter = string.ascii_lowercase[len(unit.outcomes)]
            outcome = Outcome(id=f"{unit.id}{letter}", unit=unit.id, statement=m["statement"])
            outcomes.append(outcome)
            unit.outcomes.append(outcome.id)
            continue

        raise OutlineError(no, f"cannot read {line!r}: expected {_EXPECTED}")

    if subject is None:
        raise OutlineError(1, "outline has no subject: line")
    if year is None:
        raise OutlineError(1, "outline has no year: line")
    if not outcomes:
        raise OutlineError(1, "outline holds no outcomes")
    empty = [u.id for u in units if not u.outcomes]
    if empty:
        raise OutlineError(1, f"unit(s) with no outcomes: {', '.join(empty)}")

    # As in the subject's own format: the year line may sit above or below
    # the first level line, so every level takes it once it is known.
    for lv in levels:
        lv.year = year

    taxonomy = Taxonomy(
        subject=subject, labels=Labels(**labels),
        levels=levels, topics=topics, units=units, outcomes=outcomes,
    )
    taxonomy.check()
    return taxonomy
