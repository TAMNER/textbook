"""The study app's catalogue: the tree, coverage and search.

Every test copies the fixture vault to a temporary directory and changes the
copy. The fixture holds one level (3), one topic (NAV), one unit (L3-NAV-01)
with three outcomes: 01a draft with three cards, 01b reviewed with one card,
01c empty with none; and one concept, `Tidal stream`, with one card.
"""

import json
import shutil
from pathlib import Path

import pytest

from textbook.study.catalogue import (
    CatalogueError,
    Coverage,
    approved_notes,
    build_tree,
    cards_under,
    coverage,
    find,
    labels,
    levels,
    load_cards,
    outcomes_under,
    search,
)

FIXTURE = Path(__file__).parent / "fixtures" / "vault"


@pytest.fixture
def vault(tmp_path):
    root = tmp_path / "vault"
    shutil.copytree(FIXTURE, root)
    return root


def set_status(root: Path, stem: str, old: str, new: str) -> None:
    path = root / "outcomes" / f"{stem}.md"
    text = path.read_text(encoding="utf-8")
    assert f"status: {old}\n" in text
    path.write_text(text.replace(f"status: {old}\n", f"status: {new}\n"), encoding="utf-8")


def add_topics(root: Path) -> None:
    """A second topic listed after NAV, though its code sorts before it, with
    two units of its own."""
    path = root / "_meta" / "taxonomy.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["topics"].append({"code": "ANC", "level": 3, "title": "Anchoring"})
    for number in (1, 2):
        data["units"].append({
            "id": f"L3-ANC-0{number}", "level": 3, "topic": "ANC", "number": number,
            "title": f"Anchoring {number}", "outcomes": [f"L3-ANC-0{number}a"],
        })
        data["outcomes"].append({
            "id": f"L3-ANC-0{number}a", "unit": f"L3-ANC-0{number}",
            "statement": f"Choose an anchorage, part {number}.",
        })
    path.write_text(json.dumps(data), encoding="utf-8")


# --- the tree ------------------------------------------------------------------


def test_tree_shape_follows_the_taxonomy(vault):
    add_topics(vault)
    tree = build_tree(vault, 3, load_cards(vault))
    assert (tree.id, tree.kind, tree.title) == ("L3", "level", "Coastal skipper")
    assert [t.id for t in tree.children] == ["L3-NAV", "L3-ANC"]
    assert [t.kind for t in tree.children] == ["topic", "topic"]
    assert tree.children[0].title == "Navigation"
    assert [u.id for u in tree.children[1].children] == ["L3-ANC-01", "L3-ANC-02"]
    unit = tree.children[0].children[0]
    assert (unit.id, unit.kind, unit.title) == ("L3-NAV-01", "unit", "Passage planning in tidal waters")
    assert [o.id for o in unit.children] == ["L3-NAV-01a", "L3-NAV-01b", "L3-NAV-01c"]
    assert all(o.kind == "outcome" and o.children == [] for o in unit.children)
    for node in (tree, tree.children[0], unit):
        assert node.status is None and node.note is None and node.card_ids == []


def test_outcome_node_carries_status_note_and_its_cards(vault):
    cards = load_cards(vault)
    tree = build_tree(vault, 3, cards)
    a = find(tree, "L3-NAV-01a")
    assert a.status == "draft"
    assert a.note == "outcomes/L3-NAV-01a.md"
    assert a.title == "Explain why a tidal stream changes a passage plan more than a headwind does."
    assert a.card_ids == ["L3-NAV-01a-01", "L3-NAV-01a-02", "L3-NAV-01a-03"]
    assert a.note in {c["note"] for c in cards}
    b = find(tree, "L3-NAV-01b")
    assert (b.status, b.card_ids) == ("reviewed", ["fixture-calc-0001"])
    c = find(tree, "L3-NAV-01c")
    assert (c.status, c.note, c.card_ids) == ("empty", "outcomes/L3-NAV-01c.md", [])


def test_load_cards_never_writes(vault):
    before = (vault / "outcomes" / "L3-NAV-01a.md").read_text(encoding="utf-8")
    cards = load_cards(vault)
    assert {c["id"] for c in cards} >= {"L3-NAV-01a-01", "fixture-calc-0001", "Tidal-stream-01"}
    assert (vault / "outcomes" / "L3-NAV-01a.md").read_text(encoding="utf-8") == before
    assert not (vault / "_build").exists()


def test_outcome_without_a_note_is_empty(vault):
    (vault / "outcomes" / "L3-NAV-01a.md").unlink()
    tree = build_tree(vault, 3, load_cards(vault))
    a = find(tree, "L3-NAV-01a")
    assert (a.status, a.note, a.card_ids) == ("empty", None, [])
    assert a.title.startswith("Explain why a tidal stream")


def test_unknown_level_raises(vault):
    with pytest.raises(CatalogueError, match="2"):
        build_tree(vault, 2, [])
    (vault / "_meta" / "taxonomy.json").unlink()
    with pytest.raises(CatalogueError, match="taxonomy"):
        build_tree(vault, 3, [])


