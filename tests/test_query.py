"""Query notes: answers filed back by the query agent, checked like any note.

The fixture vault carries one. A filed answer must point at things that
exist — outcome ids in the taxonomy, concept notes on disk, provenance nodes
in a stored tree — or lint names what is missing.
"""

import shutil
from pathlib import Path

import pytest

from textbook.cli import main
from textbook.lint import lint_vault
from textbook.log import LOG_PATH
from textbook.notes import NoteError, parse_note

FIXTURE = Path(__file__).parent / "fixtures" / "vault"
QUERY = FIXTURE / "queries" / "2026-09-11-foul-tide-or-headwind.md"


@pytest.fixture
def vault(tmp_path):
    root = tmp_path / "vault"
    shutil.copytree(FIXTURE, root)
    return root


def test_fixture_query_parses_and_lints():
    note = parse_note(QUERY.read_text(encoding="utf-8"))
    assert note.type == "query" and note.meta.outcomes == ["[[L3-NAV-01a]]", "[[L3-NAV-01b]]"]
    assert lint_vault(FIXTURE).ok and lint_vault(FIXTURE).counts["query"] == 1


@pytest.mark.parametrize(
    "edit, fragment",
    [
        (("outcomes: [\"[[L3-NAV-01a]]\", \"[[L3-NAV-01b]]\"]", "outcomes: []"), "at least one outcome"),
        (("outcomes: [\"[[L3-NAV-01a]]\", \"[[L3-NAV-01b]]\"]", "outcomes: [\"[[Tidal stream]]\"]"), "wikilinks to outcome ids"),
        (("question: Which", "question: \"\" #"), "must not be blank"),
        (("provenance: []", "provenance: [nonsense]"), "<doc-id>:<node-id>"),
    ],
)
def test_contract_refusals(edit, fragment):
    text = QUERY.read_text(encoding="utf-8").replace(*edit)
    with pytest.raises(NoteError, match=fragment):
        parse_note(text)


def test_empty_body_is_refused():
    head = QUERY.read_text(encoding="utf-8").split("---\n\n", 1)[0] + "---\n"
    with pytest.raises(NoteError, match="carry its answer"):
        parse_note(head)


def test_lint_names_an_outcome_outside_the_taxonomy(vault):
    path = vault / "queries" / QUERY.name
    path.write_text(path.read_text(encoding="utf-8").replace("[[L3-NAV-01b]]", "[[L3-NAV-09z]]"), encoding="utf-8")
    (problem,) = lint_vault(vault).problems
    assert problem.path == path and "outcome 'L3-NAV-09z' is not in the taxonomy" in problem.message


def test_lint_names_a_missing_concept_and_provenance(vault):
    path = vault / "queries" / QUERY.name
    path.write_text(path.read_text(encoding="utf-8").replace("[[Tidal stream]]", "[[Leeway]]").replace("provenance: []", "provenance: [some-doc:0003]"), encoding="utf-8")
    (problem,) = lint_vault(vault).problems
    assert "concept note 'Leeway' does not exist" in problem.message
    assert "provenance 'some-doc:0003' does not resolve" in problem.message


def test_provenance_must_name_a_node_in_the_tree(vault, tmp_path):
    from textbook.ingest import ingest

    doc = ingest(vault, Path(__file__).parent / "fixtures" / "readings" / "allocating-jars.md", unit="L3-NAV-01", source="fixture").doc_id
    path = vault / "queries" / QUERY.name
    path.write_text(path.read_text(encoding="utf-8").replace("provenance: []", f"provenance: [{doc}:0002, {doc}:9999]"), encoding="utf-8")
    (problem,) = lint_vault(vault).problems
    assert f"provenance '{doc}:9999' does not resolve" in problem.message
    assert "0002" not in problem.message


def test_query_in_the_wrong_directory_fails(vault):
    (vault / "queries" / QUERY.name).rename(vault / "concepts" / "answer.md")
    (problem,) = lint_vault(vault).problems
    assert "a query note in concepts/" in problem.message


def test_log_append_command(vault, capsys):
    assert main(["log", "append", str(vault), "query", "foul-tide-or-headwind", "--line", "routed via L3-NAV-01a", "--line", "filed"]) == 0
    text = (vault / LOG_PATH).read_text(encoding="utf-8")
    assert " query foul-tide-or-headwind\n" in text and "- routed via L3-NAV-01a\n- filed\n" in text
    assert "appended to log.md" in capsys.readouterr().out
