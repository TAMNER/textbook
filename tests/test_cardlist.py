"""`textbook cards compile` and `textbook cards export --apkg`.

The fixture vault carries five card blocks, one of which already has an id.
Every test copies it to a temporary directory and asserts on the files.
"""

import json
import shutil
from pathlib import Path

import pytest

from textbook.apkg import BASIC_MODEL_ID, CLOZE_MODEL_ID, anki_html, export_apkg, inspect_apkg
from textbook.cardlist import CARDS_JSON, assign_ids, compile_cards, read_cards_json
from textbook.cli import main
from textbook.lint import lint_vault
from textbook.notes import parse_note
from textbook.taxonomy import read_taxonomy

FIXTURE = Path(__file__).parent / "fixtures" / "vault"


@pytest.fixture
def vault(tmp_path):
    root = tmp_path / "vault"
    shutil.copytree(FIXTURE, root)
    return root


def note(root: Path, rel: str) -> Path:
    return root / rel


# --- ids ---------------------------------------------------------------------


def test_assign_ids_writes_an_id_after_type_and_keeps_existing_ones():
    text = "## Cards\n\n```card\ntype: basic\nQ: q\nA: a\n```\n\n```card\ntype: cloze\nid: L3-X-01a-07\nText: {{c1::x}}\n```\n\n```card\nQ: no type line\nA: a\n```\n"
    new, assigned = assign_ids(text, "L3-X-01a")
    assert assigned == ["L3-X-01a-01", "L3-X-01a-02"]
    assert "```card\ntype: basic\nid: L3-X-01a-01\nQ: q" in new
    assert "id: L3-X-01a-07" in new
    assert "```card\nid: L3-X-01a-02\nQ: no type line" in new


def test_assign_ids_skips_ordinals_already_taken():
    text = "```card\ntype: basic\nid: N-01\nQ: q\nA: a\n```\n```card\ntype: basic\nQ: q\nA: a\n```\n"
    _, assigned = assign_ids(text, "N")
    assert assigned == ["N-02"]


def test_concept_titles_with_spaces_become_safe_ids():
    _, assigned = assign_ids("```card\ntype: basic\nQ: q\nA: a\n```\n", "Tidal stream")
    assert assigned == ["Tidal-stream-01"]


# --- compile -----------------------------------------------------------------


def test_compile_assigns_ids_once_and_writes_them_back(vault):
    report = compile_cards(vault)
    assert report.ok
    assigned = sorted(card_id for _, card_id in report.assigned)
    assert assigned == ["L3-NAV-01a-01", "L3-NAV-01a-02", "L3-NAV-01a-03", "Tidal-stream-01"]
    text = note(vault, "outcomes/L3-NAV-01a.md").read_text(encoding="utf-8")
    assert "type: basic\nid: L3-NAV-01a-01\n" in text
    assert parse_note(text).cards[0].id == "L3-NAV-01a-01"
    assert note(vault, "outcomes/L3-NAV-01b.md").read_text(encoding="utf-8").count("fixture-calc-0001") == 1
    assert lint_vault(vault).ok

    again = compile_cards(vault)
    assert again.assigned == [] and not again.json_changed


def test_editing_an_answer_keeps_the_id_and_a_new_block_gets_a_new_one(vault):
    compile_cards(vault)
    path = note(vault, "outcomes/L3-NAV-01a.md")
    text = path.read_text(encoding="utf-8").replace("A: 2 knots. Speed over ground is boat speed minus the opposing stream.", "A: Two knots.")
    text = text.replace(
        "\n## Navigation\n",
        "\n```card\ntype: basic\nQ: What reverses roughly every six hours?\nA: The tidal stream.\n```\n\n## Navigation\n",
    )
    path.write_text(text, encoding="utf-8")
    report = compile_cards(vault)
    assert [c for _, c in report.assigned] == ["L3-NAV-01a-04"]
    by_id = {c["id"]: c for c in report.cards}
    assert by_id["L3-NAV-01a-01"]["back"] == "Two knots."
    assert by_id["L3-NAV-01a-04"]["front"] == "What reverses roughly every six hours?"


