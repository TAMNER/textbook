"""`textbook essays draft`: essay cards for a unit's outcome notes, written by a model.

An essay card is a timed constructed response marked against a rubric, and
writing a fair rubric for every outcome by hand is the kind of work nobody
gets round to. So a model drafts them, from the note and the passages filed
under its outcome, and everything that decides whether a card may land in
the wiki happens here, in code: each block the model returns is parsed with
the card grammar, only valid essay cards are kept, and they are appended to
the note's Cards section through the write gate.

A note is only ever added to. Its frontmatter is carried over byte for byte,
so a reviewed note stays reviewed: an essay card is practice material about
the note, not a change to what the note claims. A note that already has an
essay card is left alone, so a rerun does not pile up questions; delete the
cards by hand to have them drafted again.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from textbook.cardlist import compile_cards
from textbook.cards import CardError, find_card_blocks, parse_card
from textbook.compile import Passage, commit_vault, passages_for_unit, swap_body, trusted_formulas
from textbook.layout import TYPED_DIRS
from textbook.lint import Problem
from textbook.log import append_log
from textbook.model import CompileRequest, Compiler, Spend, SpendExceeded
from textbook.navigation import drop_footer
from textbook.notes import NoteError, parse_note
from textbook.taxonomy import Taxonomy, Unit, read_taxonomy
from textbook.write import WriteRefused, get_section, set_section, write_note

PROMPT = Path(__file__).parent / "prompts" / "essay.md"

DEFAULT_PER_OUTCOME = 2


class EssayError(ValueError):
    """A run that cannot start. Nothing was written."""


@dataclass
class EssayReport:
    unit: str
    #: Outcome ids whose note gained at least one essay card, in order.
    written: list[str] = field(default_factory=list)
    #: (outcome id, reason) for every note passed over and every block thrown away.
    skipped: list[tuple[str, str]] = field(default_factory=list)
    #: Problems `compile_cards` found when assigning ids afterwards.
    problems: list[Problem] = field(default_factory=list)
    #: The ids the new cards were given.
    card_ids: list[str] = field(default_factory=list)
    #: How many cards each written note gained.
    counts: dict[str, int] = field(default_factory=dict)
    spend: Spend | None = None
    stopped: str | None = None
    committed: bool = False
    log: Path | None = None


def system_prompt(taxonomy: Taxonomy) -> str:
    return PROMPT.read_text(encoding="utf-8").format(outcome_label=taxonomy.labels.outcome).strip()


def build_prompt(taxonomy: Taxonomy, unit: Unit, outcome_id: str, body: str, passages: list[Passage], per_outcome: int) -> str:
    """The per-outcome material: statement, note as it stands, passages."""
    outcome = taxonomy.outcome(outcome_id)
    labels = taxonomy.labels
    prose = sorted((p for p in passages if not p.is_exhibit), key=lambda p: p.chunk.id)
    parts = [
        f"# {labels.outcome} {outcome_id}\n",
        f"{labels.unit} {unit.id}: {unit.title}\n",
        f"Statement: {outcome.statement if outcome else ''}\n",
        f"Write up to {per_outcome} essay card(s).\n",
        "\n## The note as it stands\n",
        body.strip() + "\n",
        f"\n## Passages filed under this {labels.outcome} ({len(prose)})\n",
        *([p.render() for p in prose] or ["(none filed; write from the note)\n"]),
    ]
    return "\n".join(parts)


def _block_text(lines: list[str]) -> str:
    return "```card\n" + "\n".join(line.rstrip() for line in lines).strip("\n") + "\n```"


def _question_key(card) -> str:
    """What makes two essay blocks the same card: the question, spacing and case aside."""
    return " ".join(card.fields.get("Q", "").split()).casefold()


def _essay_blocks(reply: str, outcome_id: str, per_outcome: int, report: EssayReport) -> list[str]:
    """The valid essay blocks of a reply, at most `per_outcome`; the rest are reported.

    The reply is every assistant turn joined, so a model that drafts and then
    revises sends both, and its real answer is last (as `extract_note_body`
    reads it). So a later block asking the same question replaces an earlier
    one, and the cap keeps the last blocks, not the first.
    """
    valid: dict[str, tuple[int, str]] = {}
    blocks = find_card_blocks(reply)
    if not blocks:
        report.skipped.append((outcome_id, "the reply held no card blocks"))
    for number, block in enumerate(blocks, start=1):
        try:
            card = parse_card(block)
        except CardError as exc:
            report.skipped.append((outcome_id, f"block {number} thrown away: {exc}"))
            continue
        if card.type != "essay":
            report.skipped.append((outcome_id, f"block {number} thrown away: a {card.type} card, not an essay"))
            continue
        if card.id is not None:
            report.skipped.append((outcome_id, f"block {number} thrown away: carries an id; ids are assigned by the tooling"))
            continue
        key = _question_key(card)
        if key in valid:
            earlier = valid.pop(key)[0]
            report.skipped.append((outcome_id, f"block {earlier} thrown away: block {number} asks the same question later"))
        valid[key] = (number, _block_text(block.lines))
    ordered = list(valid.values())  # in order of each question's last appearance
    for number, _ in ordered[:-per_outcome]:
        report.skipped.append((outcome_id, f"block {number} thrown away: beyond --per-outcome {per_outcome}, which keeps the last"))
    return [text for _, text in ordered[-per_outcome:]]


def draft_unit(
    root: Path, unit_id: str, compiler: Compiler, *, spend: Spend, note_budget_usd: float,
    outcome_ids: list[str] | None = None, per_outcome: int = DEFAULT_PER_OUTCOME,
    only_reviewed: bool = False, commit: bool = True,
) -> EssayReport:
    """Ask the model for essay cards for every eligible outcome note of a unit.

    A note is eligible when it is not `empty`, carries no essay card yet and,
    with `only_reviewed`, has been reviewed. The run stops before the call
    that could take it past the spend ceiling; what was written is kept.
    """
    taxonomy = read_taxonomy(root)
    if taxonomy is None:
        raise EssayError("no taxonomy loaded; run `textbook taxonomy load` first")
    unit = taxonomy.unit(unit_id)
    if unit is None:
        raise EssayError(f"unit {unit_id!r} is not in the taxonomy")
    wanted = outcome_ids or list(unit.outcomes)
    stray = [o for o in wanted if o not in unit.outcomes]
    if stray:
        raise EssayError(f"not outcomes of {unit_id}: {', '.join(stray)}")
    if per_outcome < 1:
        raise EssayError(f"--per-outcome must be at least 1, not {per_outcome}")

    by_outcome, _ = passages_for_unit(root, unit_id)
    system = system_prompt(taxonomy)
    report = EssayReport(unit=unit_id, spend=spend)
    outcomes_dir = root / TYPED_DIRS["outcome"]
    written_paths: set[Path] = set()

    for oid in wanted:
        path = outcomes_dir / f"{oid}.md"
        if not path.is_file():
            report.skipped.append((oid, "no note file"))
            continue
        text = path.read_text(encoding="utf-8")
        try:
            note = parse_note(text)
        except NoteError as exc:
            report.skipped.append((oid, f"the note is invalid: {exc}"))
            continue
        status = getattr(note.meta, "status", None)
        if status == "empty":
            report.skipped.append((oid, "empty: there is nothing to write questions from"))
            continue
        if only_reviewed and status != "reviewed":
            report.skipped.append((oid, f"status {status}; only reviewed notes were asked for"))
            continue
        if any(card.type == "essay" for card in note.cards):
            report.skipped.append((oid, "already has an essay card"))
            continue
        if get_section(note.body, "Cards") is None:
            report.skipped.append((oid, "the note has no Cards section"))
            continue
        try:
            spend.check_budget(note_budget_usd)
        except SpendExceeded as exc:
            report.stopped = str(exc)
            break

        passages = by_outcome.get(oid, [])
        request = CompileRequest(
            outcome_id=oid, system=system,
            prompt=build_prompt(taxonomy, unit, oid, drop_footer(note.body), passages, per_outcome),
            budget_usd=min(note_budget_usd, max(spend.ceiling_usd - spend.spent_usd, 0.0)),
        )
        response = compiler.compile(request)
        spend.record_cost(response.cost_usd)

        blocks = _essay_blocks(response.body, oid, per_outcome, report)
        if not blocks:
            continue
        # A formula the model wrote is trusted only when a verified passage
        # says the same; the rest are marked, exactly as compile marks them.
        from textbook.formulas import verify

        addition = verify("\n\n".join(blocks), trusted_formulas(passages))
        cards = get_section(note.body, "Cards") or ""
        body = set_section(note.body, "Cards", (cards.rstrip() + "\n\n" if cards.strip() else "") + addition)
        try:
            write_note(path, swap_body(text, body), root=root)
        except WriteRefused as exc:
            report.skipped.append((oid, f"refused by the write gate: {exc}"))
            continue
        report.written.append(oid)
        report.counts[oid] = len(blocks)
        written_paths.add(path.resolve())

    if report.written:
        cards_report = compile_cards(root)
        report.problems = list(cards_report.problems)
        report.card_ids = [cid for p, cid in cards_report.assigned if p.resolve() in written_paths]

    lines = [f"{oid}: {report.counts[oid]} essay card(s) written" for oid in report.written]
    lines += [f"{oid}: skipped — {reason}" for oid, reason in report.skipped]
    lines += [f"card ids not assigned: {p.message}" for p in report.problems]
    lines.append(f"spend ${spend.spent_usd:.4f} of ${spend.ceiling_usd:.2f} over {spend.calls} call(s)")
    if report.stopped:
        lines.append(f"STOPPED: {report.stopped}")
    report.log = append_log(root, "essays", unit_id, lines)
    if commit and report.written:
        total = sum(report.counts.values())
        report.committed = commit_vault(root, f"Essays {unit_id}: {total} card(s) in {len(report.written)} note(s)")
    return report
