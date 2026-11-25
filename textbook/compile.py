"""Compile: one outcome note per outcome, from every chunk tagged with it.

The compiler (an Agent SDK loop in production, a fake in tests) is given the
statement, the existing note, every passage filed under the outcome with its
provenance, and the names of concept notes that exist. It returns a body.
Everything that decides whether that body may land in the wiki happens
here, in code: the contract is validated, dangling links are dropped and
reported, provenance is written into frontmatter as `<doc>:<node>` refs,
and a note is written only when it passes. Raw is never touched.

A note records the hash of the inputs it was compiled from; a rerun with the
same inputs sends nothing and changes nothing. The run then fills the unit
note, regenerates the index, appends to the log, and commits.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import frontmatter

from textbook.concepts import ConceptError, ensure_concept, extract_concepts
from textbook.extract import repair_tables
from textbook.index import write_index
from textbook.queue import QueuedNote, queue_note
from textbook.ingest import read_manifest
from textbook.layout import TYPED_DIRS, Vault
from textbook.load import _frontmatter
from textbook.log import append_log
from textbook.merge import MergeRefused, write_outcome
from textbook.navigation import drop_footer
from textbook.model import CompileRequest, Compiler, Spend, SpendExceeded, extract_note_body
from textbook.notes import OUTCOME_SECTIONS, Note, NoteError, parse_note, split_sections
from textbook.tag import Tag, read_tags, tags_path
from textbook.taxonomy import Taxonomy, Unit, read_taxonomy
from textbook.tree import Chunk, DocumentTree, chunks_path, read_chunks, tree_path
from textbook.write import write_note

PROMPT = Path(__file__).parent / "prompts" / "compile.md"

#: New concept notes one run may create. A model asked to name concepts will
#: name one per paragraph; the cap keeps a unit from spawning a thicket of
#: near-duplicates in one pass. Appending to a concept that exists is not
#: capped: that is the grep-before-create rule doing its job.
DEFAULT_MAX_NEW_CONCEPTS = 8


class CompileError(ValueError):
    """A run that cannot start. Nothing was written."""


@dataclass(frozen=True)
class Passage:
    chunk: Chunk
    tree: DocumentTree
    source: str

    @property
    def ref(self) -> str:
        return f"{self.tree.doc_id}:{self.chunk.node_id}"

    @property
    def node(self):
        return self.tree.node(self.chunk.node_id)

    @property
    def is_exhibit(self) -> bool:
        node = self.node
        return node is not None and node.kind == "exhibit"

    def render(self) -> str:
        node = self.tree.node(self.chunk.node_id)
        title = node.title if node else self.chunk.node_id
        unit = "pages" if self.chunk.range_kind == "page" else "lines"
        return (
            f"### Passage {self.chunk.id}\n"
            f"Source: {self.source} · document {self.tree.doc_id} · section \"{title}\" ({unit} {self.chunk.start}-{self.chunk.end})\n\n"
            f"{self.chunk.text}\n"
        )


@dataclass
class NoteResult:
    outcome_id: str
    action: str  # compiled | unchanged | no-chunks | refused | stopped
    reason: str = ""
    dropped_links: list[str] = field(default_factory=list)
    cost_usd: float = 0.0
    #: Concept notes this note's compile created or appended to.
    concepts: list[str] = field(default_factory=list)
    #: Exhibits filed under the outcome that the note does not show.
    missing_exhibits: list[str] = field(default_factory=list)
    #: Formulas in the note that no verified passage formula matches.
    unverified: int = 0


@dataclass
class CompileReport:
    unit: str
    results: list[NoteResult] = field(default_factory=list)
    spend: Spend | None = None
    stopped: str | None = None
    index_changed: bool = False
    unit_note_changed: bool = False
    committed: bool = False
    log: Path | None = None

    def count(self, action: str) -> int:
        return sum(1 for r in self.results if r.action == action)

    @property
    def changed(self) -> bool:
        return self.count("compiled") > 0 or self.unit_note_changed or self.index_changed


# -- gathering -----------------------------------------------------------------------

def passages_for_unit(root: Path, unit_id: str) -> tuple[dict[str, list[Passage]], list[dict]]:
    """Every tagged chunk of every ingested document for the unit, by outcome."""
    by_outcome: dict[str, list[Passage]] = {}
    docs: list[dict] = []
    for entry in read_manifest(root):
        if entry.get("unit") != unit_id:
            continue
        tree_file = tree_path(root, entry["doc_id"])
        if not tree_file.is_file():
            continue
        tree = DocumentTree.read(tree_file)
        chunks = {c.id: c for c in read_chunks(chunks_path(root, tree.doc_id))}
        tags: list[Tag] = read_tags(tags_path(root, tree.doc_id))
        docs.append({**entry, "tagged": sum(1 for t in tags if t.error is None)})
        for tag in tags:
            chunk = chunks.get(tag.chunk)
            if chunk is None or tag.error is not None:
                continue
            for oid in tag.outcomes:
                by_outcome.setdefault(oid, []).append(Passage(chunk, tree, entry["source"]))
    return by_outcome, docs


def input_hash(statement: str, passages: list[Passage]) -> str:
    digest = hashlib.sha256(statement.encode("utf-8"))
    for p in sorted(passages, key=lambda p: p.chunk.id):
        digest.update(b"\0" + p.chunk.id.encode("utf-8") + b"\0" + hashlib.sha256(p.chunk.text.encode("utf-8")).digest())
    return digest.hexdigest()


def concept_titles(root: Path) -> list[str]:
    return sorted(path.stem for note_type, path in Vault(root).iter_notes() if note_type == "concept")


def system_prompt(taxonomy: Taxonomy) -> str:
    return PROMPT.read_text(encoding="utf-8").format(outcome_label=taxonomy.labels.outcome).strip()


def sources_note(passages: list[Passage]) -> str:
    """What to say about a Discrepancies section, given the sources to hand.

    The contract allows that section only when two or more sources have been
    merged, and the write gate refuses the whole note when it appears without
    them. "Only when sources disagree. Omit otherwise." in the standing prompt
    was not enough: on the first module compiled with one source ingested, two
    notes of eight were thrown away because the agent read two passages of the
    same book as disagreeing with each other. So the count is stated per note,
    next to the statement, where it cannot be read past.
    """
    names = sorted({p.source for p in passages})
    if len(names) < 2:
        only = names[0] if names else "none"
        return (
            f"Sources: one ({only}). A `## Discrepancies` section needs two sources that "
            "disagree, so it is not allowed in this note and a note carrying one is refused "
            "in full. Where two passages of the one source seem to disagree, settle it in the "
            "prose or leave it out.\n"
        )
    return (
        f"Sources: {len(names)} ({', '.join(names)}). Use `## Discrepancies` only where they "
        "disagree on substance, and state both positions in your own words rather than "
        "picking one.\n"
    )


def build_prompt(taxonomy: Taxonomy, unit: Unit, outcome_id: str, existing_body: str, passages: list[Passage], concepts: list[str]) -> str:
    outcome = taxonomy.outcome(outcome_id)
    labels = taxonomy.labels
    prose = [p for p in passages if not p.is_exhibit]
    exhibits = [p for p in passages if p.is_exhibit]
    parts = [
        f"# {labels.outcome} {outcome_id}\n",
        f"{labels.unit} {unit.id}: {unit.title}\n",
        f"Statement: {outcome.statement if outcome else ''}\n",
        sources_note(passages),
        "\n## Existing note body\n",
        (existing_body.strip() or "(empty skeleton)") + "\n",
        f"\n## Passages filed under this {labels.outcome} ({len(prose)})\n",
        *[p.render() for p in sorted(prose, key=lambda p: p.chunk.id)],
    ]
    if exhibits:
        parts.append(f"\n## Exhibits filed under this {labels.outcome} ({len(exhibits)})\n")
        for p in sorted(exhibits, key=lambda p: p.chunk.id):
            node = p.node
            where = f"{p.source} · {p.ref} · " + ("page" if p.chunk.range_kind == "page" else "lines") + f" {p.chunk.start}-{p.chunk.end}"
            parts.append(f"- {node.title if node else p.ref} ({where})\n\n{p.chunk.text}\n")
    parts += [
        "\n## Concept notes that exist\n",
        ("\n".join(f"- [[{c}]]" for c in concepts) if concepts else "(none yet)") + "\n",
    ]
    return "\n".join(parts)


def trusted_formulas(passages: list[Passage]) -> set[str]:
    """Every key of every verified formula in the passages: its text with the
    whitespace out, its structure where sympy can read it, and the terms and
    links it vouches for (`formulas.source_keys`). `verify` keys
    the note's formulas the same way, so the note may restate a formula in its
    own hand without losing the match."""
    from textbook.formulas import find, source_keys

    return {k for p in passages for f in find(p.chunk.text) if f.verified for k in source_keys(f.latex)}


def missing_exhibits(body: str, passages: list[Passage]) -> list[str]:
    """Exhibit passages whose image link or table caption the body lacks."""
    missing: list[str] = []
    for p in passages:
        if not p.is_exhibit:
            continue
        node = p.node
        if node is not None and node.asset:
            # Either spelling counts as showing it: the tree stores the path
            # from the vault root, the note carries it relative to itself
            # (`note_relative_images`), and this asks whether the picture is
            # there, not how the link is written.
            shown = f"]({node.asset})" in body or f"](../{node.asset})" in body
        else:
            shown = (node.title if node else p.ref) in body
        if not shown:
            missing.append(p.ref)
    return missing


# -- assembling the note -------------------------------------------------------------

#: An image link into `raw/`, written from the vault root rather than from the
#: note that shows it.
_ROOT_IMAGE = re.compile(r"(!\[[^\]]*\]\()(?=raw/)")


def note_relative_images(body: str) -> str:
    """Point every exhibit link at the file from where the note sits.

    The passages carry `raw/<source>/<doc>-exhibits/<file>`, which is the path
    from the vault root, and the compiler copies it into the note as it stands.
    But a note lives one level down, in `outcomes/`, and Obsidian resolves a
    markdown image link from the note's own folder -- so it looks for
    `outcomes/raw/...`, finds nothing, and prints the path as an error where
    the picture should be. Every typed directory is one level below the root,
    so `../` is the whole fix and it is the same fix for all of them.

    Lint accepted either spelling, which is why this ran for five modules
    before anyone saw it: the validator resolved from the root, the reader
    resolved from the note, and only one of them was looking at the wiki.
    """
    return _ROOT_IMAGE.sub(r"\1../", body)


def _ensure_scaffold(body: str) -> str:
    """Add the required empty sections a model may leave out. Only headings
    are added, never text; the validator still decides everything else."""
    text = body.strip()
    _, sections = split_sections(text)
    titles = [s.title for s in sections]
    if "Links" not in titles:
        cards = next((s for s in sections if s.title == "Cards"), None)
        if cards is not None:  # Links comes before Cards in the contract
            lines = text.splitlines()
            lines[cards.line - 1 : cards.line - 1] = ["## Links", ""]
            text = "\n".join(lines)
        else:
            text += "\n\n## Links\n"
    if "Cards" not in titles:
        text = text.rstrip() + "\n\n## Cards\n"
    return text.strip() + "\n"


def pending_links(body: str, titles: list[str]) -> list[str]:
    """The Links lines pointing at any of `titles`, kept verbatim.

    A deferred run proposes a concept it may not create, and the link that
    justified proposing it would be dropped for pointing at nothing. These
    are the lines the drain restores once the note exists.
    """
    from textbook.concepts import normalise

    wanted = {normalise(t) for t in titles if normalise(t)}
    _, sections = split_sections(body)
    links = next((s for s in sections if s.title == "Links"), None)
    if links is None or not wanted:
        return []
    found = []
    for line in links.body.splitlines():
        stripped = line.strip()
        if not stripped.startswith("- [["):
            continue
        target = stripped[4:].split("]]", 1)[0].split("|", 1)[0].split("#", 1)[0].strip()
        if normalise(target) in wanted:
            found.append(line)
    return found


def _existing_titles(root: Path) -> set[str]:
    return {path.stem for _, path in Vault(root).iter_notes()}


def _drop_dangling_links(body: str, titles: set[str], root: Path | None = None) -> tuple[str, list[str]]:
    """Remove link lines whose target does not exist, and spell a concept
    link the way its note is named. A link to nothing is worse than no
    link, and the model cannot create notes in this stage; but "two jars"
    for a note called "Two jars" is the same note, found the way
    `ensure_concept` finds it, not a dangling link."""
    from textbook.concepts import find_concept

    _, sections = split_sections(body)
    links = next((s for s in sections if s.title == "Links"), None)
    if links is None:
        return body, []
    dropped: list[str] = []
    kept: list[str] = []
    changed = False
    for line in links.body.splitlines():
        stripped = line.strip()
        if stripped.startswith("- [["):
            target = stripped[4:].split("]]", 1)[0].split("|", 1)[0].split("#", 1)[0].strip()
            if target not in titles:
                found = find_concept(root, target) if root is not None else None
                if found is None or found.stem not in titles:
                    dropped.append(target)
                    changed = True
                    continue
                line = line.replace(f"[[{target}", f"[[{found.stem}", 1)
                changed = True
        kept.append(line)
    if not changed:
        return body, []
    new_section = "## Links\n" + ("\n".join(kept).strip() + "\n" if any(k.strip() for k in kept) else "")
    lines = body.splitlines()
    start = links.line - 1
    end = next((s.line - 1 for s in sections if s.line > links.line), len(lines))
    rebuilt = lines[:start] + new_section.rstrip("\n").split("\n") + [""] + lines[end:]
    return "\n".join(rebuilt).strip() + "\n", dropped


def assemble_note(existing: str, body: str, *, sources: list[str], provenance: list[str], compiled: str) -> str:
    post = frontmatter.loads(existing)
    meta = dict(post.metadata)
    meta["sources"] = sorted(set(sources))
    meta["status"] = "draft"
    meta["provenance"] = sorted(set(provenance))
    meta["compiled"] = compiled
    order = ["type", "id", "level", "pathway", "unit", "statement", "year", "sources", "status", "aliases", "provenance", "compiled"]
    pairs = [(k, meta[k]) for k in order if k in meta] + [(k, v) for k, v in meta.items() if k not in order]
    return _frontmatter(pairs) + "\n" + body.strip() + "\n"


def unit_note_text(taxonomy: Taxonomy, unit: Unit, existing: str, docs: list[dict]) -> str:
    """Refill the unit hub: sources ingested, documents, outcome list."""
    post = frontmatter.loads(existing)
    meta = dict(post.metadata)
    meta["sources"] = sorted({d["source"] for d in docs})
    order = ["type", "id", "level", "topic", "title", "outcomes", "sources", "aliases"]
    pairs = [(k, meta[k]) for k in order if k in meta] + [(k, v) for k, v in meta.items() if k not in order]
    labels = taxonomy.labels
    topic = taxonomy.topic(unit.level, unit.topic)
    level = taxonomy.level(unit.level)
    where = (
        f"{labels.unit} {unit.number} of {topic.title if topic else unit.topic}, "
        f"{level.title if level else f'{labels.level} {unit.level}'}."
    )
    if unit.pathway:
        where += f" Pathway: {unit.pathway}."
    if docs:
        ingested = "; ".join(f"{d['source']} ({d['doc_id']}, {d['tagged']} of {d['chunks']} chunks tagged)" for d in docs)
        where += f" Ingested: {ingested}."
    else:
        where += " Nothing has been ingested for it yet."
    listing = "\n".join(
        f"- [[{oid}]] — {o.statement if (o := taxonomy.outcome(oid)) else ''}" for oid in unit.outcomes
    )
    # Only the generated preamble is rewritten. Every `## ` section the owner
    # or an earlier run put in the hub is carried over untouched.
    _, sections = split_sections(post.content)
    kept = "".join(f"## {s.title}\n" + (f"\n{s.body}\n\n" if s.body else "\n") for s in sections)
    if not any(s.title == "Links" for s in sections):
        kept += "## Links\n"
    return f"{_frontmatter(pairs)}\n{where}\n\n{listing}\n\n{kept.rstrip()}\n"


# -- the run ---------------------------------------------------------------------------

def compile_unit(
    root: Path, unit_id: str, compiler: Compiler, *, spend: Spend, note_budget_usd: float,
    outcome_ids: list[str] | None = None, force: bool = False, commit: bool = True,
    max_new_concepts: int = DEFAULT_MAX_NEW_CONCEPTS, defer: bool = False,
) -> CompileReport:
    """Compile every outcome of a unit from its tagged chunks.

    In `defer` mode the run writes outcome notes and queues its concept
    proposals instead of applying them, leaves the index alone and does not
    commit, so that several runs may work on different units at once. See
    `textbook/queue.py` for what the queue carries and why it carries the links
    as well as the proposals.
    """
    taxonomy = read_taxonomy(root)
    if taxonomy is None:
        raise CompileError("no taxonomy loaded; run `textbook taxonomy load` first")
    unit = taxonomy.unit(unit_id)
    if unit is None:
        raise CompileError(f"unit {unit_id!r} is not in the taxonomy")
    wanted = outcome_ids or list(unit.outcomes)
    stray = [o for o in wanted if o not in unit.outcomes]
    if stray:
        raise CompileError(f"not outcomes of {unit_id}: {', '.join(stray)}")

    by_outcome, docs = passages_for_unit(root, unit_id)
    system = system_prompt(taxonomy)
    concepts = concept_titles(root)
    report = CompileReport(unit=unit_id, spend=spend)
    outcomes_dir = root / TYPED_DIRS["outcome"]
    created_concepts = 0

    for oid in wanted:
        passages = by_outcome.get(oid, [])
        note_path = outcomes_dir / f"{oid}.md"
        if not passages:
            report.results.append(NoteResult(oid, "no-chunks"))
            continue
        if not note_path.is_file():
            report.results.append(NoteResult(oid, "refused", "no skeleton note; load the taxonomy first"))
            continue
        existing = note_path.read_text(encoding="utf-8")
        outcome = taxonomy.outcome(oid)
        digest = input_hash(outcome.statement if outcome else "", passages)
        try:
            current: Note = parse_note(existing)
        except NoteError as exc:
            report.results.append(NoteResult(oid, "refused", f"existing note is invalid: {exc}"))
            continue
        if not force and getattr(current.meta, "compiled", None) == digest:
            report.results.append(NoteResult(oid, "unchanged"))
            continue
        try:
            spend.check_budget(note_budget_usd)
        except SpendExceeded as exc:
            report.stopped = str(exc)
            report.results.append(NoteResult(oid, "stopped", str(exc)))
            break
        request = CompileRequest(
            outcome_id=oid, system=system,
            prompt=build_prompt(taxonomy, unit, oid, drop_footer(current.body), passages, concepts),
            budget_usd=min(note_budget_usd, max(spend.ceiling_usd - spend.spent_usd, 0.0)),
        )
        response = compiler.compile(request)
        spend.record_cost(response.cost_usd)

        # Concepts first, so a link to one the model proposed resolves. The
        # model cannot write; ensure_concept greps before it creates, so a
        # proposal that matches an existing title appends to it instead.
        # Deferred, that grep is exactly what cannot be done twice at once,
        # so the proposals are queued and a serial pass applies them.
        touched: list[str] = []
        proposals = extract_concepts(response.body, unit.level)
        deferred = list(proposals) if defer else []
        refused_concept = False
        if defer:
            touched = [f"{p.title} (queued)" for p in proposals]
        else:
            for proposal in proposals:
                try:
                    result = ensure_concept(root, proposal.title, proposal.level, proposal.text)
                except ConceptError as exc:
                    report.results.append(NoteResult(oid, "refused", f"concept {proposal.title!r}: {exc}", cost_usd=response.cost_usd))
                    refused_concept = True
                    break
                if result.created:
                    if created_concepts >= max_new_concepts:
                        result.path.unlink()  # over the cap: the proposal is reported, not kept
                        touched.append(f"{proposal.title} (not created: cap of {max_new_concepts} new concepts reached)")
                        continue
                    created_concepts += 1
                if result.changed:
                    touched.append(result.title)
        if not refused_concept:
            concepts = concept_titles(root)
            # The footer is generated; a model that echoes it back is not the author of it.
            body = _ensure_scaffold(drop_footer(extract_note_body(response.body) or response.body))
            body = repair_tables(note_relative_images(body))
            # The links to the concepts this run deferred are about to be
            # dropped for pointing at notes that do not exist yet. Keep the
            # lines: the drain puts back the ones that come to exist.
            pending = pending_links(body, [p.title for p in deferred]) if deferred else []
            body, dropped = _drop_dangling_links(body, _existing_titles(root) - {oid}, root)
            # A formula is trusted only when a verified passage says the same;
            # anything else is marked, in the note, until a parsed source agrees.
            from textbook.formulas import UNVERIFIED, verify

            body = verify(body, trusted_formulas(passages))
            unverified = body.count(UNVERIFIED)
            not_shown = missing_exhibits(body, passages)
            draft = assemble_note(
                existing, body, sources=[p.source for p in passages],
                provenance=[p.ref for p in passages], compiled=digest,
            )
            try:
                write_outcome(root, oid, draft, sources=[p.source for p in passages])  # merge, gate, write
            except MergeRefused as exc:
                report.results.append(NoteResult(
                    oid, "refused", str(exc), dropped, response.cost_usd, touched, not_shown, unverified,
                ))
                continue
            if deferred or pending:
                queue_note(root, QueuedNote(
                    note=oid, unit=unit.id, proposals=deferred, pending_links=pending,
                ))
            report.results.append(NoteResult(
                oid, "compiled", "", dropped, response.cost_usd, touched, not_shown, unverified,
            ))

    unit_path = root / TYPED_DIRS["unit"] / f"{unit.id}.md"
    if unit_path.is_file():
        new_unit = unit_note_text(taxonomy, unit, unit_path.read_text(encoding="utf-8"), docs)
        if new_unit != unit_path.read_text(encoding="utf-8"):
            parse_note(new_unit)  # a hub that fails its own contract is a bug here
            unit_path.write_text(new_unit, encoding="utf-8")
            report.unit_note_changed = True
    # Two runs regenerating one index is a race whose winner is arbitrary,
    # and the shards are regenerated once when the fan-out is done.
    report.index_changed = False if defer else bool(write_index(root, taxonomy))

    if report.changed or report.stopped or report.count("refused"):
        lines = [
            f"{r.outcome_id}: {r.action}" + (f" — {r.reason}" if r.reason else "")
            + (f" (concepts: {', '.join(r.concepts)})" if r.concepts else "")
            + (f"; {r.unverified} unverified formula(s)" if r.unverified else "")
            + (f"; exhibits not shown: {', '.join(r.missing_exhibits)}" if r.missing_exhibits else "")
            for r in report.results
        ]
        lines.append(f"spend ${spend.spent_usd:.4f} of ${spend.ceiling_usd:.2f} over {spend.calls} call(s)")
        if report.stopped:
            lines.append(f"STOPPED: {report.stopped}")
        report.log = append_log(root, "compile", unit_id, lines)
        if commit and not defer:
            report.committed = commit_vault(root, f"Compile {unit_id}: {report.count('compiled')} note(s)")
    return report


@dataclass
class ReverifyReport:
    """What re-applying the formula rule changed, note by note."""

    changed: list[tuple[str, int, int]] = field(default_factory=list)
    unchanged: int = 0
    missing: list[str] = field(default_factory=list)

    @property
    def before(self) -> int:
        return sum(b for _, b, _ in self.changed)

    @property
    def after(self) -> int:
        return sum(a for _, _, a in self.changed)


def swap_body(text: str, body: str) -> str:
    """A note with a new body and its frontmatter left byte for byte.

    Not `assemble_note`: that one stamps `status: draft`, `provenance` and
    `compiled`, which is right after a model wrote the note and wrong here.
    Re-deciding a comment must not make a reviewed note look unreviewed, nor
    make an unchanged note look recompiled.
    """
    if not text.startswith("---"):
        return body.strip() + "\n"
    close = text.index("\n---", 3) + len("\n---")
    head = text[:close]
    while close < len(text) and text[close] in "\r\n":
        close += 1
    return head + "\n\n" + body.strip() + "\n"


def reverify_unit(root: Path, unit_id: str) -> ReverifyReport:
    """Re-apply `formulas.verify` to a unit's notes, against the same passages
    compile used. No model is called and nothing else in the note moves.

    What counts as an unverified formula is a rule, and a rule gets amended --
    twice already: once when a bare symbol stopped being a claim, again when
    naming a term did. Without this, an amendment reaches the notes only by
    recompiling them, which spends money and a model's judgement to change
    nothing but a comment. The mark is decided in code from the note and its
    passages, so it can be decided again in code.
    """
    from textbook.formulas import UNVERIFIED, verify

    by_outcome, _ = passages_for_unit(root, unit_id)
    report = ReverifyReport()
    for outcome_id in sorted(by_outcome):
        path = root / TYPED_DIRS["outcome"] / f"{outcome_id}.md"
        if not path.is_file():
            report.missing.append(outcome_id)
            continue
        text = path.read_text(encoding="utf-8")
        note = parse_note(text)
        body = verify(note.body, trusted_formulas(by_outcome[outcome_id]))
        if body.strip() == note.body.strip():
            report.unchanged += 1
            continue
        before, after = note.body.count(UNVERIFIED), body.count(UNVERIFIED)
        write_note(path, swap_body(text, body), root=root)
        report.changed.append((outcome_id, before, after))
    return report


def commit_vault(root: Path, message: str) -> bool:
    """One commit per run: git revert is the undo for everything, which is
    only useful if a revert undoes a run rather than a fragment of one."""
    try:
        inside = subprocess.run(["git", "rev-parse", "--is-inside-work-tree"], cwd=root, capture_output=True, text=True)
        if inside.returncode != 0 or inside.stdout.strip() != "true":
            return False
        subprocess.run(["git", "add", "-A", "--", "."], cwd=root, check=True, capture_output=True)
        staged = subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=root)
        if staged.returncode == 0:
            return False
        subprocess.run(["git", "commit", "-q", "-m", message], cwd=root, check=True, capture_output=True)
        return True
    except (subprocess.CalledProcessError, FileNotFoundError):
        return False
