"""Walk the vault and report every note that must not be there.

Collects rather than raises: one run surfaces every problem at once, so a bad
ingest batch costs one fix instead of several. This is the only gate on wiki
notes — there is no review step — which is why it also checks the things a
reader trusts without looking: that a note sits in the directory its type
belongs to, that an id-named note is named by its id, that every id is one
the taxonomy holds, and that `index.md` says what the notes say.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import json
import re

from pydantic import ValidationError

from textbook.index import stale_index_files, status_counts
from textbook.layout import TYPED_DIRS, Vault
from textbook.formulas import UNVERIFIED
from textbook.notes import STATUSES, Note, NoteError, parse_note, wikilink_target
from textbook.taxonomy import TAXONOMY_PATH, Taxonomy, read_taxonomy
from textbook.tree import CHUNKS_DIR, TREES_DIR, DocumentTree, read_chunks
from textbook.write import wikilinks_in


@dataclass(frozen=True)
class Problem:
    path: Path
    message: str


@dataclass(frozen=True)
class Warning_:
    path: Path
    message: str


@dataclass(frozen=True)
class Coverage:
    """Outcome notes by status for one unit. `missing` counts outcomes the
    taxonomy holds that have no note at all."""

    unit_id: str
    title: str
    #: The taxonomy's word for a unit, so a report reads in the subject's terms.
    label: str
    counts: Counter

    @property
    def missing(self) -> int:
        return self.counts["missing"]

    def line(self) -> str:
        tally = "  ".join(f"{s} {self.counts[s]}" for s in STATUSES)
        if self.missing:
            tally += f"  no note {self.missing}"
        return f"{self.label} {self.unit_id} — {self.title}: {tally}"


@dataclass
class LintReport:
    problems: list[Problem] = field(default_factory=list)
    warnings: list[Warning_] = field(default_factory=list)
    #: Notes that parsed, by type; plus "card" for every card block seen.
    counts: Counter = field(default_factory=Counter)
    #: One row per unit in the taxonomy, in taxonomy order. Empty when no
    #: taxonomy is loaded.
    coverage: list[Coverage] = field(default_factory=list)
    taxonomy: Taxonomy | None = None
    #: Wikilinks whose target is not a note: (note, target). Reported, not
    #: fatal: the owner may link ahead of writing. Tooling cannot leave one
    #: behind, because the write gate refuses it.
    dangling: list[tuple[Path, str]] = field(default_factory=list)
    #: Concept notes no other note links to. A concept nobody reaches from
    #: the spine is not wrong, but it is not doing its job either.
    orphans: list[Path] = field(default_factory=list)
    #: (note path, count) for every note carrying formulas marked unverified.
    unverified: list[tuple[Path, int]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


def _unknown_id(kind: str, note_id: str, taxonomy: Taxonomy | None) -> str | None:
    if taxonomy is None:
        return (
            f"{kind} id {note_id!r} cannot be checked: no taxonomy is loaded "
            f"(run `textbook taxonomy load` first)"
        )
    known = taxonomy.unit_ids() if kind == "unit" else taxonomy.outcome_ids()
    if note_id not in known:
        return f"{kind} id {note_id!r} is not in the taxonomy"
    return None


_IMAGE_LINK = re.compile(r"!\[[^\]]*\]\((?P<target>[^)\s]+)\)")


def _dangling_images(root: Path, note_path: Path, body: str) -> str | None:
    """The first image link that does not resolve from the note's directory,
    or None. Web links are not checked.

    From the note's directory and nowhere else, because that is where the
    reader resolves it: Obsidian follows a markdown image link relative to the
    note showing it. This used to accept a path from the vault root as well,
    and five modules were compiled with every exhibit link written that way --
    valid to lint, a missing-file message to anyone reading the wiki. A
    validator that resolves a link differently from the reader is not
    checking the thing that matters.
    """
    for m in _IMAGE_LINK.finditer(body):
        target = m["target"]
        if target.startswith(("http://", "https://")):
            continue
        if not (note_path.parent / target).is_file():
            hint = " (resolves from the vault root but not from the note)" if (root / target).is_file() else ""
            return target + hint
    return None


def _query_references(root: Path, meta, taxonomy: Taxonomy | None) -> list[str]:
    """A filed answer must point at things that exist: outcome ids in the
    taxonomy, concept notes on disk, and provenance nodes in a stored tree.
    An answer that cites nothing checkable is a summary, not an answer."""
    broken: list[str] = []
    known = taxonomy.outcome_ids() if taxonomy else set()
    for ref in meta.outcomes:
        oid = wikilink_target(ref)
        if oid not in known:
            broken.append(f"outcome {oid!r} is not in the taxonomy")
        elif not (root / TYPED_DIRS["outcome"] / f"{oid}.md").is_file():
            broken.append(f"outcome note {oid!r} does not exist")
    for ref in meta.concepts:
        title = wikilink_target(ref)
        if not (root / TYPED_DIRS["concept"] / f"{title}.md").is_file():
            broken.append(f"concept note {title!r} does not exist")
    bad = _unresolved_provenance(root, meta.provenance)
    if bad:
        broken.append(f"provenance {bad!r} does not resolve to a document tree node")
    return broken


def lint_vault(root: Path) -> LintReport:
    vault = Vault(root)
    report = LintReport()
    _TREE_NODES.clear()
    try:
        report.taxonomy = read_taxonomy(root)
    except Exception as exc:  # a corrupt file is a problem to report, not a crash
        report.problems.append(Problem(root / TAXONOMY_PATH, f"taxonomy file is unreadable: {exc}"))
    taxonomy = report.taxonomy
    outcome_meta: dict[str, dict] = {}
    parsed: list[tuple[Path, Note]] = []

    for expected_type, path in vault.iter_notes():
        try:
            note = parse_note(path.read_text(encoding="utf-8"))
        except NoteError as exc:
            report.problems.append(Problem(path, str(exc)))
            continue
        if note.type != expected_type:
            report.problems.append(Problem(
                path,
                f"a {note.type} note in {TYPED_DIRS[expected_type]}/ "
                f"(it belongs in {TYPED_DIRS[note.type]}/)",
            ))
            continue
        note_id = getattr(note.meta, "id", None)
        if note_id is not None and path.stem != note_id:
            report.problems.append(Problem(
                path, f"named {path.stem!r} but its id is {note_id!r}; id-named notes are named by their id"
            ))
            continue
        # The taxonomy is the schema for tagging: an id it does not hold is
        # not a typo to warn about but content filed under nothing.
        if note_id is not None:
            message = _unknown_id(note.type, note_id, taxonomy)
            if message:
                report.problems.append(Problem(path, message))
                continue
        if note.type == "outcome":
            outcome_meta[note_id] = {"status": note.meta.status}
            bad = _unresolved_provenance(root, note.meta.provenance)
            if bad:
                report.problems.append(Problem(path, f"provenance {bad!r} does not resolve to a document tree node"))
                continue
        if note.type == "query":
            broken = _query_references(root, note.meta, taxonomy)
            if broken:
                report.problems.append(Problem(path, "; ".join(broken)))
                continue
        # An image a note shows must exist: a description beside a link to
        # nothing is worse than no exhibit at all.
        dangling = _dangling_images(root, path, note.body)
        if dangling:
            report.problems.append(Problem(path, f"image link {dangling!r} does not resolve"))
            continue
        marks = note.body.count(UNVERIFIED)
        if marks:
            report.unverified.append((path, marks))
        report.counts[note.type] += 1
        report.counts["card"] += len(note.cards)
        report.warnings.extend(Warning_(path, w) for w in note.warnings)
        parsed.append((path, note))

    _lint_links(vault, report, parsed)
    _lint_raw(root, report, taxonomy)

    if taxonomy is not None:
        report.coverage = [
            Coverage(
                unit_id=unit.id, title=unit.title, label=taxonomy.labels.unit,
                counts=status_counts(taxonomy, unit.id, outcome_meta),
            )
            for unit in taxonomy.units
        ]
        # The index is judged only once the notes are sound: a broken note
        # drops out of the rendering, and reporting that as a stale index
        # would name the wrong thing to fix.
        if not report.problems:
            for path in stale_index_files(root, taxonomy):
                report.problems.append(Problem(
                    root / path,
                    "stale: it no longer matches the taxonomy and note frontmatter "
                    "(regenerate with `textbook index`; never edit it by hand)",
                ))
    return report


def _targets_of(note: Note) -> set[str]:
    """Every note this one points at: the Links block, wikilinks in the
    body, and an outcome's unit in frontmatter."""
    targets = {link.target for link in note.links}
    targets.update(wikilinks_in(note.body))
    unit = getattr(note.meta, "unit", None)
    if isinstance(unit, str):
        try:
            targets.add(wikilink_target(unit))
        except ValueError:
            pass
    return targets


