"""Reading an outline, and a document tree, out of the subject's own PDFs.

The fixtures are two invented curriculum volumes built by
`tests/fixtures/readings/make_volume_pdf.py`, written in the implementer's own
words. Nothing from a real curriculum is here or in them.

The shape being imitated, and what each part of it costs if it is read wrong:

- a **cover line** carries the year and the level. An ePub has them in its
  metadata; a PDF's metadata is the InDesign file's, so the printed cover is
  the only place they are.
- **bookmarks** carry topic -> learning module -> section with a page each.
  This is the document tree, and reading it is why a curriculum PDF needs no
  model: `ingest` falls back to PageIndex, which does, only for a PDF with no
  bookmarks at all.
- the **outcomes block** on a module's opening page has no bullet glyph in
  the text layer, so the statements are told apart by the leading alone. Two
  of the tests below are that rule and nothing else, because getting it wrong
  is silent: the statements still read as English, there are just fewer of
  them than the book has.
- **module numbers start over in each volume**, so a topic carried across two
  of them would give its ninth module the id of its first. `merge_topics` is
  the answer and `test_a_topic_split_across_two_volumes...` is the guard.
"""

from pathlib import Path

import pytest

from textbook.cli import main
from textbook.extract import extract, strip_running_furniture
from textbook.ingest import IngestError, ingest
from textbook.outline_syllabus import (
    EpubOutlineError,
    from_pdf,
    parse,
    propose_code,
    read_volume_pdf,
    split_volume_pdf,
)
from textbook.tree import DocumentTree, bookmarks_tree, has_bookmarks

READINGS = Path(__file__).parent / "fixtures" / "readings"
VOLUME_ONE = READINGS / "jars-volume-1.pdf"
VOLUME_TWO = READINGS / "jars-volume-2.pdf"
#: The smoke reading, generated without bookmarks, which is what keeps the
#: PageIndex path covered.
UNBOOKMARKED = READINGS / "allocating-jars.pdf"


# -- what the book carries -------------------------------------------------

def test_a_volume_reads_as_one_volume_per_topic():
    """A PDF volume holds several topics where an ePub volume holds one."""
    volumes = read_volume_pdf(VOLUME_ONE)
    assert [v.topic_title for v in volumes] == ["Jar Methods", "Chart Reading"]
    assert {v.year for v in volumes} == {2027}
    assert {v.level for v in volumes} == {1}


def test_the_front_matter_is_not_a_topic():
    """It is bookmarked beside the topics and carries no outcomes."""
    assert all(
        "How to Use" not in v.topic_title for v in read_volume_pdf(VOLUME_ONE)
    )


def test_a_glossary_or_appendix_among_the_modules_is_skipped():
    """Both are bookmarked as a module's peer and have no outcomes block."""
    titles = [m.title for v in read_volume_pdf(VOLUME_ONE) for m in v.modules]
    assert "Glossary" not in titles and "Appendices" not in titles


def test_a_module_carries_the_page_range_it_will_be_cut_on():
    module = read_volume_pdf(VOLUME_ONE)[0].modules[0]
    assert module.pages is not None
    first, last = module.pages
    assert first < last  # its opening page plus its sections


def test_a_module_is_bounded_by_the_bookmark_after_it_even_when_that_is_a_glossary():
    """Without the glossary as a boundary the last module would swallow it."""
    methods = read_volume_pdf(VOLUME_ONE)[0]
    last_module = methods.modules[-1]
    reading = read_volume_pdf(VOLUME_ONE)[1].modules[0]
    assert last_module.pages[1] < reading.pages[0]


def test_a_pdf_with_no_cover_line_is_refused(tmp_path):
    from pypdf import PdfReader, PdfWriter

    writer = PdfWriter()
    for page in PdfReader(str(VOLUME_ONE)).pages[3:6]:
        writer.add_page(page)
    target = tmp_path / "coverless.pdf"
    with target.open("wb") as handle:
        writer.write(handle)
    with pytest.raises(EpubOutlineError, match="no cover line"):
        read_volume_pdf(target)


# -- the statements, told apart by their spacing ---------------------------

def test_statements_are_split_where_the_leading_widens():
    """Three statements, each running over more than one line."""
    module = read_volume_pdf(VOLUME_ONE)[0].modules[0]
    assert module.statements == (
        "describe how an invented investor splits savings between a rainy-day jar and a growth jar",
        "explain why the size of the rainy-day jar depends on how soon the money is needed",
        "calculate the weight of each jar after one jar has grown and the other has not",
    )


