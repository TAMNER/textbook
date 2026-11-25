"""`textbook tag`: chunks to outcomes, through an injected client.

The fakes below are the second adapter of the model seam. Nothing here
calls a model; the run against the real client is done by hand and scored
with `textbook eval tagging` against `evals/tagging-smoke.jsonl`.
"""

import json
from pathlib import Path

import pytest

from textbook.cli import main
from textbook.ingest import ingest
from textbook.lint import lint_vault
from textbook.model import (
    PARSE_FAILED, Spend, SpendExceeded, TagRequest, TagResponse, Usage, cost_usd, prices_for,
)
from textbook.tag import (
    TAG_ATTEMPTS, TAG_RETRY_WAIT, TagError, read_labels, read_tags, score_tags, system_prompt,
    tag_document, tag_one, tags_path,
)
from textbook.taxonomy import read_taxonomy

FIXTURES = Path(__file__).parent / "fixtures"
MD = FIXTURES / "readings" / "allocating-jars.md"
LABELS = Path(__file__).parents[1] / "evals" / "tagging-smoke.jsonl"
UNIT = "L3-SM-01"
A, B, C, D = (f"{UNIT}{c}" for c in "abcd")


class LabelFake:
    """Answers from the hand labels: the perfect tagger."""

    def __init__(self):
        self.labels = {l.chunk: l.outcomes for l in read_labels(LABELS)}
        self.requests: list[TagRequest] = []

    def tag(self, request: TagRequest) -> TagResponse:
        self.requests.append(request)
        # The chunk's node:nn suffix is in the section header line we send? No — find it by text.
        for suffix, outcomes in self.labels.items():
            if _SNIPPETS[suffix] in request.text:
                return TagResponse(tuple(outcomes), not outcomes, "labelled", Usage(300, 30))
        return TagResponse((), True, "no label", Usage(300, 30))


# First words of each chunk's own text, so the fake can recognise a chunk
# without depending on the document id.
_SNIPPETS = {
    "0001:01": "An invented reading", "0002:01": "Imagine an investor", "0003:01": "The split is a decision",
    "0004:01": "One jar would force", "0005:01": "The rainy-day jar is sized", "0006:01": "If the investor knows",
    "0007:01": "When she does not know", "0008:01": "The growth jar drifts", "0009:01": "Rebalance on a fixed date",
    "0010:01": "Rebalance whenever", "0011:01": "Suppose the split", "0012:01": "The total is now",
    "0013:01": "Under a five-point", "0014:01": "Two jars separate",
}


class StrayFake:
    def tag(self, request):
        return TagResponse(("L3-SM-01a", "L9-ZZ-99x"), False, "made up", Usage(10, 10))


class UnassignedFake:
    def tag(self, request):
        return TagResponse((), True, "nothing fits", Usage(10, 10))


class UnreadableFake:
    """A reply the adapter could not parse: no outcomes, but no verdict either."""

    def tag(self, request):
        return TagResponse((), True, PARSE_FAILED, Usage(10, 10), parse_failed=True)


@pytest.fixture
def vault(tmp_path):
    root = tmp_path / "v"
    main(["init", str(root)])
    main(["taxonomy", "load", str(root), str(FIXTURES / "smoke-outline.txt"), "--format", "syllabus"])
    return root


@pytest.fixture
def doc(vault):
    return ingest(vault, MD, unit=UNIT, source="fixture").doc_id


def spend(ceiling=1.0):
    return Spend(ceiling_usd=ceiling, price_in=2.0, price_out=10.0)


def test_full_run_against_the_fake(vault, doc):
    fake = LabelFake()
    report = tag_document(vault, doc, fake, spend=spend())
    assert report.tagged == 14 and report.skipped == 0 and report.rejected == 0
    assert report.unassigned == 1
    assert report.per_outcome == {A: 4, B: 4, C: 5, D: 4}
    tags = read_tags(tags_path(vault, doc))
    assert [t.chunk for t in tags] == [f"{doc}:{i:04d}:01" for i in range(1, 15)]
    assert tags[0].unassigned and tags[0].outcomes == []
    assert tags[12].outcomes == [C, D]
    assert report.spend.calls == 14 and report.spend.spent_usd == pytest.approx(cost_usd(Usage(4200, 420), 2.0, 10.0))