def _lint_links(vault: Vault, report: LintReport, parsed: list[tuple[Path, Note]]) -> None:
    """Dangling wikilinks and orphan concepts, as warnings with their paths.

    A link is judged against every typed note on disk, valid or not: a link
    to a note that exists but fails its own contract is that note's
    problem, already reported, not a dangling link.
    """
    stems = {path.stem for _, path in vault.iter_notes()}
    linked: set[str] = set()
    for path, note in parsed:
        targets = _targets_of(note)
        linked.update(targets - {path.stem})
        for target in sorted(targets):
            if target not in stems:
                report.dangling.append((path, target))
                report.warnings.append(Warning_(path, f"dangling link [[{target}]]: no such note"))
    for path, note in parsed:
        if note.type == "concept" and path.stem not in linked:
            report.orphans.append(path)
            report.warnings.append(Warning_(path, "orphan concept: no note links to it"))


def _lint_raw(root: Path, report: LintReport, taxonomy: Taxonomy | None) -> None:
    """Every manifest line, document tree, and chunk file must parse; a tree
    must point at text that exists and at a unit the taxonomy holds."""
    from textbook.ingest import MANIFEST

    manifest = root / MANIFEST
    listed: set[str] = set()
    if manifest.is_file():
        for number, line in enumerate(manifest.read_text(encoding="utf-8").splitlines(), start=1):
            if not line.strip():
                continue
            try:
                listed.add(json.loads(line)["doc_id"])
            except (ValueError, KeyError, TypeError) as exc:
                report.problems.append(Problem(manifest, f"line {number}: not a manifest entry ({exc})"))
    trees = root / TREES_DIR
    for path in sorted(trees.glob("*.json")) if trees.is_dir() else []:
        try:
            tree = DocumentTree.read(path)
        except (ValidationError, ValueError) as exc:
            report.problems.append(Problem(path, f"not a document tree: {exc}"))
            continue
        if tree.doc_id != path.stem:
            report.problems.append(Problem(path, f"doc_id {tree.doc_id!r} does not match the file name"))
        if not (root / tree.text).is_file():
            report.problems.append(Problem(path, f"text {tree.text!r} does not exist under raw"))
        if taxonomy is not None and taxonomy.unit(tree.unit) is None:
            report.problems.append(Problem(path, f"unit {tree.unit!r} is not in the taxonomy"))
        if tree.doc_id not in listed:
            report.warnings.append(Warning_(path, "no manifest entry for this tree"))
        report.counts["tree"] += 1
        chunk_file = root / CHUNKS_DIR / f"{tree.doc_id}.jsonl"
        if not chunk_file.is_file():
            continue
        try:
            chunks = read_chunks(chunk_file)
        except (ValidationError, ValueError) as exc:
            report.problems.append(Problem(chunk_file, f"not a chunk file: {exc}"))
            continue
        ids = {n.id for n in tree.walk()}
        stray = next((c for c in chunks if c.node_id not in ids), None)
        if stray is not None:
            report.problems.append(Problem(chunk_file, f"chunk {stray.id} names node {stray.node_id!r}, which the tree lacks"))
        report.counts["chunk"] += len(chunks)
        _lint_tags(root, report, tree, taxonomy, {c.id for c in chunks})


