"""Regression tests for faults found in review of the merged tree."""

import subprocess
from pathlib import Path

import pytest

from textbook.apkg import anki_html
from textbook.cardlist import compile_cards
from textbook.cli import main
from textbook.concepts import ConceptError, ensure_concept, find_concept
from textbook.merge import carry_card_ids, reconcile_outcome
from textbook.notes import NoteError, parse_note
from textbook.write import note_exists

FIXTURE = Path(__file__).parent / "fixtures" / "vault"


@pytest.fixture
def vault(tmp_path):
    import shutil

    root = tmp_path / "v"
    shutil.copytree(FIXTURE, root)
    return root


def test_concept_without_a_links_section_gets_a_level_appended(vault):
    path = vault / "concepts" / "Two jars.md"
    path.write_text("---\ntype: concept\nlevels: [1]\n---\n\n## Level 1\n\nSimple.\n", encoding="utf-8")
    result = ensure_concept(vault, "Two jars", 3, "Harder.")
    assert result.changed and not result.created
    note = parse_note(path.read_text(encoding="utf-8"))
    assert note.meta.levels == [1, 3] and [s.title for s in note.sections] == ["Level 1", "Level 3"]


def test_concept_with_block_style_levels_is_updated_through_the_parser(vault):
    path = vault / "concepts" / "Horizon.md"
    path.write_text("---\ntype: concept\nlevels:\n  - 1\naliases: []\nowner_note: keep me\n---\n\n## Level 1\n\nNear.\n\n## Links\n", encoding="utf-8")
    ensure_concept(vault, "Horizon", 3, "Far.")
    text = path.read_text(encoding="utf-8")
    note = parse_note(text)
    assert note.meta.levels == [1, 3] and "owner_note: keep me" in text
    assert [s.title for s in note.sections] == ["Level 1", "Level 3", "Links"]


def test_concepts_in_subfolders_are_found_and_exist(vault):
    (vault / "concepts" / "risk").mkdir()
    (vault / "concepts" / "risk" / "Drift.md").write_text("---\ntype: concept\nlevels: [3]\n---\n\n## Level 3\n\nSlow.\n", encoding="utf-8")
    assert find_concept(vault, "drift") == vault / "concepts" / "risk" / "Drift.md"
    assert note_exists(vault, "Drift")


def test_card_ids_are_carried_by_content_then_position():
    old = "```card\ntype: basic\nid: n-01\nQ: one\nA: 1\n```\n\n```card\ntype: cloze\nid: n-02\nText: {{c1::two}}\n```\n"
    new = "```card\ntype: cloze\nText: {{c1::two}}\n```\n\n```card\ntype: basic\nQ: one, reworded\nA: 1\n```\n"
    out = carry_card_ids(old, new)
    assert out.index("id: n-02") < out.index("id: n-01")  # cloze matched by content, basic by position
    assert out.count("id:") == 2


def test_recompile_keeps_card_ids(vault):
    path = vault / "outcomes" / "L3-NAV-01b.md"
    existing = path.read_text(encoding="utf-8")
    assert "id: fixture-calc-0001" in existing
    draft = existing.replace("id: fixture-calc-0001\n", "").replace("status: reviewed", "status: draft")
    merged = reconcile_outcome(existing, draft, sources=["fixture"])
    assert "id: fixture-calc-0001" in merged


def test_owner_added_frontmatter_key_survives_a_merge(vault):
    path = vault / "outcomes" / "L3-NAV-01b.md"
    existing = path.read_text(encoding="utf-8")
    draft = existing.replace("aliases: [Passage arithmetic]", "aliases: [Passage arithmetic]\nowner_note: keep me")
    assert "owner_note: keep me" in reconcile_outcome(existing, draft, sources=["fixture"])


def test_duplicate_card_id_writes_nothing(vault):
    a = vault / "outcomes" / "L3-NAV-01a.md"
    c = vault / "outcomes" / "L3-NAV-01c.md"
    c.write_text(c.read_text(encoding="utf-8").replace("## Cards\n", "## Cards\n\n```card\ntype: calc\nid: fixture-calc-0001\nQ: q\nA: a\n```\n"), encoding="utf-8")
    before = a.read_bytes()
    report = compile_cards(vault)
    assert not report.ok and report.assigned == []
    assert a.read_bytes() == before, "ids must not be written into other notes when the compile fails"


def test_cards_are_refused_in_query_notes():
    text = "---\ntype: query\nasked: 2026-09-11\nquestion: Why?\noutcomes: ['[[L3-NAV-01a]]']\n---\n\nBecause.\n\n```card\ntype: basic\nQ: q\nA: a\n```\n"
    with pytest.raises(NoteError, match="not query notes"):
        parse_note(text)


def test_anki_html_leaves_prices_alone_and_escapes_html():
    assert anki_html("Invest $1,000 at 5% and get $1,050.") == "Invest $1,000 at 5% and get $1,050."
    assert anki_html("$v = d/t$ and\n$$t = \\frac{d}{v}$$") == "\\(v = d/t\\) and<br>\\[t = \\frac{d}{v}\\]"
    assert anki_html("a<b & c") == "a&lt;b &amp; c"
    assert anki_html("{{c1::six}} hours") == "{{c1::six}} hours"
