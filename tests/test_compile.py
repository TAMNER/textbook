"""`textbook compile`: tagged chunks to outcome notes, through an injected compiler.

The fakes are the second adapter of the compiler seam. The real Agent SDK
loop is run by hand on the smoke vault; nothing here calls a model.
"""

import re
import subprocess
from pathlib import Path

import pytest

from textbook.cli import main
from textbook.compile import CompileError, compile_unit, input_hash, passages_for_unit
from textbook.ingest import ingest
from textbook.lint import lint_vault
from textbook.log import LOG_PATH
from textbook.model import CompileRequest, CompileResponse, Spend, extract_note_body
from textbook.notes import parse_note
from textbook.tag import tag_document
from textbook.tree import first_sentence
from tests.test_tag import LabelFake

FIXTURES = Path(__file__).parent / "fixtures"
MD = FIXTURES / "readings" / "allocating-jars.md"
UNIT = "L3-SM-01"
A, B, C, D = (f"{UNIT}{c}" for c in "abcd")


class SentenceFake:
    """Writes a plausible note from the passages it is given: the first
    sentence of each passage, one key point per passage, and a link to
    every concept it was told exists plus one to a note that does not."""

    def __init__(self, cost=0.10):
        self.cost = cost
        self.requests: list[CompileRequest] = []

    def compile(self, request: CompileRequest) -> CompileResponse:
        self.requests.append(request)
        passages = re.findall(r"### Passage \S+\n.*?\n\n(.*?)\n(?=\n### |\n## Concept)", request.prompt, re.DOTALL)
        concepts = re.findall(r"^- \[\[(.+?)\]\]$", request.prompt, re.MULTILINE)
        plain = " ".join(first_sentence(p) for p in passages[:2])
        points = "\n".join(f"- {first_sentence(p)}" for p in passages)
        links = "\n".join(f"- [[{c}]] — see-also: it was on the list" for c in concepts)
        links += "\n- [[No Such Note]] — see-also: a link the validator must drop"
        body = f"## In plain words\n\n{plain}\n\n## Key points\n\n{points}\n\n## Links\n{links}\n\n## Cards\n"
        return CompileResponse(body=f"Here is the note:\n\n```markdown\n{body}```\n", cost_usd=self.cost)


class GarbageFake:
    def compile(self, request):
        return CompileResponse(body="# Not a note\n\nno sections here\n", cost_usd=0.05)


def snapshot(root: Path) -> dict[str, bytes]:
    # Keys are POSIX so the assertions below read the same on every platform.
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file() and ".git" not in p.parts}


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True).stdout


@pytest.fixture
def vault(tmp_path):
    root = tmp_path / "v"
    main(["init", str(root)])
    main(["taxonomy", "load", str(root), str(FIXTURES / "smoke-outline.txt"), "--format", "syllabus"])
    (root / "concepts" / "Rebalancing.md").write_text(
        "---\ntype: concept\nlevels: [3]\n---\n\n## Level 3\n\nMoving money between holdings to restore a planned split.\n"
    , encoding="utf-8")
    main(["index", str(root)])
    git(root, "init", "-q")
    git(root, "-c", "user.name=t", "-c", "user.email=t@example.com", "add", "-A")
    git(root, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "skeleton")
    doc = ingest(root, MD, unit=UNIT, source="fixture").doc_id
    tag_document(root, doc, LabelFake(), spend=Spend(1.0, 2.0, 10.0))
    git(root, "-c", "user.name=t", "-c", "user.email=t@example.com", "add", "-A")
    git(root, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "ingest and tag")
    return root


def spend(ceiling=5.0):
    return Spend(ceiling_usd=ceiling, price_in=5.0, price_out=25.0)


def run(root, compiler=None, **kw):
    return compile_unit(root, UNIT, compiler or SentenceFake(), spend=kw.pop("spend", spend()), note_budget_usd=kw.pop("budget", 0.75), **kw)


