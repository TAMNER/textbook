"""`textbook essays draft`: essay cards appended to outcome notes, through an injected compiler.

Every compiler here is a fake; nothing calls a model. The vault is the
fixture vault copied to a temporary directory: one draft note (01a), one
reviewed note (01b) and one empty skeleton (01c).
"""

import shutil
from pathlib import Path

import pytest

from textbook.cardlist import read_cards_json
from textbook.cli import build_parser, main
from textbook.compile import compile_unit
from textbook.essays import EssayError, draft_unit, system_prompt
from textbook.index import write_index
from textbook.lint import lint_vault
from textbook.log import LOG_PATH
from textbook.model import CompileRequest, CompileResponse, Spend
from textbook.notes import parse_note
from textbook.taxonomy import read_taxonomy
from textbook.write import split_frontmatter
from tests.test_compile import SentenceFake
from tests.test_compile import vault as compiled_vault  # noqa: F401  (a pytest fixture)

FIXTURE = Path(__file__).parent / "fixtures" / "vault"
UNIT = "L3-NAV-01"
A, B, C = (f"{UNIT}{c}" for c in "abc")

GOOD_1 = """```card
type: essay
Q: Discuss two reasons a foul stream costs more than a headwind of the same speed.
Marks: 4
A: A headwind slows the boat through the water, but the boat still moves over the
   ground. A foul stream moves the water itself backwards, so speed over ground falls
   by the whole stream rate.
Rubric:
- 2 | States that the stream moves the water the boat sits in
- 2 | States that speed over ground falls by the full stream rate
```"""

GOOD_2 = """```card
type: essay
Q: Justify leaving at slack water before a fair stream rather than at a fixed hour.
Marks: 3
A: Slack before a fair stream gives the longest run with the stream behind the boat,
   and every hour of fair stream adds its rate to the speed over ground.
Rubric:
- 1 | Names slack water as the start of the fair stream
- 2 | Explains that each fair hour adds the stream rate to speed over ground
```"""

BAD_SUM = """```card
type: essay
Q: Determine how far a five-knot boat goes in two hours against a two-knot stream.
Marks: 4
A: Speed over ground is three knots, so six miles.
Rubric:
- 1 | Subtracts the stream from boat speed
- 1 | Multiplies by the time
```"""


class CardsFake:
    """Returns the blocks it was built with, wrapped in a little prose."""

    def __init__(self, *blocks: str, cost: float = 0.10):
        self.blocks = blocks
        self.cost = cost
        self.requests: list[CompileRequest] = []

    def compile(self, request: CompileRequest) -> CompileResponse:
        self.requests.append(request)
        return CompileResponse(body="Here are the cards.\n\n" + "\n\n".join(self.blocks) + "\n", cost_usd=self.cost)


@pytest.fixture
def vault(tmp_path):
    root = tmp_path / "vault"
    shutil.copytree(FIXTURE, root)
    return root


def spend(ceiling: float = 5.0) -> Spend:
    return Spend(ceiling_usd=ceiling, price_in=5.0, price_out=25.0)


def run(root, compiler, **kw):
    return draft_unit(
        root, kw.pop("unit", UNIT), compiler, spend=kw.pop("spend", spend()),
        note_budget_usd=kw.pop("budget", 0.50), commit=kw.pop("commit", False), **kw,
    )


def outcome(root: Path, oid: str) -> Path:
    return root / "outcomes" / f"{oid}.md"


def essays_in(root: Path, oid: str):
    return [c for c in parse_note(outcome(root, oid).read_text(encoding="utf-8")).cards if c.type == "essay"]


def test_two_valid_blocks_are_appended_under_cards_and_get_ids(vault):
    before = outcome(vault, B).read_text(encoding="utf-8")
    report = run(vault, CardsFake(GOOD_1, GOOD_2), outcome_ids=[B])
    after = outcome(vault, B).read_text(encoding="utf-8")

    assert report.written == [B]
    assert split_frontmatter(after)[0] == split_frontmatter(before)[0]  # byte for byte
    note = parse_note(after)
    assert note.meta.status == "reviewed"
    essays = [c for c in note.cards if c.type == "essay"]
    assert len(essays) == 2 and all(c.section == "Cards" for c in essays)
    assert [c.fields["Marks"] for c in essays] == ["4", "3"]
    assert all(c.id for c in essays)
    assert sorted(report.card_ids) == sorted(c.id for c in essays)
    # The card that was there first is still first, untouched.
    assert note.cards[0].id == "fixture-calc-0001"
    entries = {e["id"]: e for e in read_cards_json(vault)}
    assert all(entries[c.id]["type"] == "essay" and entries[c.id]["marks"] for c in essays)


