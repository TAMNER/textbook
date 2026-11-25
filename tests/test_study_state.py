"""The in-memory state: derived from the vault, and never ahead of the log."""

import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from textbook.study.app import create_app
from textbook.study.reviewlog import read_events
from textbook.study.settings import Settings
from textbook.study.state import StudyState

FIXTURE = Path(__file__).parent / "fixtures" / "vault"
NOW = datetime(2026, 11, 17, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def vault(tmp_path):
    root = tmp_path / "vault"
    shutil.copytree(FIXTURE, root)
    return root


def test_state_loads_cards_notes_and_the_tree(vault):
    state = StudyState(vault)
    assert len(state.cards) == 5 and set(state.by_id) == {c["id"] for c in state.cards}
    assert state.card_problems == []
    assert state.tree().kind == "level"
    assert "L3-NAV-01a" in state.notes


def test_resolve_takes_a_stem_an_alias_or_a_heading_link_and_nothing_else(vault):
    state = StudyState(vault)
    assert state.resolve("L3-NAV-01a") == "/note/L3-NAV-01a"
    assert state.resolve("l3-nav-01a") == "/note/L3-NAV-01a"
    assert state.resolve("L3-NAV-01a#Key points") == "/note/L3-NAV-01a"
    assert state.resolve("../_meta/taxonomy") is None
    assert state.resolve("No such note") is None


def test_record_writes_the_log_before_memory_and_skips_unknown_cards(vault):
    state = StudyState(vault)
    card = state.cards[0]["id"]
    state.record(card, "review", now=NOW, grade=3, secs=4.0, session="s1")
    assert [e.card for e in read_events(vault)] == [card]
    assert state.answered() == {card: (1, 1)}
    state.record("ghost", "review", now=NOW, grade=3, secs=1.0, session="s1")
    assert "ghost" not in state.states and "ghost" not in state.answered()


def test_a_malformed_card_is_reported_not_swallowed(vault):
    note = vault / "outcomes" / "L3-NAV-01a.md"
    note.write_text(
        note.read_text(encoding="utf-8").replace("type: basic", "type: riddle", 1),
        encoding="utf-8",
    )
    state = StudyState(vault)
    assert state.cards == []
    assert any("riddle" in problem for problem in state.card_problems)


def test_saved_settings_reach_the_shared_page_context(vault):
    app = create_app(vault)
    state = app.state.study
    assert app.state.common is state.common
    state.save_settings(Settings(theme="dark"))
    assert app.state.common["theme"] == "dark"
    assert app.state.common["settings"].theme == "dark"


def test_app_starts_on_a_directory_with_no_vault_in_it(tmp_path):
    client = TestClient(create_app(tmp_path))
    assert client.get("/healthz").json() == {"ok": True}


def test_figures_are_served_like_exhibits_and_cannot_escape(vault):
    (vault / "figures").mkdir()
    (vault / "figures" / "chart.png").write_bytes(b"\x89PNG\r\n")
    (vault / "figures" / "notes.txt").write_text("x", encoding="utf-8")
    client = TestClient(create_app(vault))
    assert client.get("/vault/figures/chart.png").status_code == 200
    assert client.get("/vault/figures/notes.txt").status_code == 404
    assert client.get("/vault/figures/%2e%2e/_meta/taxonomy.json").status_code == 404


QUERY = "2026-09-11-foul-tide-or-headwind"


def test_a_filed_answer_is_a_note_the_state_knows(vault):
    state = StudyState(vault)
    assert state.notes[QUERY].kind == "query"
    assert state.resolve(QUERY) == f"/note/{QUERY}"


def test_a_filed_answer_is_a_backlink_on_every_outcome_and_concept_it_routes_through(vault):
    state = StudyState(vault)
    # 01b and the concept are named only in the query's frontmatter.
    assert QUERY in state.backlinks["L3-NAV-01b"]
    assert QUERY in state.backlinks["Tidal stream"]
    assert state.backlinks["L3-NAV-01a"].count(QUERY) == 1


def test_reload_picks_up_a_query_filed_since_start_up(vault):
    state = StudyState(vault)
    assert state.backlinks  # computed once and cached
    (vault / "queries" / "2026-11-17-late.md").write_text(
        "---\ntype: query\nasked: 2026-11-17\nquestion: Late?\noutcomes: [\"[[L3-NAV-01c]]\"]\n"
        "concepts: []\nprovenance: []\naliases: []\n---\n\nAn answer.\n", encoding="utf-8")
    state.reload()
    assert state.notes["2026-11-17-late"].kind == "query"
    assert "2026-11-17-late" in state.backlinks["L3-NAV-01c"]