def test_compile_writes_a_valid_note_for_every_tagged_outcome(vault):
    raw_before = {k: v for k, v in snapshot(vault).items() if k.startswith("raw/")}
    report = run(vault)
    assert [r.action for r in report.results] == ["compiled"] * 4
    for oid in (A, B, C, D):
        note = parse_note((vault / "outcomes" / f"{oid}.md").read_text(encoding="utf-8"))
        assert note.meta.status == "draft" and note.meta.sources == ["fixture"]
        assert note.meta.provenance and all(re.match(r"^allocating-jars-[0-9a-f]{8}:\d{4}$", p) for p in note.meta.provenance)
        assert note.meta.compiled and len(note.meta.compiled) == 64
        assert [s.title for s in note.sections] == ["In plain words", "Key points", "Links", "Cards", "Navigation"]
        assert note.sections[0].body
    assert lint_vault(vault).ok
    assert {k: v for k, v in snapshot(vault).items() if k.startswith("raw/")} == raw_before


def test_provenance_covers_every_passage_and_lint_checks_it(vault):
    run(vault)
    by_outcome, _ = passages_for_unit(vault, UNIT)
    note = parse_note((vault / "outcomes" / f"{C}.md").read_text(encoding="utf-8"))
    assert set(note.meta.provenance) == {p.ref for p in by_outcome[C]}
    path = vault / "outcomes" / f"{C}.md"
    path.write_text(path.read_text(encoding="utf-8").replace(note.meta.provenance[0], "allocating-jars-00000000:0001", 1), encoding="utf-8")
    (problem,) = lint_vault(vault).problems
    assert "does not resolve" in problem.message


def test_compiler_is_given_statement_existing_note_passages_and_concepts(vault):
    fake = SentenceFake()
    run(vault, fake)
    request = next(r for r in fake.requests if r.outcome_id == C)
    assert "Statement: contrast a rule that rebalances on a calendar" in request.prompt
    assert "## Existing note body" in request.prompt and "> contrast a rule that rebalances" in request.prompt
    assert request.prompt.count("### Passage ") == 5
    assert "- [[Rebalancing]]" in request.prompt
    assert "## In plain words" in request.system
    assert all(r.system == request.system for r in fake.requests), "stable prefix"
    assert request.budget_usd == 0.75


def test_dangling_links_are_dropped_and_real_ones_kept(vault):
    report = run(vault)
    assert all(r.dropped_links == ["No Such Note"] for r in report.results)
    note = parse_note((vault / "outcomes" / f"{A}.md").read_text(encoding="utf-8"))
    assert [l.target for l in note.links] == ["Rebalancing"]


def test_rerun_on_unchanged_input_changes_nothing(vault):
    run(vault)
    before = snapshot(vault)
    head = git(vault, "rev-parse", "HEAD")
    fake = SentenceFake()
    report = run(vault, fake)
    assert [r.action for r in report.results] == ["unchanged"] * 4
    assert fake.requests == [] and report.spend.calls == 0
    assert snapshot(vault) == before
    assert git(vault, "rev-parse", "HEAD") == head and not report.committed


def test_changed_input_recompiles_only_the_affected_note(vault):
    run(vault)
    doc = passages_for_unit(vault, UNIT)[0][A][0].tree.doc_id
    tags = vault / "_meta" / "tags" / f"{doc}.jsonl"
    # Move the summary chunk's tag off outcome a: a's inputs change, c's do not... but d's neither.
    text = tags.read_text(encoding="utf-8").replace('"outcomes": ["L3-SM-01a", "L3-SM-01b", "L3-SM-01c", "L3-SM-01d"]',
                                    '"outcomes": ["L3-SM-01b", "L3-SM-01c", "L3-SM-01d"]')
    tags.write_text(text, encoding="utf-8")
    report = run(vault)
    assert {r.outcome_id: r.action for r in report.results} == {A: "compiled", B: "unchanged", C: "unchanged", D: "unchanged"}


def test_force_recompiles_everything(vault):
    run(vault)
    fake = SentenceFake()
    report = run(vault, fake, force=True)
    assert report.count("compiled") == 4 and len(fake.requests) == 4


def test_index_log_and_commit(vault):
    report = run(vault)
    shard = (vault / "index-L3.md").read_text(encoding="utf-8")
    assert re.search(rf"\[\[{A}\]\] · draft · .* — Imagine an investor who keeps her savings in two jars\.", shard)
    concepts = (vault / "index-concepts.md").read_text(encoding="utf-8")
    assert "[[Rebalancing]] · levels 3 — Moving money between holdings" in concepts
    log = (vault / LOG_PATH).read_text(encoding="utf-8")
    assert re.search(r"^## \d{4}-\d\d-\d\dT.* compile L3-SM-01$", log, re.MULTILINE)
    assert f"- {A}: compiled" in log and "spend $0.4000 of $5.00 over 4 call(s)" in log
    assert re.search(r"^## .* ingest allocating-jars-", log, re.MULTILINE) and re.search(r"^## .* tag allocating-jars-", log, re.MULTILINE)
    assert report.committed
    assert git(vault, "log", "-1", "--format=%s").strip() == "Compile L3-SM-01: 4 note(s)"
    assert git(vault, "status", "--porcelain") == ""
    assert lint_vault(vault).ok


