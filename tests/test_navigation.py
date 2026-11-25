"""The generated Navigation footer: previous, up, next, and the card search.

Every test loads an invented outline into a temporary vault and asserts on
the notes that result.
"""

from pathlib import Path

import pytest

from textbook.cli import main
from textbook.layout import init_vault
from textbook.lint import lint_vault
from textbook.load import load_outline
from textbook.merge import reconcile_outcome
from textbook.navigation import SECTION, drop_footer
from textbook.notes import parse_note
from textbook.write import get_section, set_section, split_frontmatter

OUTLINE = """\
year: 2027
level: III
topic AB: First Topic
module 1: One Module
The candidate should be able to:
a. describe the first invented idea
b. explain the second invented idea
module 2: Another Module
The candidate should be able to:
a. calculate the third invented idea
topic CD: Second Topic
module 1: Last Module
The candidate should be able to:
a. contrast the fourth invented idea with the fifth
"""

LEVEL_ONE = """\
year: 2024
level: I
topic EF: Early Topic
module 1: Early Module
The candidate should be able to:
a. define the earliest invented idea
"""


@pytest.fixture
def loaded(tmp_path):
    root = tmp_path / "vault"
    init_vault(root)
    outline = tmp_path / "outline.txt"
    outline.write_text(OUTLINE, encoding="utf-8")
    load_outline(root, outline, "syllabus")
    return root


def footer(root: Path, oid: str) -> str:
    text = (root / "outcomes" / f"{oid}.md").read_text(encoding="utf-8")
    return get_section(split_frontmatter(text)[1], SECTION) or ""


def test_a_loaded_vault_has_a_footer_on_every_outcome_and_lints_clean(loaded):
    for oid in ("L3-AB-01a", "L3-AB-01b", "L3-AB-02a", "L3-CD-01a"):
        assert footer(loaded, oid)
    assert lint_vault(loaded).ok


def test_the_chain_runs_across_units_and_topics_in_catalogue_order(loaded):
    first, middle, crossing, last = (
        footer(loaded, oid) for oid in ("L3-AB-01a", "L3-AB-01b", "L3-AB-02a", "L3-CD-01a")
    )
    assert "Previous" not in first and "[[L3-AB-01b|" in first
    assert "[[L3-AB-01a|" in middle and "[[L3-AB-02a|" in middle
    assert "[[L3-AB-01b|" in crossing and "[[L3-CD-01a|" in crossing
    assert "[[L3-AB-02a|" in last and "Next" not in last


def test_the_footer_names_its_unit_and_its_card_search(loaded):
    text = footer(loaded, "L3-AB-02a")
    assert "↑ Learning module: [[L3-AB-02|L3-AB-02 · Another Module]]" in text
    assert "`tag:L3-AB-02a`" in text
    assert "L3-AB-01b · explain the second invented idea" in text


def test_levels_are_chained_separately(loaded, tmp_path):
    outline = tmp_path / "level-one.txt"
    outline.write_text(LEVEL_ONE, encoding="utf-8")
    load_outline(loaded, outline, "syllabus")
    only = footer(loaded, "L1-EF-01a")
    assert "Previous" not in only and "Next" not in only
    assert "L1-EF" not in footer(loaded, "L3-CD-01a")
    assert lint_vault(loaded).ok


def test_the_footer_is_outside_the_link_cap(loaded):
    note = parse_note((loaded / "outcomes" / "L3-AB-01b.md").read_text(encoding="utf-8"))
    assert note.links == []


def test_a_hand_edited_footer_is_stale_and_cfa_index_repairs_it(loaded):
    path = loaded / "outcomes" / "L3-AB-01b.md"
    path.write_text(path.read_text(encoding="utf-8").replace("→ Next", "→ Onwards"), encoding="utf-8")
    (problem,) = lint_vault(loaded).problems
    assert problem.path.name == "L3-AB-01b.md" and "stale" in problem.message
    assert main(["index", str(loaded)]) == 0
    assert lint_vault(loaded).ok and "→ Next" in footer(loaded, "L3-AB-01b")


def test_a_note_that_lost_its_footer_gets_it_back_in_place(loaded):
    path = loaded / "outcomes" / "L3-AB-01a.md"
    full = path.read_text(encoding="utf-8")
    head, body = split_frontmatter(full)
    path.write_text(head + drop_footer(body), encoding="utf-8")
    assert not lint_vault(loaded).ok
    main(["index", str(loaded)])
    assert path.read_text(encoding="utf-8") == full


def _drafted(text: str) -> str:
    return text.replace("status: empty", "status: draft").replace(
        "## In plain words\n", "## In plain words\n\nAn idea.\n"
    ).replace("## Key points\n", "## Key points\n\n- One.\n")


def test_a_merge_keeps_the_footer_on_disk_and_a_reviewed_note_stays_reviewed(loaded):
    path = loaded / "outcomes" / "L3-AB-01b.md"
    existing = _drafted(path.read_text(encoding="utf-8")).replace("status: draft", "status: reviewed")
    existing = existing.replace("sources: []", "sources: [book]")
    head, body = split_frontmatter(existing)
    draft = head + drop_footer(body)  # what compile hands the merge: no footer

    merged = reconcile_outcome(existing, draft, sources=["book"])

    assert "status: reviewed" in merged
    assert get_section(split_frontmatter(merged)[1], SECTION) == footer(loaded, "L3-AB-01b")