def test_find_and_cards_under(vault):
    tree = build_tree(vault, 3, load_cards(vault))
    assert find(tree, "L3") is tree
    assert find(tree, "L3-NAV").kind == "topic"
    assert find(tree, "L3-NAV-01").kind == "unit"
    assert find(tree, "L3-NAV-02") is None
    assert find(tree, "../secret") is None
    assert cards_under(tree) == ["L3-NAV-01a-01", "L3-NAV-01a-02", "L3-NAV-01a-03", "fixture-calc-0001"]
    assert cards_under(find(tree, "L3-NAV-01b")) == ["fixture-calc-0001"]
    assert [o.id for o in outcomes_under(tree)] == ["L3-NAV-01a", "L3-NAV-01b", "L3-NAV-01c"]
    assert [o.id for o in outcomes_under(find(tree, "L3-NAV-01c"))] == ["L3-NAV-01c"]


# --- coverage --------------------------------------------------------------------


def test_coverage_rolls_up(vault):
    # Exactly one reviewed note: 01a flipped up, 01b (reviewed in the fixture) down.
    set_status(vault, "L3-NAV-01a", "draft", "reviewed")
    set_status(vault, "L3-NAV-01b", "reviewed", "draft")
    tree = build_tree(vault, 3, load_cards(vault))
    answered = {"L3-NAV-01a-02": (3, 2), "ghost": (9, 9), "Tidal-stream-01": (5, 5)}
    cov = coverage(tree, answered)
    assert isinstance(cov, Coverage)
    assert cov.notes_reviewed == 1
    assert cov.notes_total == 3
    assert cov.cards_seen == 1
    assert cov.cards_total == 4
    assert cov.answers == 3
    assert cov.correct == 2
    assert cov.accuracy == pytest.approx(2 / 3)
    unit = coverage(find(tree, "L3-NAV-01"), answered)
    assert (unit.notes_reviewed, unit.cards_seen, unit.answers) == (1, 1, 3)


def test_coverage_of_an_untouched_node_has_no_accuracy(vault):
    tree = build_tree(vault, 3, load_cards(vault))
    cov = coverage(find(tree, "L3-NAV-01c"), {"L3-NAV-01a-01": (2, 1)})
    assert cov == Coverage(notes_reviewed=0, notes_total=1, cards_seen=0, cards_total=0, answers=0, correct=0)
    assert cov.accuracy is None


def test_approved_notes(vault):
    tree = build_tree(vault, 3, load_cards(vault))
    assert approved_notes(tree) == {"outcomes/L3-NAV-01b.md"}
    set_status(vault, "L3-NAV-01a", "draft", "reviewed")
    tree = build_tree(vault, 3, load_cards(vault))
    assert approved_notes(tree) == {"outcomes/L3-NAV-01a.md", "outcomes/L3-NAV-01b.md"}


# --- search, labels, levels ---------------------------------------------------------


def test_search_ranks_ids_before_statements_and_finds_aliases(vault):
    # "stream" is the concept's filename and words in all three statements.
    hits = search(vault, "STREAM")
    assert hits[0].stem == "Tidal stream" and hits[0].kind == "concept"
    assert [h.stem for h in hits[1:]] == ["L3-NAV-01a", "L3-NAV-01b", "L3-NAV-01c"]
    assert all(h.kind == "outcome" for h in hits[1:])
    # An id match outranks a statement match.
    assert [h.stem for h in search(vault, "01b")][0] == "L3-NAV-01b"
    # Aliases: on an outcome note and on a concept note.
    assert [h.stem for h in search(vault, "passage arithmetic")] == ["L3-NAV-01b"]
    assert [h.stem for h in search(vault, "tidal current")] == ["Tidal stream"]
    # "passage" is 01b's alias, a word in 01a's and 01c's statements, and in
    # the filed answer's question, which comes after the outcomes.
    assert [h.stem for h in search(vault, "passage")] == [
        "L3-NAV-01b", "L3-NAV-01a", "L3-NAV-01c", "2026-09-11-foul-tide-or-headwind"]
    hit = search(vault, "L3-NAV-01a")[0]
    assert hit.title == "Explain why a tidal stream changes a passage plan more than a headwind does."
    assert len(search(vault, "l3-nav", limit=2)) == 2
    assert search(vault, "nothing like this") == []
    assert search(vault, "   ") == []


def test_labels_and_levels(vault):
    words = labels(vault)
    assert (words.level, words.topic, words.unit, words.outcome) == ("Level", "Topic", "Lesson", "Objective")
    assert levels(vault) == [(3, "Coastal skipper")]


def test_search_finds_a_filed_answer_by_its_question_or_its_name(vault):
    question = "Which hurts a passage more, a foul tide or a headwind of the same speed?"
    hit = search(vault, "of the same speed")[0]
    assert (hit.stem, hit.kind, hit.title) == ("2026-09-11-foul-tide-or-headwind", "query", question)
    assert [h.stem for h in search(vault, "2026-09-11")] == ["2026-09-11-foul-tide-or-headwind"]


def test_a_filed_answer_is_not_in_the_tree_or_its_coverage(vault):
    tree = build_tree(vault, 3, load_cards(vault))
    assert find(tree, "2026-09-11-foul-tide-or-headwind") is None
    assert coverage(tree, {}).notes_total == 3