def test_json_carries_every_field_and_inherits_level_and_outcome(vault):
    compile_cards(vault)
    cards = read_cards_json(vault)
    assert len(cards) == 5
    keys = {"id", "outcome", "unit", "concept", "level", "levels", "type", "front", "back", "front_latex", "back_latex", "tags", "note", "line", "marks", "rubric"}
    assert all(set(c) == keys for c in cards)
    calc = next(c for c in cards if c["id"] == "fixture-calc-0001")
    assert (calc["outcome"], calc["unit"], calc["level"], calc["type"]) == ("L3-NAV-01b", "L3-NAV-01", 3, "calc")
    assert calc["note"] == "outcomes/L3-NAV-01b.md" and "L3-NAV-01b" in calc["tags"] and "coastal" in calc["tags"]
    cloze = next(c for c in cards if c["type"] == "cloze")
    assert cloze["front"].startswith("A tidal stream reverses") and cloze["back"] == ""
    concept = next(c for c in cards if c["concept"])
    assert (concept["concept"], concept["level"], concept["levels"], concept["outcome"]) == ("Tidal stream", None, [1, 3], None)
    assert "concept" in concept["tags"] and "L1" in concept["tags"]
    # the block itself never repeats what the note carries
    for c in cards:
        block = note(vault, c["note"]).read_text(encoding="utf-8").splitlines()[c["line"]:c["line"] + 6]
        assert not any(line.startswith(("level:", "outcome:", "unit:")) for line in block)


def test_recompile_on_unchanged_input_changes_nothing(vault):
    compile_cards(vault)
    before = {p: p.read_bytes() for p in vault.rglob("*") if p.is_file()}
    report = compile_cards(vault)
    assert not report.changed
    assert {p: p.read_bytes() for p in vault.rglob("*") if p.is_file()} == before


def test_malformed_block_fails_with_path_and_line_and_writes_nothing(vault, capsys):
    path = note(vault, "outcomes/L3-NAV-01a.md")
    path.write_text(path.read_text(encoding="utf-8").replace("type: cloze", "type: riddle"), encoding="utf-8")
    before = {p: p.read_bytes() for p in vault.rglob("*") if p.is_file()}
    assert main(["cards", "compile", str(vault)]) == 1
    out = capsys.readouterr().out
    assert "INVALID  outcomes/L3-NAV-01a.md: card at line" in out and "riddle" in out
    assert not (vault / CARDS_JSON).exists()
    assert {p: p.read_bytes() for p in vault.rglob("*") if p.is_file()} == before


def test_duplicate_id_across_notes_is_refused(vault):
    path = note(vault, "outcomes/L3-NAV-01c.md")
    path.write_text(path.read_text(encoding="utf-8").replace("## Cards\n", "## Cards\n\n```card\ntype: basic\nid: fixture-calc-0001\nQ: q\nA: a\n```\n"), encoding="utf-8")
    report = compile_cards(vault)
    assert not report.ok and "already used" in report.problems[0].message


# --- essay cards ---------------------------------------------------------------

ESSAY_BLOCK = (
    "```card\n"
    "type: essay\n"
    "Q: Discuss two reasons a foul stream costs more than a headwind.\n"
    "Marks: 4\n"
    "A: A model answer in prose. May run over several lines.\n"
    "Rubric:\n"
    "- 2 | Names that the stream moves the water itself\n"
    "- 2 | Shows speed over ground falls by the full stream rate\n"
    "```\n"
)


def add_essay(root: Path) -> None:
    path = note(root, "outcomes/L3-NAV-01c.md")
    path.write_text(path.read_text(encoding="utf-8").replace("## Cards\n", "## Cards\n\n" + ESSAY_BLOCK), encoding="utf-8")


def test_essay_entry_carries_marks_and_rubric(vault):
    add_essay(vault)
    report = compile_cards(vault)
    assert report.ok
    essay = next(c for c in report.cards if c["type"] == "essay")
    assert essay["id"] == "L3-NAV-01c-01"
    assert essay["marks"] == 4
    assert essay["rubric"] == [
        {"marks": 2, "point": "Names that the stream moves the water itself"},
        {"marks": 2, "point": "Shows speed over ground falls by the full stream rate"},
    ]
    assert "type-essay" in essay["tags"]
    assert essay["front"].startswith("Discuss two reasons") and essay["back"].startswith("A model answer")
    basic = next(c for c in report.cards if c["type"] == "basic")
    assert basic["marks"] is None and basic["rubric"] is None
    assert read_cards_json(vault) == report.cards