def test_a_block_whose_rubric_does_not_sum_is_skipped_and_not_written(vault):
    report = run(vault, CardsFake(BAD_SUM, GOOD_1), outcome_ids=[B])
    assert report.written == [B]
    assert len(essays_in(vault, B)) == 1
    assert any(oid == B and "rubric sums to 2, Marks says 4" in reason for oid, reason in report.skipped)
    assert "Determine how far" not in outcome(vault, B).read_text(encoding="utf-8")


def test_a_note_with_only_invalid_blocks_is_left_byte_for_byte(vault):
    before = outcome(vault, B).read_bytes()
    report = run(vault, CardsFake(BAD_SUM), outcome_ids=[B])
    assert report.written == []
    assert outcome(vault, B).read_bytes() == before


def test_a_note_that_already_has_an_essay_is_skipped_without_a_call(vault):
    path = outcome(vault, B)
    # Under Cards, before the footer.
    path.write_text(path.read_text(encoding="utf-8").replace("## Navigation", GOOD_2 + "\n\n## Navigation", 1), encoding="utf-8")
    assert len(essays_in(vault, B)) == 1
    fake = CardsFake(GOOD_1)
    report = run(vault, fake, outcome_ids=[B])
    assert fake.requests == [] and report.written == []
    assert any(oid == B and "already has an essay card" in reason for oid, reason in report.skipped)


def test_only_reviewed_skips_a_draft_note(vault):
    fake = CardsFake(GOOD_1)
    report = run(vault, fake, only_reviewed=True)
    assert [r.outcome_id for r in fake.requests] == [B]
    assert report.written == [B]
    assert essays_in(vault, A) == []
    assert any(oid == A and "draft" in reason for oid, reason in report.skipped)


def test_an_empty_note_is_skipped(vault):
    fake = CardsFake(GOOD_1)
    report = run(vault, fake)
    assert [r.outcome_id for r in fake.requests] == [A, B]
    assert report.written == [A, B]
    assert essays_in(vault, C) == []
    assert any(oid == C and "empty" in reason for oid, reason in report.skipped)


def test_per_outcome_caps_the_cards_kept_and_keeps_the_last(vault):
    # A model that reconsiders puts its real answer last, so the cap keeps
    # the last blocks of the reply, not the first.
    fake = CardsFake(GOOD_1, GOOD_2)
    report = run(vault, fake, outcome_ids=[B], per_outcome=1)
    assert "up to 1 essay card" in fake.requests[0].prompt
    assert [c.fields["Marks"] for c in essays_in(vault, B)] == ["3"]
    assert report.written == [B]
    assert any(oid == B and "block 1" in reason and "per-outcome" in reason for oid, reason in report.skipped)


REVISED_1 = GOOD_1.replace("Marks: 4", "Marks: 5").replace("- 2 | States that speed", "- 3 | States that speed")


def test_a_revised_block_replaces_its_draft(vault):
    # AgentCompiler joins every assistant turn, so a draft and its revision
    # both arrive; the same question asked twice keeps only the later one.
    reply = "Draft:\n\n" + GOOD_1 + "\n\nOn reflection, better:\n\n" + REVISED_1
    report = run(vault, CardsFake(reply), outcome_ids=[B], per_outcome=2)
    essays = essays_in(vault, B)
    assert [c.fields["Marks"] for c in essays] == ["5"]
    assert report.counts[B] == 1
    assert any(oid == B and "block 1" in reason and "block 2" in reason for oid, reason in report.skipped)
    assert lint_vault(vault).ok


def test_an_identical_block_twice_is_written_once(vault):
    report = run(vault, CardsFake(GOOD_1, GOOD_1), outcome_ids=[B], per_outcome=2)
    assert len(essays_in(vault, B)) == 1
    assert report.counts[B] == 1
    assert any(oid == B and "block 1" in reason for oid, reason in report.skipped)