def test_statements_that_each_fit_on_one_line_are_still_split():
    """The block then holds no gap that is not a break, so nothing inside it
    says what the line leading is. Measuring the gap against the type size
    rather than against the block's other gaps is what reads this right;
    splitting on the block's smallest gap fuses the two, which still reads as
    English and is still wrong."""
    axis = read_volume_pdf(VOLUME_ONE)[1].modules[1]
    assert axis.title == "Scaling an Axis"
    assert axis.statements == (
        "describe a linear scale",
        "contrast a linear scale with a log one",
    )


def test_a_sidebar_beside_the_block_is_neither_taken_nor_treated_as_its_end():
    """Its lines interleave with the statements by baseline. Taking every
    indented line swallows it into the outcomes; stopping at the first line
    off the measure throws away the statements below it. Both were measured
    on the real books before this was written."""
    module = read_volume_pdf(VOLUME_ONE)[0].modules[1]
    assert module.title == "Rebalancing the Jars"
    assert module.statements == (
        "contrast a rule that rebalances on a calendar with one that rebalances on a threshold",
        "calculate the drift of a jar between two rebalancing dates",
    )


def test_the_type_size_is_read_from_whichever_place_carries_it():
    """A writer scales the text matrix or sets a font size and leaves the
    other at 1. The curriculum's books do the first; the fixtures, built with
    reportlab, do the second. Reading only one of them makes every gap
    unmeasurable against a size of 1, and the whole block becomes one
    statement."""
    from textbook.outline_syllabus import _pdf_rows
    from pypdf import PdfReader

    sizes = {size for _, _, size, _ in _pdf_rows(PdfReader(str(VOLUME_ONE)).pages[2])}
    assert sizes != {1.0} and max(sizes) > 1.0


# -- the topic code --------------------------------------------------------

def test_a_one_word_topic_gives_its_first_letters_rather_than_one():
    """A single initial is too short to be a code at all."""
    assert propose_code("Economics") == "ECO"
    assert propose_code("Derivatives") == "DER"
    assert propose_code("Jar Methods") == "JM"


def test_a_code_is_overridden_by_topic_title():
    """Keyed by title, not by filename: one PDF holds several topics."""
    text = from_pdf([VOLUME_ONE], codes={"Jar Methods": "POT"})
    assert "topic POT: Jar Methods" in text
    assert "topic JM:" not in text


def test_a_code_is_overridden_by_the_code_it_would_have_been_given():
    text = from_pdf([VOLUME_ONE], codes={"JM": "POT"})
    assert "topic POT: Jar Methods" in text


# -- the outline ------------------------------------------------------------

def test_the_outline_reads_back_as_a_taxonomy():
    taxonomy = parse(from_pdf([VOLUME_ONE]))
    assert [u.id for u in taxonomy.units] == [
        "L1-JM-01", "L1-JM-02", "L1-CR-01", "L1-CR-02",
    ]
    assert taxonomy.outcome("L1-JM-01b").statement == (
        "explain why the size of the rainy-day jar depends on how soon the money is needed"
    )
    assert taxonomy.year_of(1) == 2027


def test_a_topic_split_across_two_volumes_is_numbered_through():
    """Both books number their own modules from one. Without merging, the
    third module of the topic would be handed the id of the first."""
    taxonomy = parse(from_pdf([VOLUME_ONE, VOLUME_TWO]))
    methods = [u for u in taxonomy.units if u.topic == "JM"]
    assert [u.id for u in methods] == ["L1-JM-01", "L1-JM-02", "L1-JM-03", "L1-JM-04"]
    assert [u.title for u in methods] == [
        "Allocating a Made-Up Portfolio",
        "Rebalancing the Jars",
        "Funding a Third Jar",
        "Emptying a Jar",
    ]


def test_the_outline_says_the_numbering_is_by_order():
    """It is the one thing in the file the book does not vouch for."""
    assert "numbered by the order they were read" in from_pdf([VOLUME_ONE])


# -- the document tree, from the book's own bookmarks ----------------------

def test_a_bookmarked_pdf_needs_no_model():
    assert has_bookmarks(VOLUME_ONE)
    assert not has_bookmarks(UNBOOKMARKED)


def test_the_tree_is_the_bookmark_tree():
    extracted = extract(VOLUME_ONE)
    tree = bookmarks_tree(
        VOLUME_ONE, extracted.text, doc_id="v1", unit="L1-JM-01", source="inv",
        text_path="raw/inv/v1.text.md", pages=len(extracted.pages),
    )
    assert tree.adapter == "bookmarks" and tree.range_kind == "page"
    top = [n.title for n in tree.nodes]
    assert "Jar Methods" in top and "Chart Reading" in top
    methods = next(n for n in tree.nodes if n.title == "Jar Methods")
    assert [n.title for n in methods.nodes][0] == "Learning Module 1 Allocating a Made-Up Portfolio"


