"""The write gate: a bad note is refused before it touches the disk."""

import shutil
from pathlib import Path

import pytest

from textbook.notes import Link, parse_note
from textbook.write import (
    WriteRefused, get_section, insert_section_before, set_section, split_frontmatter,
    wikilinks_in, write_note,
)

FIXTURE = Path(__file__).parent / "fixtures" / "vault"


@pytest.fixture
def vault(tmp_path):
    root = tmp_path / "vault"
    shutil.copytree(FIXTURE, root)
    return root


def outcome_text(root: Path, name: str = "L3-NAV-01a") -> str:
    return (root / "outcomes" / f"{name}.md").read_text(encoding="utf-8")


# --- sections --------------------------------------------------------------------


def test_split_frontmatter_keeps_every_byte():
    text = "---\ntype: concept\nlevels: [1]\n---\n\n## Level 1\n\nbody\n"
    head, body = split_frontmatter(text)
    assert head + body == text
    assert head.endswith("---\n") and body.startswith("\n## Level 1")
    assert split_frontmatter("no frontmatter") == ("", "no frontmatter")


def test_set_section_touches_only_that_section(vault):
    text = outcome_text(vault)
    head, body = split_frontmatter(text)
    new_body = set_section(body, "Key points", "- one\n- two")
    assert get_section(new_body, "Key points") == "- one\n- two"
    for title in ("In plain words", "Links", "Cards"):
        assert get_section(new_body, title) == get_section(body, title)
    assert new_body.count("## ") == body.count("## ")


def test_set_section_ignores_headings_inside_card_fences(vault):
    _, body = split_frontmatter(outcome_text(vault))
    body = set_section(body, "Cards", "```card\ntype: basic\nQ: ## not a heading\nA: right\n```")
    assert get_section(body, "Cards").startswith("```card")
    assert set_section(body, "Links", "") .count("## ") == body.count("## ")


def test_set_section_refuses_a_missing_section():
    with pytest.raises(WriteRefused, match="no section 'Formulas'"):
        set_section("## Links\n", "Formulas", "x")


def test_insert_section_before_keeps_order():
    body = "## In plain words\n\ntext\n\n## Links\n\n## Cards\n"
    out = insert_section_before(body, "Links", "Formulas", "$x$")
    assert out == "## In plain words\n\ntext\n\n## Formulas\n\n$x$\n\n## Links\n\n## Cards\n"


# --- links -------------------------------------------------------------------------


def test_wikilinks_in_finds_targets_with_aliases_and_anchors():
    assert wikilinks_in("see [[A]] and [[B|b]] and [[C#sec]] and [[A]]") == ["A", "B", "C", "A"]


def test_write_note_validates_before_writing(vault):
    path = vault / "outcomes" / "L3-NAV-01a.md"
    before = path.read_text(encoding="utf-8")
    with pytest.raises(WriteRefused, match="unknown note type"):
        write_note(path, before.replace("type: outcome", "type: atom"))
    assert path.read_text(encoding="utf-8") == before


def test_write_note_is_a_no_op_on_identical_text(vault):
    path = vault / "outcomes" / "L3-NAV-01a.md"
    assert write_note(path, path.read_text(encoding="utf-8"), root=vault) is False
    assert write_note(path, path.read_text(encoding="utf-8") + "\n", root=vault) is True