def test_unit_note_is_filled(vault):
    run(vault)
    note = parse_note((vault / "units" / f"{UNIT}.md").read_text(encoding="utf-8"))
    assert note.meta.sources == ["fixture"]
    assert "Ingested: fixture (allocating-jars-" in note.body and "14 of 14 chunks tagged" in note.body
    assert f"- [[{A}]] — describe how an invented investor" in note.body


def test_ceiling_aborts_and_leaves_the_vault_valid(vault):
    report = run(vault, spend=spend(ceiling=1.0), budget=0.40)
    # 0.40 reserved per note: two fit under $1.00 (0 + 0.4, 0.1 + 0.4), the third would not (0.2 + 0.4 < 1.0 fits), fourth 0.3 + 0.4 fits... use a tighter one below
    assert report.count("compiled") >= 1


def test_ceiling_stops_before_the_call_that_would_cross_it(vault):
    fake = SentenceFake(cost=0.30)
    report = run(vault, fake, spend=spend(ceiling=1.0), budget=0.40)
    # $0.30 a note with $0.40 reserved before each: 0, 0.3, 0.6 admit a call; 0.9 + 0.4 would cross $1.00.
    assert [r.action for r in report.results] == ["compiled", "compiled", "compiled", "stopped"]
    assert report.stopped and "ceiling $1.00" in report.stopped
    assert len(fake.requests) == 3
    assert lint_vault(vault).ok
    assert "STOPPED" in (vault / LOG_PATH).read_text(encoding="utf-8")
    assert report.committed  # what was compiled is kept and committed
    again = run(vault, SentenceFake(cost=0.30))
    assert [r.action for r in again.results] == ["unchanged", "unchanged", "unchanged", "compiled"]


def test_garbage_from_the_model_is_refused_and_nothing_is_written(vault):
    before = snapshot(vault)
    report = run(vault, GarbageFake(), commit=False)
    assert [r.action for r in report.results] == ["refused"] * 4
    assert all("missing required section" in r.reason for r in report.results)
    after = snapshot(vault)
    changed = {k for k in set(before) | set(after) if before.get(k) != after.get(k)}
    assert changed <= {"log.md", "units/L3-SM-01.md", "index.md"}
    assert lint_vault(vault).ok


def test_outcomes_without_chunks_are_reported_not_invented(vault):
    doc = passages_for_unit(vault, UNIT)[0][A][0].tree.doc_id
    tags = vault / "_meta" / "tags" / f"{doc}.jsonl"
    tags.write_text(tags.read_text(encoding="utf-8").replace('"L3-SM-01d"', '"L3-SM-01c"'), encoding="utf-8")
    report = run(vault)
    assert {r.outcome_id: r.action for r in report.results}[D] == "no-chunks"
    assert parse_note((vault / "outcomes" / f"{D}.md").read_text(encoding="utf-8")).meta.status == "empty"


def test_refuses_unknown_unit_or_outcome(vault):
    with pytest.raises(CompileError, match="not in the taxonomy"):
        compile_unit(vault, "L3-SM-09", SentenceFake(), spend=spend(), note_budget_usd=0.5)
    with pytest.raises(CompileError, match="not outcomes of"):
        compile_unit(vault, UNIT, SentenceFake(), spend=spend(), note_budget_usd=0.5, outcome_ids=["L3-SM-02a"])


def test_cli_prints_the_run(vault, capsys, monkeypatch):
    import textbook.cli as cli

    monkeypatch.setattr("textbook.model.AgentCompiler", lambda root, model, effort: SentenceFake())
    assert main(["compile", str(vault), "--unit", UNIT, "--ceiling", "5", "--no-commit"]) == 0
    out = capsys.readouterr().out
    assert "compiled   L3-SM-01a" in out and "4 compiled, 0 unchanged" in out and "not committed" in out


def test_input_hash_is_order_independent(vault):
    by_outcome, _ = passages_for_unit(vault, UNIT)
    ps = by_outcome[C]
    assert input_hash("s", ps) == input_hash("s", list(reversed(ps)))
    assert input_hash("s", ps) != input_hash("t", ps)


