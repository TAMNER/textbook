"""The concept queue: what a deferred compile run leaves, and the drain.

`ensure_concept` greps before it creates, so two runs proposing one idea at
the same moment both create it. Deferred mode moves that grep out of the
parallel part of the build and into a single pass, and these tests are about
the two halves meeting: what a deferred run must not touch, and what the
drain must put back.
"""

from pathlib import Path

import pytest

from textbook.cli import main
from textbook.compile import compile_unit
from textbook.concepts import ConceptProposal
from textbook.ingest import ingest
from textbook.lint import lint_vault
from textbook.model import CompileResponse, Spend
from textbook.notes import parse_note
from textbook.queue import QueuedNote, apply_queue, queue_note, read_queue
from textbook.tag import tag_document
from tests.test_compile import UNIT, A, git, snapshot
from tests.test_tag import LabelFake

FIXTURES = Path(__file__).parent / "fixtures"
MD = FIXTURES / "readings" / "allocating-jars.md"

#: The concept the fake proposes, and the link that justifies proposing it.
PROPOSED = "Jar drift"
LINK = f"- [[{PROPOSED}]] — see-also: the idea this note leans on"


class ProposingFake:
    """Writes a short note that links to a concept it proposes below it —
    the shape the whole queue exists for."""

    def compile(self, request):
        body = (
            "## In plain words\n\nTwo jars, and the weights move.\n\n"
            "## Key points\n\n- The far jar grows faster.\n\n"
            f"## Links\n{LINK}\n\n## Cards\n"
        )
        reply = (
            f"```markdown\n{body}```\n\n"
            f"```concept\ntitle: {PROPOSED}\nlevel: 3\n"
            "Weights move as one jar grows faster than the other.\n```\n"
        )
        return CompileResponse(body=reply, cost_usd=0.10)


@pytest.fixture
def vault(tmp_path):
    root = tmp_path / "v"
    main(["init", str(root)])
    main(["taxonomy", "load", str(root), str(FIXTURES / "smoke-outline.txt"), "--format", "syllabus"])
    main(["index", str(root)])
    git(root, "init", "-q")
    git(root, "-c", "user.name=t", "-c", "user.email=t@example.com", "add", "-A")
    git(root, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "skeleton")
    doc = ingest(root, MD, unit=UNIT, source="fixture").doc_id
    tag_document(root, doc, LabelFake(), spend=Spend(1.0, 2.0, 10.0))
    return root


def deferred_run(root, **kw):
    return compile_unit(
        root, UNIT, ProposingFake(), spend=Spend(ceiling_usd=5.0, price_in=5.0, price_out=25.0),
        note_budget_usd=0.75, defer=True, **kw,
    )


def links_of(root: Path, outcome_id: str) -> list[str]:
    note = parse_note((root / "outcomes" / f"{outcome_id}.md").read_text(encoding="utf-8"))
    return [link.target for link in note.links]


# -- what a deferred run does and does not touch ------------------------------

def test_a_deferred_run_writes_notes_and_leaves_concepts_untouched(vault):
    concepts_before = {k: v for k, v in snapshot(vault).items() if k.startswith("concepts/")}
    index_before = (vault / "index.md").read_bytes()

    report = deferred_run(vault)

    assert [r.action for r in report.results] == ["compiled"] * 4
    assert {k: v for k, v in snapshot(vault).items() if k.startswith("concepts/")} == concepts_before
    assert (vault / "index.md").read_bytes() == index_before
    assert not report.index_changed and not report.committed
    assert {entry.note for _, entry in read_queue(vault)} == {f"{UNIT}{c}" for c in "abcd"}


def test_the_queue_carries_the_link_the_deferred_concept_cost_the_note(vault):
    """Compile drops a link to a note that does not exist, so deferring a
    concept strips the link that justified it. The queue keeps the line."""
    deferred_run(vault)

    assert links_of(vault, A) == []
    (_, entry) = next((p, e) for p, e in read_queue(vault) if e.note == A)
    assert [p.title for p in entry.proposals] == [PROPOSED]
    assert entry.pending_links == [LINK]


# -- the drain ----------------------------------------------------------------

def test_the_drain_creates_each_concept_once_and_puts_the_links_back(vault):
    deferred_run(vault)

    report = apply_queue(vault)

    assert report.created == [PROPOSED]  # four notes proposed it; one note exists
    assert (vault / "concepts" / f"{PROPOSED}.md").is_file()
    assert sorted(report.linked) == [f"{UNIT}{c}" for c in "abcd"]
    assert links_of(vault, A) == [PROPOSED]
    assert read_queue(vault) == []
    main(["index", str(vault)])
    assert lint_vault(vault).ok