def test_candidates_are_only_the_units_outcomes(vault, doc):
    fake = LabelFake()
    tag_document(vault, doc, fake, spend=spend())
    request = fake.requests[0]
    assert request.allowed == (A, B, C, D)
    assert "Allocating a Made-Up Portfolio" in request.system and A in request.system
    assert "rainy-day jar" in request.system  # the statements are in the prompt
    assert all(r.system == request.system for r in fake.requests), "stable prefix, so it caches"


def test_system_prompt_uses_the_taxonomy_labels(vault):
    taxonomy = read_taxonomy(vault)
    text = system_prompt(taxonomy, UNIT)
    assert f"{taxonomy.labels.unit} L3-SM-01" in text and f"{taxonomy.labels.outcome}s are:" in text


def test_ids_outside_the_unit_are_rejected_and_reported(vault, doc, capsys):
    report = tag_document(vault, doc, StrayFake(), spend=spend())
    assert report.rejected == 14 and report.per_outcome == {}
    tags = read_tags(tags_path(vault, doc))
    assert all(t.error and "L9-ZZ-99x" in t.error and t.outcomes == [] for t in tags)


def test_unassigned_is_kept_never_dropped(vault, doc):
    report = tag_document(vault, doc, UnassignedFake(), spend=spend())
    assert report.unassigned == 14
    assert len(read_tags(tags_path(vault, doc))) == 14


def test_unreadable_reply_is_an_error_not_an_unassigned_verdict(vault, doc):
    """"Could not read the answer" and "read it, nothing fits" both come back
    with no outcomes. Only the second is a decision about the chunk."""
    report = tag_document(vault, doc, UnreadableFake(), spend=spend())
    assert report.unassigned == 0
    assert report.rejected == 14
    assert all(t.error is not None for t in read_tags(tags_path(vault, doc)))


def test_a_rerun_sends_an_unreadable_chunk_again(vault, doc):
    """The whole point of recording it as an error: the retry must reach it.
    A run that skipped these silently lost 88 chunks of real curriculum text."""
    tag_document(vault, doc, UnreadableFake(), spend=spend())
    fake = LabelFake()
    report = tag_document(vault, doc, fake, spend=spend())
    assert report.skipped == 0
    assert report.tagged == 14
    assert fake.requests != []


def test_a_legacy_parse_failure_with_no_error_is_still_retried(vault, doc):
    """Tags written before `parse_failed` existed carry the sentinel reason and
    no error, and are indistinguishable from a verdict except by that reason."""
    tag_document(vault, doc, UnassignedFake(), spend=spend())
    path = tags_path(vault, doc)
    legacy = [t.model_copy(update={"reason": PARSE_FAILED}) for t in read_tags(path)]
    blob = "".join(t.model_dump_json() + "\n" for t in legacy)
    path.write_text(blob, encoding="utf-8")
    report = tag_document(vault, doc, LabelFake(), spend=spend())
    assert report.skipped == 0 and report.tagged == 14


def test_rerun_on_unchanged_input_changes_nothing_and_costs_nothing(vault, doc):
    tag_document(vault, doc, LabelFake(), spend=spend())
    path = tags_path(vault, doc)
    before = path.read_bytes()
    fake = LabelFake()
    report = tag_document(vault, doc, fake, spend=spend())
    assert report.tagged == 0 and report.skipped == 14 and fake.requests == []
    assert report.spend.calls == 0
    assert path.read_bytes() == before
    assert report.per_outcome == {A: 4, B: 4, C: 5, D: 4}  # the report still counts what is on disk


def test_rejected_chunks_are_retried_on_the_next_run(vault, doc):
    tag_document(vault, doc, StrayFake(), spend=spend())
    report = tag_document(vault, doc, LabelFake(), spend=spend())
    assert report.tagged == 14 and report.rejected == 0


def test_changed_chunk_is_retagged(vault, doc):
    tag_document(vault, doc, LabelFake(), spend=spend())
    chunk_file = vault / "_meta" / "chunks" / f"{doc}.jsonl"
    lines = chunk_file.read_text(encoding="utf-8").splitlines()
    first = json.loads(lines[0])
    first["text"] = first["text"] + " (edited)"
    lines[0] = json.dumps(first)
    chunk_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    fake = LabelFake()
    report = tag_document(vault, doc, fake, spend=spend())
    assert report.tagged == 1 and report.skipped == 13 and len(fake.requests) == 1


def test_retag_sends_everything_again(vault, doc):
    tag_document(vault, doc, LabelFake(), spend=spend())
    fake = LabelFake()
    report = tag_document(vault, doc, fake, spend=spend(), retag=True)
    assert report.tagged == 14 and len(fake.requests) == 14


