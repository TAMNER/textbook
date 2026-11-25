"""Reconciling a compiled draft with the note on disk."""

import shutil
from pathlib import Path

import pytest

from textbook.merge import MergeRefused, reconcile_outcome, write_outcome
from textbook.notes import parse_note
from textbook.write import get_section, split_frontmatter

FIXTURE = Path(__file__).parent / "fixtures" / "vault"


@pytest.fixture
def vault(tmp_path):
    root = tmp_path / "vault"
    shutil.copytree(FIXTURE, root)
    return root


def draft_for(root: Path, name: str, plain: str, points: str, **extra: str) -> str:
    """A draft from the skeleton on disk: sections filled, status draft."""
    text = (root / "outcomes" / f"{name}.md").read_text(encoding="utf-8")
    head, body = split_frontmatter(text)
    head = head.replace("status: empty", "status: draft").replace("status: reviewed", "status: draft")
    from textbook.write import set_section, insert_section_before
    body = set_section(body, "In plain words", plain)
    body = set_section(body, "Key points", points)
    for title, content in extra.items():
        title = title.replace("_", " ")
        if get_section(body, title) is None:
            body = insert_section_before(body, "Links", title, content)
        else:
            body = set_section(body, title, content)
    return head + body


def test_first_compile_fills_the_skeleton_and_records_the_source(vault):
    draft = draft_for(vault, "L3-NAV-01c", "Leave when the stream turns.", "- Work back from the gate.")
    assert write_outcome(vault, "L3-NAV-01c", draft, sources=["almanac"]) is True
    note = parse_note((vault / "outcomes" / "L3-NAV-01c.md").read_text(encoding="utf-8"))
    assert note.meta.status == "draft" and note.meta.sources == ["almanac"]
    assert get_section(note.body, "In plain words") == "Leave when the stream turns."


def test_second_source_grows_sources_and_keeps_identity(vault):
    write_outcome(vault, "L3-NAV-01c", draft_for(vault, "L3-NAV-01c", "One.", "- a"), sources=["almanac"])
    draft = draft_for(vault, "L3-NAV-01c", "One, and two.", "- a\n- b")
    write_outcome(vault, "L3-NAV-01c", draft, sources=["pilot"])
    note = parse_note((vault / "outcomes" / "L3-NAV-01c.md").read_text(encoding="utf-8"))
    assert note.meta.sources == ["almanac", "pilot"]
    assert note.meta.statement.startswith("Choose a departure time")
    assert get_section(note.body, "Key points") == "- a\n- b"


def test_rerun_on_unchanged_input_changes_nothing(vault):
    draft = draft_for(vault, "L3-NAV-01c", "One.", "- a")
    assert write_outcome(vault, "L3-NAV-01c", draft, sources=["almanac"]) is True
    path = vault / "outcomes" / "L3-NAV-01c.md"
    before = path.read_bytes()
    assert write_outcome(vault, "L3-NAV-01c", draft, sources=["almanac"]) is False
    assert path.read_bytes() == before


def test_discrepancies_need_two_sources_and_text(vault):
    draft = draft_for(vault, "L3-NAV-01c", "One.", "- a", Discrepancies="The almanac says six hours; the pilot says five.")
    with pytest.raises(MergeRefused, match="needs two sources to disagree"):
        reconcile_outcome(None, draft, sources=["almanac"])
    merged = reconcile_outcome(None, draft, sources=["almanac", "pilot"])
    assert "## Discrepancies" in merged
    blank = draft_for(vault, "L3-NAV-01c", "One.", "- a", Discrepancies="")
    with pytest.raises(MergeRefused, match="Discrepancies section is blank"):
        reconcile_outcome(None, blank, sources=["almanac", "pilot"])


def test_identity_fields_cannot_change(vault):
    existing = (vault / "outcomes" / "L3-NAV-01a.md").read_text(encoding="utf-8")
    draft = draft_for(vault, "L3-NAV-01a", "x", "- y").replace("year: 2027", "year: 2028")
    with pytest.raises(MergeRefused, match="draft changes year"):
        reconcile_outcome(existing, draft, sources=["fixture"])
    other = draft_for(vault, "L3-NAV-01b", "x", "- y")
    with pytest.raises(MergeRefused, match="draft changes id"):
        reconcile_outcome(existing, other, sources=["fixture"])
    with pytest.raises(MergeRefused, match="draft changes id"):
        write_outcome(vault, "L3-NAV-01a", other, sources=["fixture"])
    (vault / "outcomes" / "L3-NAV-01a.md").unlink()  # with no note on disk, the id check is the last line
    with pytest.raises(MergeRefused, match="draft is for L3-NAV-01b, not L3-NAV-01a"):
        write_outcome(vault, "L3-NAV-01a", other, sources=["fixture"])


def test_existing_cards_survive_a_draft_without_cards(vault):
    existing = (vault / "outcomes" / "L3-NAV-01a.md").read_text(encoding="utf-8")
    draft = draft_for(vault, "L3-NAV-01a", "Rewritten.", "- new point")
    from textbook.write import set_section
    head, body = split_frontmatter(draft)
    draft = head + set_section(body, "Cards", "")
    merged = reconcile_outcome(existing, draft, sources=["fixture"])
    note = parse_note(merged)
    assert len(note.cards) == 3 and get_section(note.body, "In plain words") == "Rewritten."


def test_reviewed_survives_only_an_unchanged_body(vault):
    path = vault / "outcomes" / "L3-NAV-01b.md"  # reviewed in the fixture
    existing = path.read_text(encoding="utf-8")
    same = reconcile_outcome(existing, existing, sources=["fixture"])
    assert parse_note(same).meta.status == "reviewed"
    changed = reconcile_outcome(existing, existing.replace("Add the stream", "Add the tide"), sources=["fixture"])
    assert parse_note(changed).meta.status == "draft"


def test_a_sixth_link_in_the_draft_is_refused_and_nothing_written(vault):
    path = vault / "outcomes" / "L3-NAV-01c.md"
    before = path.read_text(encoding="utf-8")
    links = "\n".join(f"- [[L3-NAV-01a]] — see-also: {i}" if i == 0 else f"- [[Note {i}]] — see-also: {i}" for i in range(6))
    draft = draft_for(vault, "L3-NAV-01c", "x", "- y", Links=links)
    with pytest.raises(MergeRefused, match="6 links, but a note may carry at most 5"):
        write_outcome(vault, "L3-NAV-01c", draft, sources=["fixture"])
    assert path.read_text(encoding="utf-8") == before


def test_a_draft_that_is_not_an_outcome_or_has_no_sources_is_refused(vault):
    concept = (vault / "concepts" / "Tidal stream.md").read_text(encoding="utf-8")
    with pytest.raises(MergeRefused, match="not an outcome note"):
        reconcile_outcome(None, concept, sources=["x"])
    draft = draft_for(vault, "L3-NAV-01c", "x", "- y")
    with pytest.raises(MergeRefused, match="no sources"):
        reconcile_outcome(None, draft, sources=[])
    with pytest.raises(MergeRefused, match="draft: "):
        reconcile_outcome(None, "not a note", sources=["x"])
