"""The outcome tree: the schema every tag is checked against.

The tooling knows four levels of hierarchy — level, topic, unit, outcome — and
nothing else. What those are *called* is content: a loaded taxonomy carries
its own display labels, so one subject can show "Learning module" and another
"Lesson" while the code speaks only of units and outcomes. Renaming a note
type is the one refactor a never-rename vault cannot do cheaply, which is why
the subject's words are kept out of here (spec: Subject-agnostic core).

The taxonomy is loaded, never bundled. It lives at `_meta/taxonomy.json`, and
the outline it came from is the owner's licensed content, not the tooling's.
Ids follow the contract in notes.py: `L{level}-{TOPIC}-{unit:02}{letter}`.
"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, field_validator

TAXONOMY_PATH = Path("_meta") / "taxonomy.json"


class TaxonomyError(ValueError):
    """A taxonomy that must not be written."""


class Labels(BaseModel):
    """What each rung of the hierarchy is called in the index and in reports.

    These defaults are the tooling's generic words; every loader overrides
    them with the subject's own.
    """

    level: str = "Level"
    topic: str = "Topic"
    unit: str = "Unit"
    outcome: str = "Outcome"


class Level(BaseModel):
    number: int
    title: str
    #: The curriculum year this level's outline was read from. Level-scoped,
    #: not vault-scoped: one vault holds a level per book the owner bought,
    #: and two books bought two years apart are two vintages. Every outcome
    #: note records its own level's year, which is the vintage of the book it
    #: was compiled from.
    year: int


class Topic(BaseModel):
    code: str
    level: int
    title: str


class Unit(BaseModel):
    id: str
    level: int
    topic: str
    number: int
    title: str
    outcomes: list[str] = []
    #: The stream within a level this unit belongs to, when the subject has
    #: streams at all. None means common to every stream. The outcome
    #: contract carries the same value under the same name.
    pathway: str | None = None


class Outcome(BaseModel):
    id: str
    unit: str
    statement: str

    @field_validator("statement")
    @classmethod
    def _statement_not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("statement must not be blank")
        return " ".join(v.split())


class Taxonomy(BaseModel):
    subject: str
    labels: Labels = Labels()
    levels: list[Level] = []
    topics: list[Topic] = []
    units: list[Unit] = []
    outcomes: list[Outcome] = []

    # -- lookups --------------------------------------------------------

    def outcome_ids(self) -> set[str]:
        return {o.id for o in self.outcomes}

    def unit_ids(self) -> set[str]:
        return {u.id for u in self.units}

    def outcome(self, outcome_id: str) -> Outcome | None:
        return next((o for o in self.outcomes if o.id == outcome_id), None)

    def unit(self, unit_id: str) -> Unit | None:
        return next((u for u in self.units if u.id == unit_id), None)

    def topic(self, level: int, code: str) -> Topic | None:
        return next((t for t in self.topics if t.level == level and t.code == code), None)

    def level(self, number: int) -> Level | None:
        return next((lv for lv in self.levels if lv.number == number), None)

    def year_of(self, level: int) -> int | None:
        lv = self.level(level)
        return None if lv is None else lv.year

    def topics_in(self, level: int) -> list[Topic]:
        return [t for t in self.topics if t.level == level]

    def units_in(self, level: int, topic: str) -> list[Unit]:
        return [u for u in self.units if u.level == level and u.topic == topic]

    # -- integrity ------------------------------------------------------

    def check(self) -> None:
        """Raise TaxonomyError on a tree that does not hang together."""
        seen: set[str] = set()
        for o in self.outcomes:
            if o.id in seen:
                raise TaxonomyError(f"duplicate outcome id {o.id}")
            seen.add(o.id)
            if self.unit(o.unit) is None:
                raise TaxonomyError(f"outcome {o.id} belongs to unknown unit {o.unit}")
        unit_ids: set[str] = set()
        for u in self.units:
            if u.id in unit_ids:
                raise TaxonomyError(f"duplicate unit id {u.id}")
            unit_ids.add(u.id)
            if self.topic(u.level, u.topic) is None:
                raise TaxonomyError(f"unit {u.id} belongs to unknown topic L{u.level}/{u.topic}")
            for oid in u.outcomes:
                o = self.outcome(oid)
                if o is None or o.unit != u.id:
                    raise TaxonomyError(f"unit {u.id} lists outcome {oid}, which is not its own")
        for t in self.topics:
            if self.level(t.level) is None:
                raise TaxonomyError(f"topic {t.code} belongs to unknown level {t.level}")

    # -- merging --------------------------------------------------------

    def merge(self, other: Taxonomy) -> Taxonomy:
        """Union by id. Loading an outline twice is a no-op; loading a second
        outline adds to the tree. Subject and labels must agree — one vault
        has one vocabulary. Years must agree per level, not across the
        vault: a second level may be a different vintage, but reloading a
        level from a different year's outline would map ids across years."""
        if other.subject != self.subject or other.labels != self.labels:
            raise TaxonomyError(
                f"outline is for subject {other.subject!r} with labels "
                f"{other.labels.model_dump()}, but the vault holds {self.subject!r} "
                f"with {self.labels.model_dump()}; use --replace to start over"
            )
        for lv in other.levels:
            mine = self.level(lv.number)
            if mine is not None and mine.year != lv.year:
                raise TaxonomyError(
                    f"outline is for year {lv.year}, but the vault holds "
                    f"{mine.year} for {lv.title}; mapping ids across years is "
                    "out of scope — use --replace"
                )

        def union(mine, theirs, key):
            index = {key(x): x for x in mine}
            index.update({key(x): x for x in theirs})
            return list(index.values())

        merged = Taxonomy(
            subject=self.subject, labels=self.labels,
            levels=union(self.levels, other.levels, lambda x: x.number),
            topics=union(self.topics, other.topics, lambda x: (x.level, x.code)),
            units=union(self.units, other.units, lambda x: x.id),
            outcomes=union(self.outcomes, other.outcomes, lambda x: x.id),
        )
        merged.check()
        return merged


# -- persistence ----------------------------------------------------------


def read_taxonomy(root: Path) -> Taxonomy | None:
    path = root / TAXONOMY_PATH
    if not path.is_file():
        return None
    return Taxonomy.model_validate(_migrated(json.loads(path.read_text(encoding="utf-8"))))


def _migrated(data: dict) -> dict:
    """A taxonomy written before the year moved onto the level carries one
    year for the whole vault. Give it to every level it was true of; it was
    written by a vault that held one level's worth of books."""
    year = data.pop("year", None)
    if year is not None:
        for level in data.get("levels", []):
            level.setdefault("year", year)
    return data


def dumps_taxonomy(taxonomy: Taxonomy) -> str:
    # Stable serialisation: a second load of the same outline must not
    # produce a different file, or git would record a change that is not one.
    return json.dumps(taxonomy.model_dump(), indent=2, ensure_ascii=False, sort_keys=True) + "\n"


def write_taxonomy(root: Path, taxonomy: Taxonomy) -> Path:
    taxonomy.check()
    path = root / TAXONOMY_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    text = dumps_taxonomy(taxonomy)
    if not path.is_file() or path.read_text(encoding="utf-8") != text:
        path.write_text(text, encoding="utf-8")
    return path