def test_apkg_and_feed_skip_essay_cards(vault, tmp_path):
    from textbook.feed import export_feed

    add_essay(vault)
    compile_cards(vault)
    cards = read_cards_json(vault)
    essay_id = next(c["id"] for c in cards if c["type"] == "essay")
    others = [c for c in cards if c["type"] != "essay"]
    assert len(others) == 5

    out = tmp_path / "wiki.apkg"
    report = export_apkg(cards, out, read_taxonomy(vault))
    guids = inspect_apkg(out)["guids"]
    assert essay_id not in guids and report.notes == len(others) == len(guids)

    feed = export_feed(cards, tmp_path / "feed", vault)
    shipped = json.loads(feed.path.read_text(encoding="utf-8"))
    assert essay_id not in {c["id"] for c in shipped}
    assert feed.cards == len(others) == len(shipped)


# --- compile writes cards ------------------------------------------------------


def test_note_body_extraction_keeps_card_fences_nested_in_the_markdown_fence():
    from textbook.model import extract_note_body

    reply = (
        "Thinking aloud first.\n\n```markdown\n## In plain words\n\nTwo jars.\n\n## Key points\n\n- One.\n\n"
        "## Links\n\n## Cards\n\n```card\ntype: basic\nQ: q\nA: a\n```\n\n```card\ntype: cloze\nText: {{c1::x}}\n```\n```\n\nDone.\n"
    )
    body = extract_note_body(reply)
    assert body.startswith("## In plain words") and body.rstrip().endswith("```")
    assert body.count("```card") == 2 and "Done." not in body
    note = parse_note("---\ntype: outcome\nid: L3-SM-01a\nlevel: 3\nunit: '[[L3-SM-01]]'\nstatement: s\nyear: 2027\nstatus: draft\n---\n\n" + body)
    assert [c.type for c in note.cards] == ["basic", "cloze"]


# --- apkg --------------------------------------------------------------------


def test_math_delimiters_are_rewritten_for_mathjax():
    assert anki_html("$v = d/t$ and\n$$t = \\frac{d}{v}$$") == "\\(v = d/t\\) and<br>\\[t = \\frac{d}{v}\\]"
    assert anki_html("{{c1::six}} hours") == "{{c1::six}} hours"


def test_package_has_one_note_per_card_with_guid_equal_to_id_and_two_models(vault, tmp_path):
    compile_cards(vault)
    out = tmp_path / "wiki.apkg"
    report = export_apkg(read_cards_json(vault), out, read_taxonomy(vault))
    seen = inspect_apkg(out)
    assert report.notes == 5 and sorted(seen["guids"]) == sorted(c["id"] for c in read_cards_json(vault))
    assert seen["model_ids"] == sorted([BASIC_MODEL_ID, CLOZE_MODEL_ID])
    assert seen["deck_names"] == ["Small-boat navigation::Concepts", "Small-boat navigation::L3-NAV-01 Passage planning in tidal waters"]


def test_two_exports_carry_the_same_guids_so_a_reimport_updates_in_place(vault, tmp_path):
    compile_cards(vault)
    first, second = tmp_path / "a.apkg", tmp_path / "b.apkg"
    export_apkg(read_cards_json(vault), first, read_taxonomy(vault))
    path = note(vault, "outcomes/L3-NAV-01b.md")
    path.write_text(path.read_text(encoding="utf-8").replace("about 1 h 43 min", "about 1 h 43 min, call it two hours"), encoding="utf-8")
    compile_cards(vault)
    export_apkg(read_cards_json(vault), second, read_taxonomy(vault))
    assert inspect_apkg(first)["guids"] == inspect_apkg(second)["guids"]


def test_cli_end_to_end(vault, tmp_path, capsys):
    assert main(["cards", "export", str(vault), "--apkg", str(tmp_path / "x.apkg")]) == 1
    assert "cards compile" in capsys.readouterr().err
    assert main(["cards", "compile", str(vault)]) == 0
    out = capsys.readouterr().out
    assert "assigned L3-NAV-01a-01 in outcomes/L3-NAV-01a.md" in out and "5 card(s) in _build/cards.json." in out
    assert main(["cards", "compile", str(vault)]) == 0
    assert "(unchanged)" in capsys.readouterr().out
    assert main(["cards", "export", str(vault)]) == 2
    assert main(["cards", "export", str(vault), "--apkg", str(tmp_path / "x.apkg")]) == 0
    assert "5 note(s) written" in capsys.readouterr().out
    assert json.loads((vault / CARDS_JSON).read_text(encoding="utf-8"))[0]["id"]
