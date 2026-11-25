"""Concept notes are found before they are created, and only ever grow."""

import shutil
from pathlib import Path

import pytest

from textbook.concepts import ConceptError, ensure_concept, find_concept, normalise
from textbook.index import write_index
from textbook.lint import lint_vault
from textbook.taxonomy import read_taxonomy
from textbook.notes import parse_note

FIXTURE = Path(__file__).parent / "fixtures" / "vault"


@pytest.fixture
def vault(tmp_path):
    root = tmp_path / "vault"
    shutil.copytree(FIXTURE, root)
    return root


def test_normalise_ignores_case_spacing_and_punctuation():
    assert normalise("Tidal  Stream") == normalise("tidal-stream!") == "tidal stream"
    assert normalise("Über") == "uber"


def test_find_by_filename_then_by_alias(vault):
    assert find_concept(vault, "tidal stream") == vault / "concepts" / "Tidal stream.md"
    assert find_concept(vault, "Tidal current") == vault / "concepts" / "Tidal stream.md"  # an alias
    assert find_concept(vault, "Leeway") is None
    assert find_concept(vault, "") is None


def test_create_when_absent_and_lint_clean(vault):
    result = ensure_concept(vault, "Leeway", 3, "The sideways push of the wind on the hull.", aliases=["Drift"])
    assert result.created and result.changed and result.title == "Leeway"
    note = parse_note(result.path.read_text(encoding="utf-8"))
    assert note.meta.levels == [3] and note.meta.aliases == ["Drift"]
    assert note.sections[0].title == "Level 3" and "sideways push" in note.sections[0].body
    assert [s.title for s in note.sections] == ["Level 3", "Links"]
    assert find_concept(vault, "drift") == result.path
    write_index(vault, read_taxonomy(vault))  # compile regenerates the index; so must a test
    assert lint_vault(vault).problems == []


def test_second_call_with_the_same_text_changes_nothing(vault):
    ensure_concept(vault, "Leeway", 3, "The sideways push of the wind.")
    before = (vault / "concepts" / "Leeway.md").read_text(encoding="utf-8")
    again = ensure_concept(vault, "LEEWAY", 3, "The sideways push of the wind.")
    assert not again.created and not again.changed
    assert (vault / "concepts" / "Leeway.md").read_text(encoding="utf-8") == before
    assert len(list((vault / "concepts").glob("*.md"))) == 2


def test_new_level_slots_into_order_and_updates_frontmatter(vault):
    path = vault / "concepts" / "Tidal stream.md"  # levels [1, 3]
    result = ensure_concept(vault, "tidal stream", 2, "Between the two: rate and set from an atlas.")
    assert result.path == path and not result.created and result.changed
    note = parse_note(path.read_text(encoding="utf-8"))
    assert note.meta.levels == [1, 2, 3]
    assert [s.title for s in note.sections] == ["Level 1", "Level 2", "Level 3", "Links", "Cards"]
    assert "levels: [1, 2, 3]" in path.read_text(encoding="utf-8")
    # Everything that was there is still there, byte for byte.
    assert "The sea moves sideways as well as up and down." in path.read_text(encoding="utf-8")
    assert "- [[L3-NAV-01a]] — example-of" in path.read_text(encoding="utf-8")
    write_index(vault, read_taxonomy(vault))  # compile regenerates the index; so must a test
    assert lint_vault(vault).problems == []


def test_existing_level_grows_by_a_paragraph_never_rewritten(vault):
    path = vault / "concepts" / "Tidal stream.md"
    original_level_3 = parse_note(path.read_text(encoding="utf-8")).sections[1].body
    ensure_concept(vault, "Tidal stream", 3, "A new paragraph about neaps and springs.")
    section = parse_note(path.read_text(encoding="utf-8")).sections[1]
    assert section.title == "Level 3"
    assert section.body.startswith(original_level_3)
    assert section.body.endswith("A new paragraph about neaps and springs.")


def test_a_level_just_added_grows_instead_of_being_added_twice(vault):
    # Seen draining a fan-out: two notes of one level proposed the same
    # concept, which had only a higher level. The second was refused for a
    # duplicate section instead of growing the one the first had added.
    path = vault / "concepts" / "Tidal stream.md"
    ensure_concept(vault, "Tidal stream", 2, "First paragraph at level two.")
    result = ensure_concept(vault, "Tidal stream", 2, "Second paragraph at level two.")
    assert result.changed
    note = parse_note(path.read_text(encoding="utf-8"))
    assert [s.title for s in note.sections].count("Level 2") == 1
    level_2 = next(s for s in note.sections if s.title == "Level 2").body
    assert "First paragraph" in level_2 and "Second paragraph" in level_2


@pytest.mark.parametrize("level", [2, 3])  # a new section, and one that exists
def test_proposal_text_carrying_its_own_heading_cannot_duplicate_a_section(vault, level):
    # The model sometimes writes the section heading into the concept block.
    # Pasted in as it stands, that heading doubled the section and the write
    # gate refused the whole proposal: "sections for [1, 1, 3]".
    path = vault / "concepts" / "Tidal stream.md"
    result = ensure_concept(
        vault, "Tidal stream", level,
        f"## Level {level}\n\nThe paragraph itself.\n\n## Why it matters\n\nA subheading the model added.",
    )
    assert result.changed
    note = parse_note(path.read_text(encoding="utf-8"))
    titles = [s.title for s in note.sections]
    assert titles.count(f"Level {level}") == 1 and "Why it matters" not in titles
    body = next(s for s in note.sections if s.title == f"Level {level}").body
    assert "The paragraph itself." in body and "### Why it matters" in body


def test_a_new_concept_from_text_with_a_heading_has_one_section(vault):
    result = ensure_concept(vault, "Slack water", 1, "## Level 1\n\nThe stream at rest between tides.")
    note = parse_note(result.path.read_text(encoding="utf-8"))
    assert [s.title for s in note.sections] == ["Level 1", "Links"]


def test_blank_text_and_unusable_titles_are_refused(vault):
    with pytest.raises(ConceptError, match="needs text"):
        ensure_concept(vault, "Leeway", 3, "   ")
    with pytest.raises(ConceptError, match="not a usable concept title"):
        ensure_concept(vault, "...", 3, "x")
    assert not (vault / "concepts" / "....md").exists()