def test_a_card_added_below_the_footer_is_moved_into_cards_not_lost(loaded):
    path = loaded / "outcomes" / "L3-AB-01a.md"
    card = "```card\ntype: basic\nQ: Where does a new card go?\nA: Under Cards.\n```"
    path.write_text(path.read_text(encoding="utf-8") + "\n" + card + "\n", encoding="utf-8")
    (problem,) = lint_vault(loaded).problems
    assert "textbook index" in problem.message

    main(["index", str(loaded)])

    note = parse_note(path.read_text(encoding="utf-8"))
    assert [c.section for c in note.cards] == ["Cards"]
    assert note.sections[-1].title == SECTION and "Where does" not in note.sections[-1].body
    assert lint_vault(loaded).ok


def test_an_unclosed_fence_never_earns_a_second_footer(loaded):
    path = loaded / "outcomes" / "L3-AB-01a.md"
    text = path.read_text(encoding="utf-8").replace("\n## Navigation\n", "\n````\n\n## Navigation\n")
    path.write_text(text, encoding="utf-8")
    main(["index", str(loaded)])
    main(["index", str(loaded)])
    assert path.read_text(encoding="utf-8").count("## Navigation") == 1


def test_the_footer_carries_a_control_that_marks_the_note_reviewed(loaded):
    text = footer(loaded, "L3-AB-01a")
    assert "`INPUT[inlineSelect(option(draft), option(reviewed)):status]`" in text


def test_using_the_control_stales_only_the_catalogue_never_the_note(loaded):
    """The catalogue counts notes by status, so it must be regenerated after
    a flip; the note and its footer are untouched by one."""
    path = loaded / "outcomes" / "L3-AB-01a.md"
    head, body = split_frontmatter(path.read_text(encoding="utf-8"))
    body = set_section(body, "In plain words", "An invented idea, said plainly.")
    body = set_section(body, "Key points", "- The first invented point.")
    path.write_text(head.replace("status: empty", "status: draft", 1) + body, encoding="utf-8")
    assert main(["index", str(loaded)]) == 0 and lint_vault(loaded).ok

    path.write_text(path.read_text(encoding="utf-8").replace("status: draft", "status: reviewed", 1), encoding="utf-8")

    stale = {problem.path.name for problem in lint_vault(loaded).problems}
    assert stale == {"index.md", "index-L3.md"}
    assert main(["index", str(loaded)]) == 0 and lint_vault(loaded).ok


def test_regenerating_never_mistakes_the_control_for_a_stray_card(loaded):
    before = (loaded / "outcomes" / "L3-AB-01a.md").read_text(encoding="utf-8")
    assert main(["index", str(loaded)]) == 0
    assert (loaded / "outcomes" / "L3-AB-01a.md").read_text(encoding="utf-8") == before


def test_index_writes_lf_whatever_the_platform(loaded):
    """Notes are compared byte for byte and the repository is LF; a CRLF
    write on Windows shows every regenerated note as changed."""
    assert main(["index", str(loaded)]) == 0
    written = [loaded / "index.md", loaded / "outcomes" / "L3-AB-01a.md"]
    assert [p.name for p in written if b"\r\n" in p.read_bytes()] == []


def test_a_footer_written_under_the_tools_earlier_name_is_not_stale(tmp_path):
    """A vault built when the tool had another name carries that name in the
    marker of every note. It is read as the marker and left alone: renaming
    the tool must not rewrite every note."""
    from textbook.index import stale_index_files, write_index
    from textbook.navigation import LEGACY_MARKERS, MARKER, navigation_updates
    from textbook.taxonomy import read_taxonomy

    import shutil

    root = tmp_path / "v"
    shutil.copytree(Path(__file__).parent / "fixtures" / "vault", root)
    taxonomy = read_taxonomy(root)
    write_index(root, taxonomy)
    assert stale_index_files(root, taxonomy) == []
    note = root / "outcomes" / "L3-NAV-01a.md"
    old = note.read_text(encoding="utf-8").replace(MARKER, LEGACY_MARKERS[0])
    assert LEGACY_MARKERS[0] in old
    note.write_text(old, encoding="utf-8")
    assert navigation_updates(root, taxonomy) == {}
    assert stale_index_files(root, taxonomy) == []
    write_index(root, taxonomy)
    assert note.read_text(encoding="utf-8") == old
    # Drifted for a real reason, it is rewritten, and then with today's marker.
    note.write_text(old.replace("- ↑ ", "- ↑ gone "), encoding="utf-8")
    assert list(navigation_updates(root, taxonomy)) == [Path("outcomes/L3-NAV-01a.md")]
    write_index(root, taxonomy)
    assert MARKER in note.read_text(encoding="utf-8") and LEGACY_MARKERS[0] not in note.read_text(encoding="utf-8")