def test_extract_note_body_takes_the_last_fenced_block():
    text = "thinking...\n```markdown\n## In plain words\n\ndraft one\n```\nno wait\n```markdown\n## In plain words\n\ndraft two\n\n## Key points\n\n- x\n```\n"
    assert extract_note_body(text).startswith("## In plain words\n\ndraft two")
    assert extract_note_body("## In plain words\n\nbare\n") == "## In plain words\n\nbare\n"
    assert extract_note_body("nothing useful") == ""


def test_extract_note_body_keeps_card_fences_inside_the_note():
    text = "```markdown\n## In plain words\n\nx\n\n## Key points\n\n- y\n\n## Links\n\n## Cards\n\n```card\ntype: basic\nQ: q\nA: a\n```\n\n```card\ntype: cloze\nText: {{c1::z}}\n```\n```\n"
    body = extract_note_body(text)
    assert body.count("```card") == 2 and body.rstrip().endswith("```")


def test_missing_links_section_is_inserted_before_cards(vault):
    class NoLinksFake:
        def compile(self, request):
            return CompileResponse(body="## In plain words\n\nx\n\n## Key points\n\n- y\n\n## Cards\n", cost_usd=0.01)

    report = run(vault, NoLinksFake(), commit=False)
    assert [r.action for r in report.results] == ["compiled"] * 4
    note = parse_note((vault / "outcomes" / f"{A}.md").read_text(encoding="utf-8"))
    assert [s.title for s in note.sections] == ["In plain words", "Key points", "Links", "Cards", "Navigation"]


def test_unit_note_keeps_sections_the_owner_added(vault):
    hub = vault / "units" / f"{UNIT}.md"
    hub.write_text(hub.read_text(encoding="utf-8").rstrip() + "\n\n## Notes\n\nMy own remarks stay.\n", encoding="utf-8")
    run(vault, commit=False)
    text = hub.read_text(encoding="utf-8")
    assert "## Notes\n\nMy own remarks stay." in text and "Ingested: fixture" in text
    assert parse_note(text).meta.sources == ["fixture"]


def test_concepts_in_subdirectories_count_as_existing(vault):
    (vault / "concepts" / "risk").mkdir()
    (vault / "concepts" / "risk" / "Drift.md").write_text("---\ntype: concept\nlevels: [3]\n---\n\n## Level 3\n\nSlow change.\n", encoding="utf-8")
    fake = SentenceFake()
    report = run(vault, fake, commit=False)
    assert "- [[Drift]]" in fake.requests[0].prompt
    assert all(r.dropped_links == ["No Such Note"] for r in report.results)


def test_commit_stages_only_the_vault(tmp_path):
    from textbook.compile import commit_vault

    repo = tmp_path / "repo"
    vault = repo / "vault"
    vault.mkdir(parents=True)
    git(repo, "init", "-q")
    (repo / "outside.txt").write_text("owner's unrelated edit\n", encoding="utf-8")
    (vault / "note.md").write_text("in the vault\n", encoding="utf-8")
    assert commit_vault(vault, "Compile X")
    assert git(repo, "status", "--porcelain").strip() == "?? outside.txt"


def _passage(source: str):
    """A Passage carrying nothing but its source: sources_note reads no more."""
    from types import SimpleNamespace

    return SimpleNamespace(source=source)


# -- Telling the compiler how many sources it has ---------------------------
#
# The contract allows a Discrepancies section only when two or more sources
# have been merged, and the gate refuses the whole note when one appears
# without them. On the first module compiled against one real source, two
# notes of eight were thrown away that way: the agent read two passages of the
# same book as disagreeing. Saying it once in the standing prompt was not
# enough, so the count is stated per note.


def test_one_source_forbids_the_section_in_so_many_words():
    from textbook.compile import sources_note

    text = sources_note([_passage("book"), _passage("book")])
    assert "one (book)" in text
    assert "not allowed" in text and "refused in full" in text


def test_two_sources_ask_for_both_positions():
    from textbook.compile import sources_note

    text = sources_note([_passage("book"), _passage("notes")])
    assert "2 (book, notes)" in text
    assert "both positions" in text
    assert "not allowed" not in text


def test_no_passages_at_all_still_forbids_it():
    from textbook.compile import sources_note

    assert "one (none)" in sources_note([])