def test_spend_ceiling_stops_the_run_and_keeps_what_was_done(vault, doc):
    # Two calls of ~330 tokens at $2/$10 cost about a tenth of a cent; a
    # ceiling of $0.012 admits a few calls (the check reserves 512 output tokens).
    report = tag_document(vault, doc, LabelFake(), spend=spend(ceiling=0.012))
    assert report.stopped and "ceiling $0.01" in report.stopped
    assert 0 < report.tagged < 14
    assert len(read_tags(tags_path(vault, doc))) == report.tagged
    # The next run picks up where it stopped.
    again = tag_document(vault, doc, LabelFake(), spend=spend())
    assert again.skipped == report.tagged and again.tagged == 14 - report.tagged


def test_a_tagger_killed_mid_document_keeps_the_chunks_it_paid_for(vault, doc):
    """Not a ceiling and not a refusal: the process dies. Tags are flushed
    after every chunk, so the next run skips what was already paid for --
    which is what makes a fan-out safe to interrupt and restart."""

    class DiesAfterThree:
        def __init__(self):
            self.calls = 0

        def tag(self, request):
            self.calls += 1
            if self.calls > 3:
                raise KeyboardInterrupt("the laptop lid closed")
            return TagResponse(("L3-SM-01a",), False, "fine", Usage(10, 10))

    with pytest.raises(KeyboardInterrupt):
        tag_document(vault, doc, DiesAfterThree(), spend=spend())

    assert len(read_tags(tags_path(vault, doc))) == 3

    again = tag_document(vault, doc, LabelFake(), spend=spend())
    assert again.skipped == 3 and again.tagged == 11


def test_spend_check_is_a_hard_ceiling():
    s = spend(ceiling=0.001)
    with pytest.raises(SpendExceeded):
        s.check(input_tokens=1000, max_output_tokens=512)


def test_prices_come_from_the_table_or_the_flags():
    assert prices_for("claude-sonnet-5") == (2.0, 10.0)
    assert prices_for("something-new", 1.0, 2.0) == (1.0, 2.0)
    with pytest.raises(ValueError, match="no price known"):
        prices_for("something-new")


def test_missing_tree_or_taxonomy_is_refused(vault, tmp_path):
    with pytest.raises(TagError, match="no tree"):
        tag_document(vault, "nope", LabelFake(), spend=spend())
    bare = tmp_path / "bare"
    main(["init", str(bare)])
    with pytest.raises(TagError, match="no taxonomy"):
        tag_document(bare, "nope", LabelFake(), spend=spend())


# -- eval ------------------------------------------------------------------------


def test_eval_scores_the_perfect_tagger_at_one(vault, doc, capsys):
    tag_document(vault, doc, LabelFake(), spend=spend())
    report = score_tags(read_tags(tags_path(vault, doc)), read_labels(LABELS))
    assert (report.precision, report.recall, report.exact, report.labelled) == (1.0, 1.0, 14, 14)
    assert main(["eval", "tagging", str(vault), doc, "--labels", str(LABELS)]) == 0
    out = capsys.readouterr().out
    assert "precision 1.000  recall 1.000" in out and "MISMATCH" not in out


def test_eval_scores_a_poor_tagger_and_names_mismatches(vault, doc, capsys):
    tag_document(vault, doc, UnassignedFake(), spend=spend())
    assert main(["eval", "tagging", str(vault), doc, "--labels", str(LABELS)]) == 0
    out = capsys.readouterr().out
    assert "precision 0.000  recall 0.000" in out
    assert "MISMATCH 0002:01: expected ['L3-SM-01a'], got unassigned" in out
    assert "exact 1" in out  # the one genuinely unassigned chunk


def test_eval_without_tags_or_labels(vault, doc, tmp_path, capsys):
    assert main(["eval", "tagging", str(vault), doc, "--labels", str(LABELS)]) == 1
    tag_document(vault, doc, LabelFake(), spend=spend())
    assert main(["eval", "tagging", str(vault), doc, "--labels", str(tmp_path / "none.jsonl")]) == 2


# -- lint -------------------------------------------------------------------------


def test_lint_validates_tags(vault, doc, capsys):
    tag_document(vault, doc, LabelFake(), spend=spend())
    assert main(["lint", str(vault)]) == 0
    assert lint_vault(vault).counts["tag"] == 14
    path = tags_path(vault, doc)
    lines = path.read_text(encoding="utf-8").splitlines()
    lines[1] = lines[1].replace('"L3-SM-01a"', '"L3-SM-02a"')
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    (problem,) = lint_vault(vault).problems
    assert "not in unit L3-SM-01" in problem.message


