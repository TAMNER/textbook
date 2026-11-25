"""The answers Claude Code filed against the compiled smoke wiki.

`fixtures/queries-smoke/` holds them verbatim. The smoke wiki is rebuilt here
with the fakes — taxonomy, ingest, tag, compile — so every citation in a
filed answer is checked against the tree and the notes it names: an outcome
outside the taxonomy, a concept that does not exist, or a provenance ref to
no node fails lint. The document id is the reading's content hash, so it is
stable as long as the fixture reading is.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

from textbook.cli import main
from textbook.compile import compile_unit
from textbook.ingest import ingest
from textbook.lint import lint_vault
from textbook.model import Spend
from textbook.notes import parse_note
from textbook.tag import tag_document
from tests.test_compile import SentenceFake
from tests.test_tag import LabelFake

FIXTURES = Path(__file__).parent / "fixtures"
QUERIES = sorted((FIXTURES / "queries-smoke").glob("*.md"))
UNIT = "L3-SM-01"


@pytest.fixture
def smoke(tmp_path):
    root = tmp_path / "smoke"
    main(["init", str(root)])
    main(["taxonomy", "load", str(root), str(FIXTURES / "smoke-outline.txt"), "--format", "syllabus"])
    (root / "concepts" / "Rebalancing.md").write_text(
        "---\ntype: concept\nlevels: [3]\n---\n\n## Level 3\n\nMoving money between holdings to restore a planned split.\n"
    , encoding="utf-8")
    main(["index", str(root)])
    doc = ingest(root, FIXTURES / "readings" / "allocating-jars.md", unit=UNIT, source="fixture").doc_id
    tag_document(root, doc, LabelFake(), spend=Spend(1.0, 2.0, 10.0))
    compile_unit(root, UNIT, SentenceFake(), spend=Spend(5.0, 25.0, 5.0), note_budget_usd=1.0, commit=False)
    return root


def test_there_are_three_filed_answers_and_one_cites_a_source_passage():
    assert len(QUERIES) == 3
    notes = [parse_note(p.read_text(encoding="utf-8")) for p in QUERIES]
    assert all(n.type == "query" for n in notes)
    assert any(n.meta.provenance for n in notes), "one answer needed a line-range citation"
    assert all(any(oid.startswith(f"[[{UNIT}") for oid in n.meta.outcomes) for n in notes)


def test_filed_answers_lint_clean_against_the_wiki_they_cite(smoke):
    for path in QUERIES:
        shutil.copy(path, smoke / "queries" / path.name)
    report = lint_vault(smoke)
    assert report.problems == []
    assert report.counts["query"] == len(QUERIES)


def test_a_citation_to_a_node_the_tree_does_not_have_fails(smoke):
    cited = next(p for p in QUERIES if parse_note(p.read_text(encoding="utf-8")).meta.provenance)
    text = cited.read_text(encoding="utf-8")
    ref = parse_note(text).meta.provenance[0]
    (smoke / "queries" / cited.name).write_text(text.replace(ref, ref.rsplit(":", 1)[0] + ":9999", 1), encoding="utf-8")
    (problem,) = lint_vault(smoke).problems
    assert problem.path.name == cited.name and "9999" in problem.message