def test_a_node_runs_to_the_page_before_the_next_bookmark_beside_it():
    extracted = extract(VOLUME_ONE)
    tree = bookmarks_tree(
        VOLUME_ONE, extracted.text, doc_id="v1", unit="L1-JM-01", source="inv",
        text_path="raw/inv/v1.text.md", pages=len(extracted.pages),
    )
    by_title = {n.title: n for n in tree.walk()}
    for parent in tree.walk():
        for child in parent.nodes:
            assert parent.start <= child.start and child.end <= parent.end
    assert by_title["Chart Reading"].end == len(extracted.pages)


def _shared_page_pdf(tmp_path: Path) -> Path:
    """Four pages bookmarked the way the books bookmark a run of examples:
    the next section starts on the page the previous section's last example
    starts on, and the deeper bookmark comes first."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    target = tmp_path / "shared-page.pdf"
    pdf = canvas.Canvas(str(target), pagesize=A4)
    entries = [
        (1, "Rule One: Application of the Rule", 0),
        (1, "Example 1 (Trading Early):", 1),
        (3, "Example 2 (Trading Late):", 1),
        (3, "Rule Two: Application of the Rule", 0),
    ]
    for page in range(1, 5):
        for number, title, level in entries:
            if number == page:
                key = f"mark-{title}"
                pdf.bookmarkPage(key)
                pdf.addOutlineEntry(title, key, level=level)
        pdf.setFont("Helvetica", 12)
        pdf.drawString(72, 700, f"Body of page {page}, in the implementer's own words.")
        pdf.showPage()
    pdf.save()
    return target


def test_a_section_covers_a_child_the_next_section_starts_beside(tmp_path):
    """A node ends the page before the next bookmark at its own depth, which
    is a page before its own last child when the two share a page. The
    section has to cover the child the book filed under it."""
    book = _shared_page_pdf(tmp_path)
    extracted = extract(book)

    tree = bookmarks_tree(
        book, extracted.text, doc_id="sp", unit="L1-JM-01", source="inv",
        text_path="raw/inv/sp.text.md", pages=len(extracted.pages),
    )

    by_title = {n.title: n for n in tree.walk()}
    first = by_title["Rule One: Application of the Rule"]
    assert (first.start, first.end) == (1, 3)
    assert by_title["Example 2 (Trading Late):"] in first.nodes
    for parent in tree.walk():
        for child in parent.nodes:
            assert parent.start <= child.start and child.end <= parent.end


def test_a_tree_summary_is_what_the_section_says_and_not_the_running_head():
    """The head and the copyright notice are in the text layer like anything
    else, and without stripping them every summary is one of the two."""
    extracted = extract(VOLUME_ONE)
    tree = bookmarks_tree(
        VOLUME_ONE, extracted.text, doc_id="v1", unit="L1-JM-01", source="inv",
        text_path="raw/inv/v1.text.md", pages=len(extracted.pages),
    )
    summaries = [n.summary for n in tree.walk() if n.summary]
    assert summaries
    assert not any("Invented Institute" in s for s in summaries)
    assert not any(s.startswith("Learning Module 1 Allocating") for s in summaries)


# -- the running furniture --------------------------------------------------

def test_a_notice_on_every_page_is_dropped():
    pages = [f"Body of page {n}.\n(c) Invented Institute." for n in range(1, 6)]
    assert strip_running_furniture(pages) == [f"Body of page {n}." for n in range(1, 6)]


def test_a_head_is_dropped_because_its_folio_counts_on():
    """The head is never repeated — the folio differs, and on a right-hand
    page the title does too — so only the arithmetic finds it."""
    pages = [f"Some Section {100 + n}\nBody of page {n}." for n in range(1, 6)]
    assert strip_running_furniture(pages) == [f"Body of page {n}." for n in range(1, 6)]


def test_a_line_that_merely_ends_in_a_number_is_kept():
    pages = [f"The answer is {n * 7}.\nBody of page {n}." for n in range(1, 6)]
    assert strip_running_furniture(pages) == pages


def test_a_document_too_short_to_judge_is_left_alone():
    pages = ["Some Section 101\nBody."]
    assert strip_running_furniture(pages) == pages


# -- cutting a volume up ----------------------------------------------------

def test_a_volume_is_cut_into_one_pdf_per_module(tmp_path):
    parts = split_volume_pdf([VOLUME_ONE], tmp_path, topic="Jar Methods")
    assert [p.name for p in parts] == [
        "01-allocating-a-made-up-portfolio.pdf",
        "02-rebalancing-the-jars.pdf",
    ]
    assert all(p.stat().st_size > 0 for p in parts)


def test_a_part_keeps_the_bookmarks_that_fall_inside_it(tmp_path):
    """Which is what lets `ingest` build the part's tree without a model."""
    part = split_volume_pdf([VOLUME_ONE], tmp_path, topic="JM")[0]
    assert has_bookmarks(part)
    extracted = extract(part)
    tree = bookmarks_tree(
        part, extracted.text, doc_id="p", unit="L1-JM-01", source="inv",
        text_path="raw/inv/p.text.md", pages=len(extracted.pages),
    )
    # The topic's own bookmark opens on the module's first page, so it comes
    # across too and the part's tree is rooted at it.
    assert [n.title for n in tree.walk()] == [
        "Jar Methods",
        "Learning Module 1 Allocating a Made-Up Portfolio",
        "Introduction", "Sizing the Rainy-Day Jar", "Practice Problems",
    ]


