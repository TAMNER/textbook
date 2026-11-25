"""`textbook taxonomy load`: an outline in, the schema and the skeleton out.

Reads a plain-text outline, merges it into the vault's taxonomy, writes one
skeleton unit note and one skeleton outcome note per entry that does not yet
have one, and regenerates `index.md`. Notes that already exist are never
touched — a second load of the same outline changes nothing, and loading a
later outline never overwrites work.

All-or-nothing on the way in: the outline is parsed completely before
anything is written, so a malformed line fails the load with its line number
and leaves the vault as it was.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from textbook.index import write_index
from textbook.layout import TYPED_DIRS
from textbook.notes import NoteError, parse_note
from textbook.outline import parse_outline
from textbook.taxonomy import Outcome, Taxonomy, Unit, read_taxonomy, write_taxonomy


@dataclass
class LoadResult:
    taxonomy: Taxonomy
    created: list[Path] = field(default_factory=list)
    taxonomy_changed: bool = False
    index_changed: bool = False

    @property
    def changed(self) -> bool:
        return bool(self.created) or self.taxonomy_changed or self.index_changed


from textbook.write import render_frontmatter as _frontmatter  # one renderer for every note the tooling writes


def unit_skeleton(taxonomy: Taxonomy, unit: Unit) -> str:
    labels = taxonomy.labels
    topic = taxonomy.topic(unit.level, unit.topic)
    level = taxonomy.level(unit.level)
    head = _frontmatter([
        ("type", "unit"),
        ("id", unit.id),
        ("level", unit.level),
        ("topic", unit.topic),
        ("title", unit.title),
        ("outcomes", list(unit.outcomes)),
        ("sources", []),
        ("aliases", []),
    ])
    where = f"{labels.unit} {unit.number} of {topic.title if topic else unit.topic}, " \
            f"{level.title if level else f'{labels.level} {unit.level}'}."
    if unit.pathway:
        where += f" Pathway: {unit.pathway}."
    listing = "\n".join(
        f"- [[{oid}]] — {o.statement if (o := taxonomy.outcome(oid)) else ''}"
        for oid in unit.outcomes
    )
    return f"{head}\n{where} Nothing has been ingested for it yet.\n\n{listing}\n\n## Links\n"


def outcome_skeleton(taxonomy: Taxonomy, outcome: Outcome) -> str:
    unit = taxonomy.unit(outcome.unit)
    assert unit is not None  # check() guarantees it
    head = _frontmatter([
        ("type", "outcome"),
        ("id", outcome.id),
        ("level", unit.level),
        ("pathway", unit.pathway),
        ("unit", f"[[{unit.id}]]"),
        ("statement", outcome.statement),
        ("year", taxonomy.year_of(unit.level)),
        ("sources", []),
        ("status", "empty"),
        ("aliases", []),
    ])
    body = (
        f"> {outcome.statement}\n\n"
        "## In plain words\n\n"
        "## Key points\n\n"
        "## Links\n\n"
        "## Cards\n"
    )
    return f"{head}\n{body}"


def _write_new(path: Path, text: str, created: list[Path]) -> None:
    if path.exists():
        return
    try:
        parse_note(text)
    except NoteError as exc:  # a skeleton that fails its own contract is a bug here
        raise RuntimeError(f"generated skeleton for {path.name} fails lint: {exc}") from exc
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    created.append(path)


def load_outline(root: Path, outline: Path, fmt: str, *, replace: bool = False) -> LoadResult:
    """Parse, merge, write. Raises OutlineError (with a line number) or
    TaxonomyError before anything touches the vault."""
    incoming = parse_outline(outline.read_text(encoding="utf-8"), fmt)
    existing = None if replace else read_taxonomy(root)
    taxonomy = existing.merge(incoming) if existing is not None else incoming
    taxonomy.check()

    result = LoadResult(taxonomy=taxonomy)
    result.taxonomy_changed = existing != taxonomy
    write_taxonomy(root, taxonomy)

    for unit in taxonomy.units:
        _write_new(root / TYPED_DIRS["unit"] / f"{unit.id}.md", unit_skeleton(taxonomy, unit), result.created)
    for outcome in taxonomy.outcomes:
        _write_new(
            root / TYPED_DIRS["outcome"] / f"{outcome.id}.md",
            outcome_skeleton(taxonomy, outcome), result.created,
        )
    result.index_changed = bool(write_index(root, taxonomy))
    return result