def test_lint_reports_a_tag_for_an_unknown_chunk(vault, doc):
    tag_document(vault, doc, LabelFake(), spend=spend())
    path = tags_path(vault, doc)
    path.write_text(path.read_text(encoding="utf-8").replace(":0001:01", ":0099:01", 1), encoding="utf-8")
    (problem,) = lint_vault(vault).problems
    assert "not a chunk of" in problem.message


def test_a_stopped_run_keeps_the_tags_it_did_not_reach(vault, doc):
    tag_document(vault, doc, LabelFake(), spend=spend())
    path = tags_path(vault, doc)
    lines = path.read_text(encoding="utf-8").splitlines()
    second = json.loads(lines[1])
    second["error"] = "pretend this one was rejected"
    second["outcomes"] = []
    lines[1] = json.dumps(second)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    # The retry of chunk 2 is the first call; a tiny ceiling stops before it.
    report = tag_document(vault, doc, LabelFake(), spend=spend(ceiling=0.0001))
    assert report.stopped and report.tagged == 0
    kept = read_tags(path)
    assert len(kept) == 14 and kept[1].error and kept[2].outcomes == [A]


class FlakyFake:
    """Fails the first `failures` calls of every chunk, then answers.

    Stands for the transient failure the agent adapter meets on a loaded
    machine: one CLI subprocess is spawned per chunk, and a spawn that cannot
    get memory raises before the model is ever reached.
    """

    def __init__(self, failures: int = 1):
        self.failures = failures
        self.seen: dict[str, int] = {}
        self.inner = LabelFake()

    def tag(self, request: TagRequest) -> TagResponse:
        n = self.seen.get(request.text, 0) + 1
        self.seen[request.text] = n
        if n <= self.failures:
            raise RuntimeError("Command failed with exit code 3221225794")
        return self.inner.tag(request)


class DeadFake:
    """Never answers, however many times it is asked."""

    def __init__(self):
        self.calls = 0

    def tag(self, request: TagRequest) -> TagResponse:
        self.calls += 1
        raise RuntimeError("Command failed with exit code 3221225794")


@pytest.fixture
def nowait(monkeypatch):
    """The waits are real seconds; the tests are about the retrying, not the wait."""
    monkeypatch.setattr("textbook.tag.TAG_RETRY_WAIT", (0.0, 0.0))


def test_a_transient_failure_is_retried_and_the_run_completes(vault, doc, nowait):
    report = tag_document(vault, doc, FlakyFake(failures=2), spend=spend())
    assert report.stopped is None
    assert report.tagged == 14
    assert len(read_tags(tags_path(vault, doc))) == 14


def test_retries_are_bounded(vault, doc, nowait):
    fake = DeadFake()
    tag_document(vault, doc, fake, spend=spend())
    assert fake.calls == TAG_ATTEMPTS


def test_a_model_that_will_not_answer_stops_the_run_and_keeps_what_was_paid_for(vault, doc, nowait):
    # Chunks 1..3 succeed, then the client dies for good. The tags already
    # bought must survive: they are written once, after the loop.
    class DiesPartway:
        def __init__(self):
            self.ok = 0
            self.inner = LabelFake()

        def tag(self, request):
            if self.ok < 3:
                self.ok += 1
                return self.inner.tag(request)
            raise RuntimeError("Command failed with exit code 3221225794")

    report = tag_document(vault, doc, DiesPartway(), spend=spend())
    assert report.stopped and "3221225794" in report.stopped
    assert report.tagged == 3
    assert len(read_tags(tags_path(vault, doc))) == 3
    # And the next run picks up where it stopped, as after a spent ceiling.
    again = tag_document(vault, doc, LabelFake(), spend=spend())
    assert again.skipped == 3 and again.tagged == 11


def test_tag_one_returns_without_retrying_when_the_first_call_works():
    waits = []
    fake = LabelFake()
    request = TagRequest(system="s", text=_SNIPPETS["0001:01"], allowed=(A,))
    tag_one(fake, request, sleep=waits.append)
    assert waits == [] and len(fake.requests) == 1


def test_tag_one_waits_between_attempts():
    waits = []
    with pytest.raises(RuntimeError):
        tag_one(DeadFake(), TagRequest(system="s", text="t", allowed=(A,)), sleep=waits.append)
    assert waits == list(TAG_RETRY_WAIT)[: TAG_ATTEMPTS - 1]