def test_a_revision_with_per_outcome_one_keeps_the_final_answer(vault):
    reply = "Draft:\n\n" + GOOD_1 + "\n\nOn reflection, better:\n\n" + REVISED_1
    run(vault, CardsFake(reply), outcome_ids=[B], per_outcome=1)
    assert [c.fields["Marks"] for c in essays_in(vault, B)] == ["5"]


def test_a_ceiling_too_small_for_one_note_stops_before_calling_the_model(vault):
    before = outcome(vault, A).read_bytes()
    fake = CardsFake(GOOD_1)
    report = run(vault, fake, spend=spend(ceiling=0.10), budget=0.50)
    assert fake.requests == []
    assert report.stopped and "ceiling $0.10" in report.stopped
    assert report.written == []
    assert outcome(vault, A).read_bytes() == before
    assert "STOPPED" in (vault / LOG_PATH).read_text(encoding="utf-8")


def test_lint_passes_the_footer_is_intact_and_the_index_is_not_stale(vault):
    footer = outcome(vault, A).read_text(encoding="utf-8").split("## Navigation", 1)[1]
    run(vault, CardsFake(GOOD_1, GOOD_2))
    text = outcome(vault, A).read_text(encoding="utf-8")
    assert text.split("## Navigation", 1)[1] == footer
    assert text.index("Discuss two reasons") < text.index("## Navigation")
    report = lint_vault(vault)
    assert report.ok, report.problems
    assert write_index(vault, read_taxonomy(vault)) == []


def test_one_log_entry_per_run(vault):
    run(vault, CardsFake(GOOD_1))
    log = (vault / LOG_PATH).read_text(encoding="utf-8")
    assert log.count(f" essays {UNIT}\n") == 1
    assert f"- {A}: 1 essay card(s) written" in log


def test_the_request_carries_the_statement_and_the_note_but_not_its_footer(vault):
    fake = CardsFake(GOOD_1)
    run(vault, fake, outcome_ids=[A])
    (request,) = fake.requests
    assert "Statement: Explain why a tidal stream changes a passage plan" in request.prompt
    assert "Wind slows you; tide moves the ground under you." in request.prompt
    assert "do not edit" not in request.prompt  # the generated footer is left out
    assert "up to 2 essay card" in request.prompt
    assert request.system == system_prompt(read_taxonomy(vault))
    assert request.budget_usd == 0.50


def test_the_request_carries_source_passages(compiled_vault):
    compile_unit(compiled_vault, "L3-SM-01", SentenceFake(), spend=spend(), note_budget_usd=0.5, commit=False)
    fake = CardsFake(GOOD_1)
    report = draft_unit(compiled_vault, "L3-SM-01", fake, spend=spend(), note_budget_usd=0.5,
                        outcome_ids=["L3-SM-01a"], commit=False)
    (request,) = fake.requests
    assert "### Passage " in request.prompt
    assert report.written == ["L3-SM-01a"]
    assert lint_vault(compiled_vault).ok


def test_system_prompt_is_formatted_and_forbids_ids():
    from textbook.taxonomy import Labels

    class Tax:
        labels = Labels(level="Level", topic="Topic", unit="Lesson", outcome="Objective")

    text = system_prompt(Tax())
    assert "{outcome_label}" not in text and "Objective" in text
    assert "type: essay" in text and "`id:`" in text
    assert "\nid:" not in text  # the example block carries no id line


def test_refuses_an_unknown_unit_or_outcome(vault):
    with pytest.raises(EssayError, match="not in the taxonomy"):
        run(vault, CardsFake(GOOD_1), unit="L3-NAV-09")
    with pytest.raises(EssayError, match="not outcomes of"):
        run(vault, CardsFake(GOOD_1), outcome_ids=["L3-NAV-02a"])


def test_cli_drafts_and_prints_the_run(vault, capsys, monkeypatch):
    monkeypatch.setattr("textbook.model.AgentCompiler", lambda root, model, effort: CardsFake(GOOD_1))
    assert main(["essays", "draft", str(vault), "--unit", UNIT, "--ceiling", "5", "--no-commit"]) == 0
    out = capsys.readouterr().out
    assert f"written    {A}" in out and f"skipped    {C}" in out
    assert "2 note(s) written" in out and "not committed" in out
    assert len(essays_in(vault, A)) == 1


def test_cli_parser_defaults():
    args = build_parser().parse_args(["essays", "draft", ".", "--unit", UNIT, "--ceiling", "1"])
    assert args.per_outcome == 2 and args.only_reviewed is False and args.outcome is None
