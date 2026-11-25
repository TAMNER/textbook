"""Document trees: one schema from two adapters, and chunks cut to a bound."""

import json
from pathlib import Path

import pytest

from textbook.extract import extract
from textbook.tokens import estimate
from textbook.tree import (
    DocumentTree,
    TreeError,
    chunk_tree,
    first_sentence,
    headings_tree,
    node_text,
    pageindex_tree,
    render_tree,
)

READINGS = Path(__file__).parent / "fixtures" / "readings"
MD = READINGS / "allocating-jars.md"
PDF = READINGS / "allocating-jars.pdf"
CANNED = json.loads((READINGS / "allocating-jars.pageindex.json").read_text(encoding="utf-8"))

COMMON = dict(doc_id="allocating-jars-0000abcd", unit="L3-SM-01", source="fixture", text_path="raw/fixture/x.md")


@pytest.fixture
def md_text():
    return extract(MD).text


@pytest.fixture
def md_tree(md_text):
    return headings_tree(md_text, **COMMON)


@pytest.fixture
def pdf_tree():
    return pageindex_tree(PDF, model="fake/model", runner=lambda pdf, model: CANNED, **COMMON)


def titles(tree):
    return [n.title for n in tree.walk()]


def test_heading_parser_builds_the_section_tree(md_tree):
    assert md_tree.adapter == "headings" and md_tree.range_kind == "line"
    (root,) = md_tree.nodes
    assert root.title == "Allocating a Made-Up Portfolio"
    assert [c.title for c in root.nodes] == [
        "1. Two jars", "2. The size of the rainy-day jar", "3. Calendar rules and threshold rules",
        "4. Weights after uneven growth", "Summary",
    ]
    assert [c.title for c in root.nodes[0].nodes] == ["1.1 How the split is made", "1.2 Why two jars and not one"]
    assert [n.id for n in md_tree.walk()] == [f"{i:04d}" for i in range(1, 15)]


def test_heading_parser_ranges_nest_and_summaries_are_first_sentences(md_tree):
    root = md_tree.nodes[0]
    section = root.nodes[0]
    assert root.start == 1 and section.start > root.start and section.end <= root.end
    assert section.nodes[0].start > section.start and section.nodes[-1].end == section.end
    assert section.summary == "Imagine an investor who keeps her savings in two jars."
    assert root.summary == "An invented reading for the smoke module."


def test_headings_inside_fences_are_ignored():
    tree = headings_tree("# A\n\n```\n# not a heading\n```\n\ntext\n\n## B\n\nmore\n", **COMMON)
    assert titles(tree) == ["A", "B"]


def test_text_before_the_first_heading_becomes_a_preamble():
    tree = headings_tree("intro line\n\n# A\n\nbody\n", **COMMON)
    assert titles(tree) == ["Preamble", "A"]
    assert tree.nodes[0].end == 2 and tree.nodes[1].start == 3


def test_pageindex_adapter_emits_the_same_schema(pdf_tree, md_tree):
    assert pdf_tree.adapter == "pageindex" and pdf_tree.range_kind == "page"
    assert set(pdf_tree.model_dump()) == set(md_tree.model_dump())
    assert set(pdf_tree.nodes[1].model_dump()) == set(md_tree.nodes[0].model_dump())
    assert [n.title for n in pdf_tree.nodes][1:5] == titles(md_tree)[1:2] + [
        "2. The size of the rainy-day jar", "3. Calendar rules and threshold rules", "4. Weights after uneven growth"
    ][0:3]
    assert pdf_tree.node("0011").summary.startswith("Each jar's weight")
    assert (pdf_tree.node("0007").start, pdf_tree.node("0007").end) == (4, 4)


def test_both_adapters_round_trip_through_json(pdf_tree, md_tree):
    for tree in (pdf_tree, md_tree):
        assert DocumentTree.model_validate_json(tree.dump()) == tree


def test_pageindex_result_without_structure_is_refused():
    with pytest.raises(TreeError, match="no structure"):
        pageindex_tree(PDF, model="m", runner=lambda p, m: {"doc_name": "x"}, **COMMON)


def test_pageindex_node_without_start_is_refused():
    bad = {"structure": [{"title": "A", "node_id": "0001"}]}
    with pytest.raises(TreeError, match="no start_index"):
        pageindex_tree(PDF, model="m", runner=lambda p, m: bad, **COMMON)


