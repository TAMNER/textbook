"""The merge pass, end to end, through `compile_unit` on two invented sources.

The compiler is a fake standing in for the agent: it returns canned notes
in the implementer's own words, one per outcome, and proposes concept notes
in fenced ```concept blocks. When the passages it is shown come from both
sources it writes a Discrepancies section on the one outcome where the two
fixture readings disagree (which rebalancing rule is cheaper), and nowhere
else. Everything after the reply — concept creation, the merge, the write
gate, the links — is the real code path.
"""

import hashlib
import re
from pathlib import Path

import pytest

from textbook.cli import main
from textbook.compile import compile_unit
from textbook.concepts import find_concept
from textbook.ingest import ingest
from textbook.lint import lint_vault
from textbook.model import CompileRequest, CompileResponse, Spend, TagRequest, TagResponse, Usage
from textbook.notes import parse_note
from textbook.tag import read_labels, tag_document
from textbook.write import get_section

FIXTURES = Path(__file__).parent / "fixtures"
EVALS = Path(__file__).parent.parent / "evals"
FIRST = FIXTURES / "readings" / "allocating-jars.md"
SECOND = FIXTURES / "readings" / "jar-method-notes.md"
UNIT = "L3-SM-01"
A, B, C, D = (f"{UNIT}{c}" for c in "abcd")

#: First words of each chunk's text in each reading, so the tagging fake can
#: recognise a chunk without depending on the document id.
SNIPPETS = {
    FIRST.name: {
        "0001:01": "An invented reading", "0002:01": "Imagine an investor", "0003:01": "The split is a decision",
        "0004:01": "One jar would force", "0005:01": "The rainy-day jar is sized", "0006:01": "If the investor knows",
        "0007:01": "When she does not know", "0008:01": "The growth jar drifts", "0009:01": "Rebalance on a fixed date",
        "0010:01": "Rebalance whenever", "0011:01": "Suppose the split", "0012:01": "The total is now",
        "0013:01": "Under a five-point", "0014:01": "Two jars separate",
    },
    SECOND.name: {
        "0001:01": "A second invented reading", "0002:01": "The jar method starts", "0003:01": "The near jar is sized",
        "0004:01": "Growth makes the far jar", "0005:01": "Take a plan of 30 percent", "0006:01": "Sort money by when",
    },
}
LABELS = {FIRST.name: EVALS / "tagging-smoke.jsonl", SECOND.name: EVALS / "tagging-smoke-second.jsonl"}


class LabelFake:
    """The perfect tagger for both readings, answering from the hand labels."""

    def tag(self, request: TagRequest) -> TagResponse:
        for name, snippets in SNIPPETS.items():
            labels = {l.chunk: l.outcomes for l in read_labels(LABELS[name])}
            for suffix, outcomes in labels.items():
                if snippets[suffix] in request.text:
                    return TagResponse(tuple(outcomes), not outcomes, "labelled", Usage(300, 30))
        return TagResponse((), True, "no label", Usage(300, 30))


PLAIN = {
    A: ("Money you may need soon and money you will not touch for years want different rules, so they live in different jars.",
        "- The near jar holds what might be spent within a couple of years.\n- The far jar is the remainder, and it is invested."),
    B: ("The sooner the money is needed, the bigger the near jar, because there is less time to recover from a fall.",
        "- Horizon decides the jar.\n- Not knowing the horizon counts as a near need."),
    C: ("A calendar rule rebalances on a date; a threshold rule rebalances when the drift passes a band.",
        "- Calendar: simple, blind between dates.\n- Threshold: reacts to drift, needs watching."),
    D: ("Growth in one jar shifts both weights even when nothing is moved.",
        "- Weight is a jar's value over the total.\n- 3,000 and 8,400 give 26 and 74 percent."),
}
CONCEPT_OF = {A: "Two jars", B: "two jars", C: "Rebalancing", D: "rebalancing"}
CONCEPT_TEXT = {
    A: "Near money and far money kept apart so each can follow its own rule.",
    B: "A need with unknown timing counts as near.",
    C: "Moving money between the jars to restore the planned split.",
    D: "Drift is what rebalancing undoes; weights move even when nothing is moved.",
}
DISCREPANCY = (
    "The first reading calls the calendar rule the cheap one because it needs no monitoring and "
    "counts the threshold rule's attention as its cost. The second reading counts trades instead: "
    "the calendar rule trades on every date and the threshold rule only on large drift, so it calls "
    "the threshold rule cheaper in money and recommends it with a wide band."
)


class ScriptedCompiler:
    """Canned notes; a Discrepancies section on C only when both sources are
    in the passages; a concept proposal per note; six links when asked to
    misbehave."""

    def __init__(self, six_links_on: str | None = None):
        self.six_links_on = six_links_on
        self.requests: list[CompileRequest] = []

    def compile(self, request: CompileRequest) -> CompileResponse:
        self.requests.append(request)
        oid = request.outcome_id
        sources = set(re.findall(r"^Source: (\S+) ·", request.prompt, re.MULTILINE))
        plain, points = PLAIN[oid]
        concept = CONCEPT_OF[oid]
        if len(sources) > 1:
            points += "\n- Both sources size the near jar first." if oid == A else ""
        body = f"## In plain words\n\n{plain}\n\n## Key points\n\n{points}\n\n"
        if oid == C and len(sources) > 1:
            body += f"## Discrepancies\n\n{DISCREPANCY}\n\n"
        links = [f"- [[{concept}]] — see-also: the idea this outcome turns on"]
        if oid == self.six_links_on:
            links += [f"- [[{o}]] — see-also: sibling" for o in (A, B, C, D) if o != oid]
            links += ["- [[L3-SM-01]] — see-also: the unit", "- [[Two jars]] — see-also: one more"]
        body += "## Links\n" + "\n".join(links) + "\n\n## Cards\n"
        reply = (
            f"```markdown\n{body}```\n\n```concept\ntitle: {concept}\n{CONCEPT_TEXT[oid]}\n```\n"
        )
        return CompileResponse(body=reply, cost_usd=0.10)