def test_a_topic_carried_across_two_volumes_is_cut_from_both(tmp_path):
    parts = split_volume_pdf(
        [VOLUME_ONE, VOLUME_TWO], tmp_path, topic="JM",
        names=["L1-JM-01", "L1-JM-02", "L1-JM-03", "L1-JM-04"],
    )
    assert [p.stem for p in parts] == ["L1-JM-01", "L1-JM-02", "L1-JM-03", "L1-JM-04"]


def test_cutting_one_volume_of_a_two_volume_topic_is_refused(tmp_path):
    """The count is the taxonomy's, so a missing volume is caught before any
    part is written rather than showing up as a note with the wrong reading."""
    with pytest.raises(EpubOutlineError, match="needs both of them"):
        split_volume_pdf(
            [VOLUME_ONE], tmp_path, topic="JM",
            names=["L1-JM-01", "L1-JM-02", "L1-JM-03", "L1-JM-04"],
        )


def test_a_topic_no_volume_holds_is_refused(tmp_path):
    with pytest.raises(EpubOutlineError, match="no volume given holds topic"):
        split_volume_pdf([VOLUME_ONE], tmp_path, topic="NOPE")


# -- through the CLI, over a vault -----------------------------------------

def _loaded(tmp_path, capsys):
    vault = tmp_path / "vault"
    assert main(["init", str(vault)]) == 0
    outline = tmp_path / "outline.txt"
    assert main([
        "outline", "from-pdf", str(VOLUME_ONE), str(VOLUME_TWO), "-o", str(outline)
    ]) == 0
    assert main(["taxonomy", "load", str(vault), str(outline)]) == 0
    capsys.readouterr()
    return vault


def test_the_whole_path_runs_with_no_model(tmp_path, capsys):
    vault = _loaded(tmp_path, capsys)
    assert main(["split", str(vault), str(VOLUME_ONE), str(VOLUME_TWO), "--topic", "JM"]) == 0
    part = vault / "_build" / "parts" / "JM" / "L1-JM-01.pdf"
    assert part.is_file()
    report = ingest(vault, part, unit="L1-JM-01", source="inv")
    assert DocumentTree.read(report.tree).adapter == "bookmarks"
    assert report.chunk_count > 0
    capsys.readouterr()
    assert main(["lint", str(vault)]) == 0


def test_a_pdf_with_no_bookmarks_still_asks_for_a_model(tmp_path, capsys):
    """PageIndex is still the adapter for one, and still needs a model. The
    message has to say which kind of PDF it is talking about."""
    vault = _loaded(tmp_path, capsys)
    with pytest.raises(IngestError, match="no bookmarks needs --model"):
        ingest(vault, UNBOOKMARKED, unit="L1-JM-01", source="inv")


def test_a_code_the_vault_already_uses_for_something_else_is_flagged(tmp_path, capsys):
    """The vault holds CR for Chart Reading; this outline proposes it for Jar
    Methods. Nothing in the tooling breaks — a code is level-scoped and the
    ids would not clash — but the reader seeing CR in a filename would be
    wrong about what it meant, and a note is never renamed."""
    vault = _loaded(tmp_path, capsys)
    assert main([
        "outline", "from-pdf", str(VOLUME_TWO),
        "--topic", "Jar Methods=CR", "--vault", str(vault),
        "-o", str(tmp_path / "again.txt"),
    ]) == 0
    warning = capsys.readouterr().err
    assert "CR is already 'Chart Reading'" in warning
    assert "proposed here for 'Jar Methods'" in warning


def test_reusing_a_code_for_the_same_topic_is_not_flagged(tmp_path, capsys):
    """The same subject at two levels should share its code; only a code
    meaning two different things is worth a warning."""
    vault = _loaded(tmp_path, capsys)
    assert main([
        "outline", "from-pdf", str(VOLUME_ONE), "--vault", str(vault),
        "-o", str(tmp_path / "again.txt"),
    ]) == 0
    assert "warning:" not in capsys.readouterr().err


def test_a_bare_topic_code_is_refused_because_a_volume_holds_several(tmp_path):
    assert main(["outline", "from-pdf", str(VOLUME_ONE), "--topic", "JM"]) == 2