def _lint_tags(root: Path, report: LintReport, tree: DocumentTree, taxonomy: Taxonomy | None, chunk_ids: set[str]) -> None:
    from textbook.tag import read_tags, tags_path

    path = tags_path(root, tree.doc_id)
    if not path.is_file():
        return
    try:
        tags = read_tags(path)
    except (ValidationError, ValueError) as exc:
        report.problems.append(Problem(path, f"not a tags file: {exc}"))
        return
    unit = taxonomy.unit(tree.unit) if taxonomy is not None else None
    for tag in tags:
        if tag.chunk not in chunk_ids:
            report.problems.append(Problem(path, f"tag for {tag.chunk!r}, which is not a chunk of {tree.doc_id}"))
            break
        if unit is not None:
            stray = [o for o in tag.outcomes if o not in unit.outcomes]
            if stray:
                report.problems.append(Problem(path, f"{tag.chunk} carries {', '.join(stray)}, not in unit {unit.id}"))
                break
    report.counts["tag"] += len(tags)


_TREE_NODES: dict[Path, set[str] | None] = {}


def _unresolved_provenance(root: Path, refs: list[str]) -> str | None:
    """The first `<doc>:<node>` reference that names no tree node, or None."""
    for ref in refs:
        doc_id, _, node_id = ref.partition(":")
        path = root / TREES_DIR / f"{doc_id}.json"
        if path not in _TREE_NODES:
            try:
                _TREE_NODES[path] = {n.id for n in DocumentTree.read(path).walk()} if path.is_file() else None
            except (ValidationError, ValueError):
                _TREE_NODES[path] = None
        nodes = _TREE_NODES[path]
        if nodes is None or node_id not in nodes:
            return ref
    return None
