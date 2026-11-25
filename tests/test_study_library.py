"""Library: the tree, rendered notes, the Source panel, search and the drawer.

Every id in these URLs is looked up in the state's own dictionaries, so the
hostile and the merely unknown both end in a 404; a note that exists only as
an id in the taxonomy, or as an empty shell, is a page that says so.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from textbook.study.app import create_app

FIXTURE = Path(__file__).parent / "fixtures" / "vault"

ESSAY_BLOCK = (
    "```card\n"
    "type: essay\n"
    "Q: Discuss two reasons a foul stream costs more than a headwind.\n"
    "Marks: 4\n"
    "A: A model answer in prose.\n"
    "Rubric:\n"
    "- 2 | Names that the stream moves the water itself\n"
    "- 2 | Shows speed over ground falls by the full stream rate\n"
    "```\n"
)


@pytest.fixture
def vault(tmp_path):
    root = tmp_path / "vault"
    shutil.copytree(FIXTURE, root)
    return root


@pytest.fixture
def client(vault):
    return TestClient(create_app(vault))


def edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def add_source(root: Path) -> None:
    """One document tree with two line-ranged sections, and a provenance
    ref to the second from L3-NAV-01a."""
    text_path = root / "raw" / "fixture" / "passage-doc.md"
    text_path.parent.mkdir(parents=True, exist_ok=True)
    text_path.write_text(
        "# Tides\n\nIntro line.\n\n## Streams\n\nA foul stream of three knots takes three knots off the ground.\n",
        encoding="utf-8",
    )
    tree = {
        "doc_id": "passage-doc",
        "unit": "L3-NAV-01",
        "source": "fixture",
        "adapter": "headings",
        "text": "raw/fixture/passage-doc.md",
        "range_kind": "line",
        "nodes": [
            {
                "id": "0001", "title": "Tides", "start": 1, "end": 7,
                "nodes": [{"id": "0002", "title": "Streams", "start": 5, "end": 7}],
            }
        ],
    }
    trees = root / "_meta" / "trees"
    trees.mkdir(parents=True, exist_ok=True)
    (trees / "passage-doc.json").write_text(json.dumps(tree), encoding="utf-8")
    edit(root / "outcomes" / "L3-NAV-01a.md", "provenance: []", "provenance: [passage-doc:0002, passage-doc:9999]")


def ensure_provenance_key(root: Path) -> None:
    path = root / "outcomes" / "L3-NAV-01a.md"
    if "provenance:" not in path.read_text(encoding="utf-8"):
        edit(path, "aliases: []\n", "aliases: []\nprovenance: []\n")


# -- the note page --------------------------------------------------------------


def test_note_page_has_its_statement_and_a_rendered_section(client):
    response = client.get("/note/L3-NAV-01a")
    assert response.status_code == 200
    html = response.text
    assert "Explain why a tidal stream changes a passage plan more than a headwind does." in html
    assert 'id="key-points"' in html
    assert "<li>Speed over ground is boat speed plus or minus stream speed.</li>" in html
    # the footer is drawn as controls, never as text
    assert "INPUT[inlineSelect" not in html


def test_note_page_has_minimap_status_controls_and_obsidian_link(client, vault):
    html = client.get("/note/L3-NAV-01a").text
    assert 'href="#in-plain-words"' in html and 'href="#key-points"' in html
    assert 'class="pill draft"' in html
    assert 'href="/note/L3-NAV-01b"' in html  # next
    assert 'href="/note/L3-NAV-01"' in html  # up
    expected = "obsidian://open?path=" + quote(str((vault / "outcomes" / "L3-NAV-01a.md").resolve()), safe="")
    assert expected in html
    assert 'href="/practice/L3-NAV-01a"' in html
    assert "Practice 3 cards" in html


def test_note_page_lists_its_own_cards(client):
    html = client.get("/note/L3-NAV-01a").text
    assert "A boat makes 5 knots through the water into a 3-knot foul stream" in html
    assert "2 knots. Speed over ground is boat speed minus the opposing stream." in html
    # the cloze is shown with its deletions marked, not blanked
    assert '<mark class="cloze">six</mark>' in html


def test_note_page_shows_an_essay_cards_marks_and_rubric(vault):
    edit(vault / "outcomes" / "L3-NAV-01b.md", "## Cards\n", "## Cards\n\n" + ESSAY_BLOCK)
    html = TestClient(create_app(vault)).get("/note/L3-NAV-01b").text
    assert "Discuss two reasons a foul stream costs more than a headwind." in html
    assert "4 marks" in html
    assert "Names that the stream moves the water itself" in html
    assert "Shows speed over ground falls by the full stream rate" in html


def test_note_page_loads_backlinks_through_its_own_fragment(vault):
    app = create_app(vault)
    client = TestClient(app)
    html = client.get("/note/L3-NAV-01a").text
    assert 'hx-get="/backlinks/L3-NAV-01a"' in html
    assert app.state.study._backlinks is None  # not worked out while rendering the page
    fragment = client.get("/backlinks/L3-NAV-01a")
    assert fragment.status_code == 200
    assert 'href="/note/Tidal stream"' in fragment.text or 'href="/note/Tidal%20stream"' in fragment.text


def test_backlinks_of_an_unknown_note_is_404(client):
    assert client.get("/backlinks/nope").status_code == 404


def test_concept_note_renders(client):
    response = client.get("/note/Tidal stream")
    assert response.status_code == 200
    assert 'id="level-3"' in response.text
    assert "What is a tidal stream?" in response.text


def test_unit_note_is_a_hub_listing_its_outcomes_with_status(client):
    response = client.get("/note/L3-NAV-01")
    assert response.status_code == 200
    html = response.text
    assert "Passage planning in tidal waters" in html
    for oid in ("L3-NAV-01a", "L3-NAV-01b", "L3-NAV-01c"):
        assert f'href="/note/{oid}"' in html
    assert 'class="pill draft"' in html and 'class="pill empty"' in html


def test_unknown_stem_is_404(client):
    assert client.get("/note/No such note").status_code == 404


def test_a_path_in_the_stem_is_404(client):
    assert client.get("/note/..%2F..%2F_meta%2Ftaxonomy").status_code == 404
    assert client.get("/note/..%2Foutcomes%2FL3-NAV-01a").status_code == 404


def test_outcome_with_no_note_file_says_nothing_here_yet(vault):
    (vault / "outcomes" / "L3-NAV-01c.md").unlink()
    response = TestClient(create_app(vault)).get("/note/L3-NAV-01c")
    assert response.status_code == 200
    assert "Nothing here yet" in response.text
    assert "Choose a departure time" in response.text


def test_outcome_with_an_empty_note_says_nothing_here_yet(client):
    response = client.get("/note/L3-NAV-01c")
    assert response.status_code == 200
    assert "Nothing here yet" in response.text
    assert 'class="pill empty"' in response.text


def test_a_missing_wikilink_renders_as_marked_text(vault):
    edit(vault / "outcomes" / "L3-NAV-01a.md", "- A headwind costs effort", "- See [[No such note]].\n- A headwind costs effort")
    html = TestClient(create_app(vault)).get("/note/L3-NAV-01a").text
    assert '<span class="wikilink missing">No such note</span>' in html


# -- Source, hover, search --------------------------------------------------------


def test_source_has_statement_and_key_points(client):
    response = client.get("/source/L3-NAV-01a")
    assert response.status_code == 200
    assert "Explain why a tidal stream changes a passage plan more than a headwind does." in response.text
    assert "The stream reverses roughly every six hours" in response.text


def test_source_prints_each_provenance_passage_with_its_range(vault):
    ensure_provenance_key(vault)
    add_source(vault)
    html = TestClient(create_app(vault)).get("/source/L3-NAV-01a").text
    assert "passage-doc:0002" in html
    assert "lines 5-7" in html
    assert "A foul stream of three knots takes three knots off the ground." in html
    assert "Intro line." not in html
    # a ref naming no node says so instead of failing the panel
    assert "passage-doc:9999" in html


def test_source_for_an_unknown_outcome_is_404(client):
    assert client.get("/source/L3-NAV-99z").status_code == 404
    assert client.get("/source/Tidal stream").status_code == 404


def test_hover_shows_title_and_first_section(client):
    response = client.get("/hover/L3-NAV-01a")
    assert response.status_code == 200
    assert "Explain why a tidal stream" in response.text
    assert "Wind slows you" in response.text
    assert client.get("/hover/nope").status_code == 404


def test_search_lists_the_note_named_by_part_of_its_id_first(client):
    response = client.get("/search", params={"q": "01b"})
    assert response.status_code == 200
    hrefs = re.findall(r'href="(/note/[^"]+)"', response.text)
    assert hrefs and hrefs[0] == "/note/L3-NAV-01b"


def test_empty_search_is_an_empty_fragment(client):
    response = client.get("/search", params={"q": "  "})
    assert response.status_code == 200
    assert "/note/" not in response.text


# -- the tree ----------------------------------------------------------------------


def test_library_page_shows_the_tree(client):
    response = client.get("/library")
    assert response.status_code == 200
    html = response.text
    assert "Navigation" in html and "Passage planning in tidal waters" in html
    assert 'href="/note/L3-NAV-01a"' in html


def test_drawer_in_library_mode_links_to_notes(client):
    response = client.get("/drawer", params={"mode": "library"})
    assert response.status_code == 200
    assert 'href="/note/L3-NAV-01a"' in response.text


def test_drawer_in_practice_mode_shows_answered_over_total(client):
    response = client.get("/drawer", params={"mode": "practice"})
    assert response.status_code == 200
    html = response.text
    assert "0 / 3" in html  # L3-NAV-01a has three cards
    assert 'href="/practice/L3-NAV-01a"' in html
    assert 'href="/practice/L3-NAV-01"' in html
    assert 'href="/practice/L3-NAV"' in html


def test_drawer_heading_in_practice_mode_uses_the_noun(client):
    html = client.get("/drawer", params={"mode": "practice"}).text
    heading = re.search(r"<h2>(.*?)</h2>", html, re.S).group(1)
    assert heading.startswith("Practice")
    assert "Practise" not in heading


def test_drawer_counts_an_answered_card(vault):
    app = create_app(vault)
    state = app.state.study
    card = next(c["id"] for c in state.cards if c["outcome"] == "L3-NAV-01a")
    state.record(card, "review", grade=3, secs=2.0, session="s1")
    html = TestClient(app).get("/drawer", params={"mode": "practice"}).text
    assert "1 / 3" in html


def test_drawer_with_an_unknown_mode_is_404(client):
    assert client.get("/drawer", params={"mode": "elsewhere"}).status_code == 404


# -- round two: a Source panel beside the note, card states, switcher kinds -------


def test_source_beside_a_note_leads_with_passages_and_leaves_out_the_note(vault):
    ensure_provenance_key(vault)
    add_source(vault)
    html = TestClient(create_app(vault)).get("/source/L3-NAV-01a", params={"beside": "note"}).text
    assert "A foul stream of three knots takes three knots off the ground." in html
    assert "Explain why a tidal stream changes a passage plan more than a headwind does." not in html
    assert "The stream reverses roughly every six hours" not in html
    assert "Key points" not in html


def test_source_without_beside_still_carries_statement_and_key_points_first(vault):
    ensure_provenance_key(vault)
    add_source(vault)
    html = TestClient(create_app(vault)).get("/source/L3-NAV-01a").text
    statement = html.index("Explain why a tidal stream changes a passage plan more than a headwind does.")
    points = html.index("The stream reverses roughly every six hours")
    passage = html.index("A foul stream of three knots takes three knots off the ground.")
    assert statement < points < passage


def test_note_page_asks_for_the_source_beside_note(client):
    html = client.get("/note/L3-NAV-01a").text
    assert 'hx-get="/source/L3-NAV-01a?beside=note"' in html


def test_each_passage_is_collapsed_headed_by_its_ref_and_range_and_copies_its_citation(vault):
    ensure_provenance_key(vault)
    add_source(vault)
    html = TestClient(create_app(vault)).get("/source/L3-NAV-01a", params={"beside": "note"}).text
    passage = re.search(r'<article class="source-passage[^"]*".*?</article>', html, re.S).group(0)
    heading = re.search(r"<h4[^>]*>(.*?)</h4>", passage, re.S).group(1)
    assert "passage-doc:0002" in heading and "lines 5-7" in heading
    assert 'class="passage collapsed"' in passage
    assert "data-passage-toggle" in passage and "Show all" in passage
    assert 'data-citation="passage-doc:0002 (lines 5-7)"' in passage
    assert "Copy citation" in passage


def test_a_pdf_passage_cites_its_pages(vault):
    ensure_provenance_key(vault)
    add_source(vault)
    tree_path = vault / "_meta" / "trees" / "passage-doc.json"
    tree = json.loads(tree_path.read_text(encoding="utf-8"))
    tree["range_kind"] = "page"
    tree_path.write_text(json.dumps(tree), encoding="utf-8")
    html = TestClient(create_app(vault)).get("/source/L3-NAV-01a", params={"beside": "note"}).text
    assert "pages 5-7" in html


def test_a_ref_that_cannot_be_read_has_no_copy_button(vault):
    ensure_provenance_key(vault)
    add_source(vault)
    html = TestClient(create_app(vault)).get("/source/L3-NAV-01a", params={"beside": "note"}).text
    assert 'data-citation="passage-doc:9999' not in html
    assert "passage-doc:9999" in html


def test_a_note_with_no_provenance_says_so_plainly(client):
    for params in ({"beside": "note"}, {}):
        html = client.get("/source/L3-NAV-01a", params=params).text
        assert "This note records no source passages." in html


def test_note_cards_say_new_before_any_answer(client):
    html = client.get("/note/L3-NAV-01a").text
    states = re.findall(r'<span class="card-state ([a-z]+)"', html)
    assert states == ["new", "new", "new"]
    assert "answer" not in " ".join(re.findall(r'<span class="card-record[^"]*">(.*?)</span>', html))


def test_note_cards_show_due_next_due_and_their_record(vault):
    from datetime import datetime, timedelta, timezone

    app = create_app(vault)
    state = app.state.study
    first, second, _ = [c["id"] for c in state.cards if c["outcome"] == "L3-NAV-01a"]
    long_ago = datetime.now(timezone.utc) - timedelta(days=60)
    state.record(first, "review", grade=1, secs=4.0, session="s1", now=long_ago)
    state.record(first, "review", grade=3, secs=4.0, session="s1", now=long_ago + timedelta(minutes=5))
    state.record(second, "review", grade=3, secs=4.0, session="s1")
    html = TestClient(app).get("/note/L3-NAV-01a").text

    def card_block(cid):
        return re.search(rf'id="card-{re.escape(cid)}".*?</li>', html, re.S).group(0)

    one = card_block(first)
    assert '<span class="card-state due"' in one
    assert "2 answers" in one and "50% correct" in one
    two = card_block(second)
    assert '<span class="card-state later"' in two
    assert "Next due" in two
    assert "1 answer" in two and "100% correct" in two


def test_switcher_shows_the_kind_of_each_hit_and_an_outcomes_status(client):
    html = client.get("/search", params={"q": "01a"}).text
    assert "Objective" in html
    assert 'class="pill draft"' in html
    concept = client.get("/search", params={"q": "Tidal"}).text
    assert "Concept" in concept
    assert "pill" not in re.search(r'<a href="/note/Tidal[^"]*".*?</a>', concept, re.S).group(0)


def test_switcher_shows_empty_for_an_outcome_with_no_compiled_note(client):
    html = client.get("/search", params={"q": "01c"}).text
    assert 'class="pill empty"' in html


def _search_hit(html: str, stem: str) -> str:
    return re.search(rf'<a href="/note/{re.escape(stem)}".*?</a>', html, re.S).group(0)


def test_switcher_status_follows_a_flip_made_while_the_app_runs(vault):
    client = TestClient(create_app(vault))
    assert 'class="pill draft"' in _search_hit(client.get("/search", params={"q": "01a"}).text, "L3-NAV-01a")
    # the owner's one-click flip, made in Obsidian while the app is running
    edit(vault / "outcomes" / "L3-NAV-01a.md", "status: draft", "status: reviewed")
    assert 'class="pill reviewed"' in client.get("/note/L3-NAV-01a").text
    hit = _search_hit(client.get("/search", params={"q": "01a"}).text, "L3-NAV-01a")
    assert 'class="pill reviewed"' in hit and "pill draft" not in hit


def test_unit_hub_status_follows_a_flip_made_while_the_app_runs(vault):
    client = TestClient(create_app(vault))
    client.get("/note/L3-NAV-01")  # the tree is built and cached
    edit(vault / "outcomes" / "L3-NAV-01a.md", "status: draft", "status: reviewed")
    html = client.get("/note/L3-NAV-01").text
    row = re.search(r'href="/note/L3-NAV-01a".*?</li>', html, re.S).group(0)
    assert 'class="pill reviewed"' in row and "pill draft" not in row


def test_a_suspended_card_gives_no_due_date(vault):
    app = create_app(vault)
    state = app.state.study
    card = next(c["id"] for c in state.cards if c["outcome"] == "L3-NAV-01a")
    state.record(card, "review", grade=3, secs=4.0, session="s1")
    state.record(card, "suspend")
    html = TestClient(app).get("/note/L3-NAV-01a").text
    block = re.search(rf'id="card-{re.escape(card)}".*?</li>', html, re.S).group(0)
    label = re.search(r'<span class="card-state suspended"[^>]*>', block).group(0)
    assert "title=" not in label and "Due" not in label
    # its record of answers still shows
    assert "1 answer" in block


# -- filed answers ---------------------------------------------------------------------

QUERY = "2026-09-11-foul-tide-or-headwind"


def test_a_filed_answer_has_a_page_with_its_question_its_routes_and_no_practice(client):
    response = client.get(f"/note/{QUERY}")
    assert response.status_code == 200
    html = response.text
    assert "<h1>Which hurts a passage more, a foul tide or a headwind of the same speed?</h1>" in html
    assert "The foul tide." in html
    assert "Filed answer" in html
    routed = html.split('id="routed"', 1)[1].split("</section>", 1)[0]
    assert 'href="/note/L3-NAV-01a"' in routed and 'href="/note/L3-NAV-01b"' in routed
    assert 'href="/note/Tidal%20stream"' in routed
    assert "/practice/" not in html and "No cards to practise" not in html
    assert 'id="cards"' not in html


def test_a_filed_answer_is_listed_as_a_backlink_on_the_outcomes_it_routes_through(client):
    for stem in ("L3-NAV-01a", "L3-NAV-01b"):
        html = client.get(f"/backlinks/{stem}").text
        assert f'href="/note/{QUERY}"' in html
        assert "Which hurts a passage more" in html


def test_a_filed_answer_is_found_by_search_and_kept_out_of_the_tree(client):
    assert f'href="/note/{QUERY}"' in client.get("/search", params={"q": "headwind"}).text
    assert QUERY not in client.get("/library").text
    assert QUERY not in client.get("/drawer").text
    assert client.get(f"/hover/{QUERY}").status_code == 200