def test_schema_rejects_a_child_outside_its_parent():
    with pytest.raises(ValueError, match="lies outside its parent"):
        DocumentTree(doc_id="d", unit="u", source="s", adapter="headings", text="t", range_kind="line",
                     nodes=[{"id": "1", "title": "A", "start": 1, "end": 5,
                             "nodes": [{"id": "2", "title": "B", "start": 4, "end": 9}]}])


def test_schema_rejects_duplicate_ids():
    with pytest.raises(ValueError, match="appears twice"):
        DocumentTree(doc_id="d", unit="u", source="s", adapter="headings", text="t", range_kind="line",
                     nodes=[{"id": "1", "title": "A", "start": 1, "end": 1}, {"id": "1", "title": "B", "start": 2, "end": 2}])


def test_node_text_by_lines_and_by_pages(md_tree, md_text, pdf_tree):
    section = md_tree.node("0003")
    assert node_text(md_tree, section, md_text).startswith("### 1.1 How the split is made\n\nThe split is a decision")
    pdf_text = extract(PDF).text
    assert node_text(pdf_tree, pdf_tree.node("0007"), pdf_text).startswith("3. Calendar rules and threshold rules")


@pytest.mark.parametrize("bound", [40, 120, 1200])
def test_no_chunk_exceeds_the_bound_and_every_chunk_is_placed(md_tree, md_text, pdf_tree, bound):
    pdf_text = extract(PDF).text
    for tree, text in ((md_tree, md_text), (pdf_tree, pdf_text)):
        chunks = chunk_tree(tree, text, max_tokens=bound, count=estimate)
        assert chunks, "a tree with text yields chunks"
        ids = {n.id for n in tree.walk()}
        for chunk in chunks:
            assert chunk.tokens <= bound
            assert chunk.node_id in ids and chunk.range_kind == tree.range_kind
            node = tree.node(chunk.node_id)
            assert node.start <= chunk.start <= chunk.end <= node.end
            assert chunk.id.startswith(f"{tree.doc_id}:{chunk.node_id}:")
        assert len({c.id for c in chunks}) == len(chunks)


def test_chunks_cover_the_text_once(md_tree, md_text):
    chunks = chunk_tree(md_tree, md_text, max_tokens=1200, count=estimate)
    joined = "\n".join(c.text for c in chunks)
    assert "Imagine an investor who keeps her savings in two jars." in joined
    assert joined.count("Imagine an investor") == 1
    assert "| Calendar | A date | Low | Drift between dates |" in joined
    # Headings are titles, not text, so they are not repeated into chunks.
    assert "### 1.1 How the split is made" not in joined


def test_a_single_long_sentence_is_split_on_words():
    text = "# A\n\n" + " ".join(["word"] * 400) + "\n"
    tree = headings_tree(text, **COMMON)
    chunks = chunk_tree(tree, text, max_tokens=50, count=estimate)
    assert len(chunks) > 1 and all(c.tokens <= 50 for c in chunks)


def test_render_tree_prints_ids_titles_and_ranges(md_tree):
    out = render_tree(md_tree)
    assert out.splitlines()[0].startswith("allocating-jars-0000abcd  (headings; fixture; unit L3-SM-01")
    assert "  0001  Allocating a Made-Up Portfolio  [l.1-" in out
    assert "      0003  1.1 How the split is made  [l." in out


def test_first_sentence_skips_tables_and_fences():
    assert first_sentence("| a | b |\n\n```\ncode\n```\n\n- A bullet sentence. Another.\n") == "A bullet sentence."
    assert first_sentence("x" * 300).endswith("…")


def test_a_page_shared_by_two_nodes_is_chunked_once():
    text = "<!-- page 1 -->\nPage one text.\n\n<!-- page 2 -->\nPage two text shared.\n\n<!-- page 3 -->\nPage three text.\n"
    canned = {"structure": [
        {"title": "A", "node_id": "0001", "start_index": 1, "end_index": 2, "summary": ""},
        {"title": "B", "node_id": "0002", "start_index": 2, "end_index": 3, "summary": ""},
    ]}
    tree = pageindex_tree(PDF, model="m", runner=lambda p, m: canned, **COMMON)
    chunks = chunk_tree(tree, text, max_tokens=1200, count=estimate)
    joined = "\n".join(c.text for c in chunks)
    assert joined.count("Page two text shared.") == 1
    assert [c.node_id for c in chunks if "shared" in c.text] == ["0001"]
    assert any(c.node_id == "0002" and "three" in c.text for c in chunks)
