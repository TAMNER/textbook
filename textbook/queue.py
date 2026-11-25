"""The concept queue: what a deferred compile run leaves for a serial pass.

`ensure_concept` greps `concepts/` before it creates a note, so two compile
runs proposing the same idea at the same moment both find nothing and both
create it — one idea, two pages, and the near-duplicate the grep-before-create
rule exists to prevent. Deferred mode is the answer: a run writes its outcome
notes and queues its concept proposals, and one pass drains the queue when
every run has finished.

The consequence that is easy to miss, and that this module exists to handle:
compile drops a link whose target does not exist, so deferring a concept
would strip the very link that justified proposing it. A queue entry
therefore carries two things — the proposals, and the link lines the note
lost because of them. The drain creates each concept once, then puts those
links back through the write gate, where the five-link cap and every other
contract rule apply exactly as they would have in a direct run.

One file per note, written whole and renamed into place. Nothing appends to
a shared file, so no two runs can interleave a line, which is the property
that lets the workers run without a lock.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from textbook.concepts import ConceptError, ConceptProposal, ensure_concept, find_concept, normalise
from textbook.notes import MAX_LINKS, NoteError, parse_note, split_sections
from textbook.write import WriteRefused, set_section, split_frontmatter, write_note

QUEUE_DIR = Path("_meta") / "concept-queue"


@dataclass(frozen=True)
class QueuedNote:
    """One note's deferred work: the concepts it proposed, and the link lines
    it had to drop because they pointed at them."""

    note: str
    unit: str
    proposals: list[ConceptProposal]
    pending_links: list[str] = field(default_factory=list)

    def as_json(self) -> dict:
        return {
            "note": self.note,
            "unit": self.unit,
            "proposals": [{"title": p.title, "level": p.level, "text": p.text} for p in self.proposals],
            "pending_links": list(self.pending_links),
        }

    @classmethod
    def from_json(cls, data: dict) -> "QueuedNote":
        return cls(
            note=str(data.get("note", "")),
            unit=str(data.get("unit", "")),
            proposals=[
                ConceptProposal(str(p["title"]), int(p["level"]), str(p["text"]))
                for p in data.get("proposals", [])
                if p.get("title") and p.get("text")
            ],
            pending_links=[str(line) for line in data.get("pending_links", [])],
        )


def queue_dir(root: Path) -> Path:
    return root / QUEUE_DIR


def queue_note(root: Path, entry: QueuedNote) -> Path:
    """Write one note's entry. Whole file, then rename: a reader never sees
    half of one, and a second run for the same note replaces its own entry
    rather than doubling it."""
    directory = queue_dir(root)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{entry.note}.json"
    temporary = path.with_suffix(".json.part")
    temporary.write_text(json.dumps(entry.as_json(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(temporary, path)
    return path


def read_queue(root: Path) -> list[tuple[Path, QueuedNote]]:
    """Every queued entry, in a stable order, so a drain is repeatable."""
    directory = queue_dir(root)
    if not directory.is_dir():
        return []
    found: list[tuple[Path, QueuedNote]] = []
    for path in sorted(directory.glob("*.json")):
        try:
            found.append((path, QueuedNote.from_json(json.loads(path.read_text(encoding="utf-8")))))
        except (json.JSONDecodeError, KeyError, TypeError, ValueError):
            continue  # reported by the drain, never silently deleted
    return found


@dataclass
class DrainReport:
    created: list[str] = field(default_factory=list)
    appended: list[str] = field(default_factory=list)
    linked: list[str] = field(default_factory=list)
    over_cap: list[str] = field(default_factory=list)
    refused: list[tuple[str, str]] = field(default_factory=list)
    unreadable: list[Path] = field(default_factory=list)
    drained: int = 0

    @property
    def changed(self) -> bool:
        return bool(self.created or self.appended or self.linked)


def apply_queue(root: Path, *, max_new_concepts: int = 8) -> DrainReport:
    """Create or grow every queued concept, then give back the links that
    were dropped for them. Serial by construction: one pass, one process.

    The cap on new concept notes is enforced per unit, across all of that
    unit's queued notes, because one unit's entries are what one direct
    compile run would have been. A fan-out drains dozens of units at once,
    and a single cap across the whole queue gave the entire build the
    allowance of one run: 126 proposals were dropped that way over three
    topics.
    """
    report = DrainReport()
    entries = read_queue(root)
    if not entries:
        return report

    readable = {path for path, _ in entries}
    report.unreadable = [p for p in sorted(queue_dir(root).glob("*.json")) if p not in readable]

    created: dict[str, int] = {}
    for path, entry in entries:
        for proposal in entry.proposals:
            try:
                result = ensure_concept(root, proposal.title, proposal.level, proposal.text)
            except ConceptError as exc:
                report.refused.append((proposal.title, str(exc)))
                continue
            if result.created:
                if created.get(entry.unit, 0) >= max_new_concepts:
                    result.path.unlink()  # over the cap: reported, not kept
                    report.over_cap.append(proposal.title)
                    continue
                created[entry.unit] = created.get(entry.unit, 0) + 1
                report.created.append(result.title)
            elif result.changed:
                report.appended.append(result.title)

    for path, entry in entries:
        if entry.pending_links:
            try:
                if _restore_links(root, entry):
                    report.linked.append(entry.note)
            except (NoteError, WriteRefused) as exc:
                report.refused.append((entry.note, str(exc)))
                continue
        path.unlink()
        report.drained += 1
    return report


def _restore_links(root: Path, entry: QueuedNote) -> bool:
    """Put back the link lines whose targets now exist, spelt the way their
    notes are named. Through `write_note`, so a note that would end up with
    a sixth link is refused here exactly as it would have been in a direct
    run, rather than landing and failing lint later."""
    from textbook.layout import TYPED_DIRS

    path = root / TYPED_DIRS["outcome"] / f"{entry.note}.md"
    if not path.is_file():
        return False
    text = path.read_text(encoding="utf-8")
    head, body = split_frontmatter(text)
    _, sections = split_sections(body)
    links = next((s for s in sections if s.title == "Links"), None)
    if links is None:
        return False

    kept = [line for line in links.body.splitlines() if line.strip()]
    have = {_target_of(line) for line in kept}
    have.discard("")
    for line in entry.pending_links:
        target = _target_of(line)
        if not target or normalise(target) in {normalise(t) for t in have}:
            continue
        found = find_concept(root, target)
        if found is None:
            continue  # still nothing to point at: the link stays dropped
        if len(kept) >= MAX_LINKS:
            break
        kept.append(line.replace(f"[[{target}", f"[[{found.stem}", 1))
        have.add(found.stem)

    new_body = set_section(body, "Links", "\n".join(kept))
    if new_body == body:
        return False
    return write_note(path, head + new_body, root=root)


def _target_of(line: str) -> str:
    stripped = line.strip()
    if not stripped.startswith("- [["):
        return ""
    return stripped[4:].split("]]", 1)[0].split("|", 1)[0].split("#", 1)[0].strip()