def test_two_deferred_runs_proposing_one_concept_make_one_note(vault):
    """The race the queue exists to remove: two runs, one idea. Drained
    together, `ensure_concept` sees the second proposal after the first has
    landed, and appends instead of forking."""
    proposal = ConceptProposal(PROPOSED, 3, "Weights move as one jar grows faster.")
    other = ConceptProposal("jar  drift", 3, "A second run's words for the same idea.")
    queue_note(vault, QueuedNote(note=A, unit=UNIT, proposals=[proposal], pending_links=[LINK]))
    queue_note(vault, QueuedNote(note=f"{UNIT}b", unit=UNIT, proposals=[other], pending_links=[]))

    report = apply_queue(vault)

    assert len(list((vault / "concepts").glob("*.md"))) == 1
    assert report.created == [PROPOSED] and report.appended == [PROPOSED]
    text = (vault / "concepts" / f"{PROPOSED}.md").read_text(encoding="utf-8")
    assert "Weights move" in text and "A second run's words" in text


def test_a_drain_of_an_empty_queue_changes_nothing(vault):
    before = snapshot(vault)
    report = apply_queue(vault)
    assert not report.changed and report.drained == 0
    assert snapshot(vault) == before


def test_a_second_drain_changes_nothing(vault):
    deferred_run(vault)
    apply_queue(vault)
    before = snapshot(vault)

    report = apply_queue(vault)

    assert not report.changed and report.drained == 0
    assert snapshot(vault) == before


def test_the_drain_never_takes_a_note_past_five_links(vault):
    """The cap is the note contract's, not the queue's: a deferred run may
    not produce a note a direct run would have been refused."""
    for name in ("Filler one", "Filler two"):
        (vault / "concepts" / f"{name}.md").write_text(
            "---\ntype: concept\nlevels: [3]\naliases: []\n---\n\n## Level 3\n\nAn invented filler.\n\n## Links\n",
            encoding="utf-8",
        )
    deferred_run(vault)
    path = vault / "outcomes" / f"{A}.md"
    budget = [f"- [[{UNIT}{c}]] — see-also: filling the budget" for c in "bcd"]
    budget += [f"- [[{name}]] — see-also: filling the budget" for name in ("Filler one", "Filler two")]
    text = path.read_text(encoding="utf-8").replace(
        "## Links\n", "## Links\n" + "\n".join(budget) + "\n", 1
    )
    path.write_text(text, encoding="utf-8")

    apply_queue(vault)

    assert len(links_of(vault, A)) == 5
    assert PROPOSED not in links_of(vault, A)
    main(["index", str(vault)])
    assert lint_vault(vault).ok


def test_a_proposal_matching_an_existing_concept_appends_a_level_section(vault):
    (vault / "concepts" / "Jar Drift.md").write_text(
        "---\ntype: concept\nlevels: [1]\naliases: []\n---\n\n## Level 1\n\nEarly words.\n\n## Links\n",
        encoding="utf-8",
    )
    deferred_run(vault)

    report = apply_queue(vault)

    assert report.created == [] and report.appended == ["Jar Drift"]
    text = (vault / "concepts" / "Jar Drift.md").read_text(encoding="utf-8")
    assert "## Level 1" in text and "## Level 3" in text
    # The link is spelt the way the note is named, not the way it was proposed.
    assert links_of(vault, A) == ["Jar Drift"]


def test_the_cap_on_new_concepts_counts_across_a_units_notes(vault):
    for index, letter in enumerate("abcd"):
        queue_note(vault, QueuedNote(
            note=f"{UNIT}{letter}", unit=UNIT,
            proposals=[ConceptProposal(f"Idea {index}", 3, f"The {index}th invented idea.")],
        ))

    report = apply_queue(vault, max_new_concepts=2)

    assert len(report.created) == 2 and len(report.over_cap) == 2
    assert len(list((vault / "concepts").glob("*.md"))) == 2
    assert read_queue(vault) == []


def test_each_unit_in_the_queue_gets_its_own_cap(vault):
    # A fan-out drains many modules at once; one shared cap would give the
    # whole build what a single direct compile run is allowed.
    for index, unit in enumerate(["U-A", "U-A", "U-B", "U-B"]):
        queue_note(vault, QueuedNote(
            note=f"{unit}{index}", unit=unit,
            proposals=[ConceptProposal(f"Idea {index}", 3, f"The {index}th invented idea.")],
        ))

    report = apply_queue(vault, max_new_concepts=1)

    assert report.created == ["Idea 0", "Idea 2"]
    assert report.over_cap == ["Idea 1", "Idea 3"]


def test_cli_drains_and_reports(vault, capsys):
    deferred_run(vault)

    assert main(["concepts", "apply", str(vault)]) == 0

    out = capsys.readouterr().out
    assert f"created   concepts/{PROPOSED}.md" in out and "4 of 4 queued entr" in out
    assert "concepts-apply" in (vault / "log.md").read_text(encoding="utf-8")