def snapshot(root: Path) -> dict[str, str]:
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*.md")) if ".git/" not in str(p)
    }


def ingest_and_tag(root: Path, reading: Path, source: str) -> str:
    doc = ingest(root, reading, unit=UNIT, source=source).doc_id
    tag_document(root, doc, LabelFake(), spend=Spend(1.0, 2.0, 10.0))
    return doc


def compile_all(root: Path, compiler=None):
    return compile_unit(
        root, UNIT, compiler or ScriptedCompiler(),
        spend=Spend(ceiling_usd=5.0, price_in=5.0, price_out=25.0), note_budget_usd=0.5, commit=False,
    )


@pytest.fixture
def vault(tmp_path):
    root = tmp_path / "v"
    main(["init", str(root)])
    main(["taxonomy", "load", str(root), str(FIXTURES / "smoke-outline.txt"), "--format", "syllabus"])
    ingest_and_tag(root, FIRST, "jars")
    return root


def notes_of(root: Path):
    return {oid: parse_note((root / "outcomes" / f"{oid}.md").read_text(encoding="utf-8")) for oid in (A, B, C, D)}


def test_second_source_yields_one_note_per_outcome_with_discrepancies_only_where_they_disagree(vault):
    first = compile_all(vault)
    assert [r.action for r in first.results] == ["compiled"] * 4
    for note in notes_of(vault).values():
        assert note.meta.sources == ["jars"]
        assert get_section(note.body, "Discrepancies") is None

    ingest_and_tag(vault, SECOND, "notes")
    second = compile_all(vault)
    assert [r.action for r in second.results] == ["compiled"] * 4, "every note's inputs changed"
    notes = notes_of(vault)
    assert len(list((vault / "outcomes").glob("*.md"))) == 4
    for oid, note in notes.items():
        assert note.meta.sources == ["jars", "notes"], oid
        assert note.meta.status == "draft"
        assert any(p.startswith("jar-method-notes-") for p in note.meta.provenance)
    with_discrepancies = [oid for oid, n in notes.items() if get_section(n.body, "Discrepancies") is not None]
    assert with_discrepancies == [C]
    assert "calls the threshold rule cheaper" in get_section(notes[C].body, "Discrepancies")
    report = lint_vault(vault)
    assert report.problems == [] and report.dangling == [] and report.orphans == []


def test_a_concept_named_by_two_outcomes_exists_once_with_links_from_both(vault):
    report = compile_all(vault)
    assert sorted(p.stem for p in (vault / "concepts").glob("*.md")) == ["Rebalancing", "Two jars"]
    assert find_concept(vault, "TWO JARS") == vault / "concepts" / "Two jars.md"
    by_outcome = {r.outcome_id: r.concepts for r in report.results}
    assert by_outcome[A] == ["Two jars"] and by_outcome[B] == ["Two jars"]  # created, then appended to
    notes = notes_of(vault)
    for oid in (A, B):
        assert [l.target for l in notes[oid].links] == ["Two jars"]
    for oid in (C, D):
        assert [l.target for l in notes[oid].links] == ["Rebalancing"]
    two_jars = parse_note((vault / "concepts" / "Two jars.md").read_text(encoding="utf-8"))
    assert two_jars.meta.levels == [3]
    level_3 = get_section(two_jars.body, "Level 3")
    assert CONCEPT_TEXT[A] in level_3 and CONCEPT_TEXT[B] in level_3
    assert level_3.count(CONCEPT_TEXT[A]) == 1
    assert lint_vault(vault).orphans == []


def test_a_sixth_link_is_refused_at_write_time_and_nothing_is_written(vault):
    before = (vault / "outcomes" / f"{C}.md").read_bytes()
    report = compile_all(vault, ScriptedCompiler(six_links_on=C))
    result = next(r for r in report.results if r.outcome_id == C)
    assert result.action == "refused" and "6 links, but a note may carry at most 5" in result.reason
    assert (vault / "outcomes" / f"{C}.md").read_bytes() == before
    assert {r.outcome_id: r.action for r in report.results if r.outcome_id != C} == {A: "compiled", B: "compiled", D: "compiled"}
    assert lint_vault(vault).problems == []


def test_new_concepts_are_capped_per_run_and_the_rest_reported(vault):
    report = compile_unit(
        vault, UNIT, ScriptedCompiler(), spend=Spend(5.0, 5.0, 25.0), note_budget_usd=0.5,
        commit=False, max_new_concepts=1,
    )
    assert sorted(p.stem for p in (vault / "concepts").glob("*.md")) == ["Two jars"]
    by_outcome = {r.outcome_id: r.concepts for r in report.results}
    assert by_outcome[C] == ["Rebalancing (not created: cap of 1 new concepts reached)"]
    assert {r.outcome_id: r.dropped_links for r in report.results}[C] == ["Rebalancing"]
    assert lint_vault(vault).problems == []


def test_rerunning_the_merge_pass_on_unchanged_input_changes_nothing(vault):
    compile_all(vault)
    ingest_and_tag(vault, SECOND, "notes")
    compile_all(vault)
    before = snapshot(vault)
    fake = ScriptedCompiler()
    report = compile_all(vault, fake)
    assert [r.action for r in report.results] == ["unchanged"] * 4
    assert fake.requests == [] and report.spend.calls == 0
    assert snapshot(vault) == before
    assert lint_vault(vault).problems == []
