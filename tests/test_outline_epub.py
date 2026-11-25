"""Reading an outline out of the subject's own ePub.

Every fixture here is an invented volume with invented learning modules and
invented LOS, written in the implementer's own words and shaped like the real
book's markup. Nothing from the real curriculum is in this file, and the
generator is never run against it in the suite.

The markup shape being imitated, and the reason each test exists:

- the volume's `dc:title` carries the year, the level, whether the volume is
  core or a pathway, and the topic title;
- a learning module opens with its chapter title and a "Learning Outcomes"
  list at the document's top heading level;
- the reading that follows repeats each LOS on its own, one heading rung
  down, under "Learning Outcome" singular. That repeat is why the top-level
  rule exists: without it every module is found twice.
"""

from pathlib import Path

import pytest

from textbook.extract import extract
from textbook.outline_syllabus import (
    EpubOutlineError,
    from_epub,
    parse,
    propose_code,
    read_volume,
    split_volume,
)

CORE = "2027 CFA Program Level III Core Volume 1 Widget Allocation"
PATHWAY = "2027 CFA Program Level III Portfolio Management Pathway Volume 1 Widget Pathway"


def _los_page(title: str, statements: list[str]) -> str:
    items = "\n".join(f'<li>☐ <span>{s}</span></li>' for s in statements)
    return (
        "<html>"
        f"<head><title>{title}</title></head><body>"
        f'<h1 class="chapter-title">{title}</h1>'
        '<section><h1 class="los">Learning Outcomes</h1>'
        "<p>The candidate should be able to:</p>"
        f'<ul class="simple">{items}</ul></section></body></html>'
    )


def _reading_page(title: str, statement: str) -> str:
    """The reading itself: one section, repeating its own LOS a rung down."""
    return (
        "<html>"
        f"<head><title>{title}</title></head><body>"
        '<article><h1><span class="h1-label">1. </span>Introduction</h1>'
        '<section><h2 class="los">Learning Outcome</h2>'
        "<p>The candidate should be able to:</p>"
        f'<ul class="simple"><li>☐ <span>{statement}</span></li></ul></section>'
        "<p>Body text that is not a learning outcome.</p>"
        "<ul><li>A bullet in the prose that must not become an LOS.</li></ul>"
        "</article></body></html>"
    )


def make_epub(path: Path, title: str, modules: list[tuple[str, list[str]]]) -> Path:
    """An ePub shaped like a curriculum volume: an LOS page then its reading."""
    from ebooklib import epub

    book = epub.EpubBook()
    book.set_identifier("test")
    book.set_title(title)
    book.set_language("en")
    spine = []
    for n, (module_title, statements) in enumerate(modules, start=1):
        los = epub.EpubHtml(title=module_title, file_name=f"m{n}-L.xhtml", lang="en")
        los.content = _los_page(module_title, statements)
        reading = epub.EpubHtml(title=module_title, file_name=f"m{n}-R.xhtml", lang="en")
        reading.content = _reading_page(module_title, statements[0])
        book.add_item(los)
        book.add_item(reading)
        spine += [los, reading]
    book.spine = spine
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())
    epub.write_epub(str(path), book)
    return path


@pytest.fixture
def core_volume(tmp_path):
    return make_epub(
        tmp_path / "core.epub",
        CORE,
        [
            ("Choosing Widgets", ["describe a widget", "compare two widgets"]),
            ("Paying for Widgets", ["explain what a widget costs"]),
        ],
    )


@pytest.fixture
def pathway_volume(tmp_path):
    return make_epub(
        tmp_path / "pathway.epub",
        PATHWAY,
        [("Trading Widgets", ["discuss a widget trade"])],
    )


# -- what the book carries -------------------------------------------------

def test_the_volume_title_carries_year_level_and_topic(core_volume):
    volume = read_volume(core_volume)
    assert (volume.year, volume.level) == (2027, 3)
    assert volume.topic_title == "Widget Allocation"
    assert volume.pathway is None, "a Core volume has no pathway"


def test_modules_are_numbered_in_spine_order_with_their_statements(core_volume):
    volume = read_volume(core_volume)
    assert [m.title for m in volume.modules] == ["Choosing Widgets", "Paying for Widgets"]
    assert volume.modules[0].statements == ("describe a widget", "compare two widgets")
    assert volume.modules[1].statements == ("explain what a widget costs",)


def test_the_readings_repeated_outcome_box_is_not_a_second_module(core_volume):
    """The regression: the reading repeats each LOS a heading rung down."""
    volume = read_volume(core_volume)
    assert len(volume.modules) == 2, "one module per LOS page, not one per document"
    assert all("Introduction" not in m.title for m in volume.modules)


def test_prose_bullets_are_not_mistaken_for_outcomes(core_volume):
    volume = read_volume(core_volume)
    assert all("bullet in the prose" not in s for m in volume.modules for s in m.statements)


def test_the_ballot_box_is_stripped_and_whitespace_collapsed(tmp_path):
    path = make_epub(
        tmp_path / "v.epub", CORE, [("Spacing", ["describe   a widget\n   over two lines"])]
    )
    assert read_volume(path).modules[0].statements == ("describe a widget over two lines",)


def test_a_pathway_volume_names_its_pathway(pathway_volume):
    assert read_volume(pathway_volume).pathway == "portfolio-management"


# -- the topic code, the one thing the book does not carry -----------------

def test_a_code_is_proposed_from_the_titles_initials():
    assert propose_code("Asset Allocation") == "AA"
    assert propose_code("Portfolio Construction") == "PC"


def test_joining_words_are_skipped_so_the_code_stays_short():
    assert propose_code("Derivatives and Risk Management") == "DRM"
    assert propose_code("Ethical and Professional Standards") == "EPS"


def test_a_named_code_wins_over_the_proposed_one(core_volume):
    assert read_volume(core_volume, code="wa").code == "WA"


def test_two_topics_proposing_the_same_code_is_refused(tmp_path):
    one = make_epub(
        tmp_path / "a.epub",
        "2027 CFA Program Level III Core Volume 1 Widget Allocation",
        [("Choosing", ["describe a widget"])],
    )
    two = make_epub(
        tmp_path / "b.epub",
        "2027 CFA Program Level III Core Volume 2 Wodget Assembly",
        [("Building", ["describe a wodget"])],
    )
    with pytest.raises(ValueError, match="WA is proposed for both"):
        from_epub([one, two])
    assert "topic WA: Widget Allocation" in from_epub([one, two], codes={"b.epub": "WOD"})


# -- the outline the generator writes --------------------------------------

def test_the_outline_reads_back_as_a_taxonomy(core_volume):
    taxonomy = parse(from_epub([core_volume]))
    assert [u.id for u in taxonomy.units] == ["L3-WA-01", "L3-WA-02"]
    assert [o.id for o in taxonomy.outcomes] == ["L3-WA-01a", "L3-WA-01b", "L3-WA-02a"]
    assert taxonomy.outcome("L3-WA-01b").statement == "compare two widgets"
    assert taxonomy.year_of(3) == 2027


def test_a_core_volume_after_a_pathway_volume_does_not_inherit_the_pathway(
    core_volume, pathway_volume
):
    """Why every volume re-opens with a level: line — it clears the pathway."""
    taxonomy = parse(from_epub([pathway_volume, core_volume]))
    by_id = {u.id: u for u in taxonomy.units}
    assert by_id["L3-WP-01"].pathway == "portfolio-management"
    assert by_id["L3-WA-01"].pathway is None
    assert by_id["L3-WA-02"].pathway is None


def test_the_outline_says_the_codes_are_not_the_books(core_volume):
    text = from_epub([core_volume])
    assert "note is never renamed" in text
    assert text.splitlines()[0].startswith("#"), "the warning is a comment the parser skips"


def test_volumes_disagreeing_on_the_year_are_refused(tmp_path, core_volume):
    other = make_epub(
        tmp_path / "old.epub",
        "2026 CFA Program Level III Core Volume 9 Ancient Widgets",
        [("Old", ["describe an old widget"])],
    )
    with pytest.raises(ValueError, match="disagree on the year"):
        from_epub([core_volume, other])


# -- what it refuses -------------------------------------------------------

def test_a_book_that_is_not_a_curriculum_volume_is_refused(tmp_path):
    path = make_epub(tmp_path / "n.epub", "Some Other Book", [("A", ["describe a thing"])])
    with pytest.raises(EpubOutlineError, match="not a curriculum volume title"):
        read_volume(path)


def test_an_unknown_pathway_is_refused(tmp_path):
    path = make_epub(
        tmp_path / "p.epub",
        "2027 CFA Program Level III Basket Weaving Pathway Volume 1 Baskets",
        [("A", ["describe a basket"])],
    )
    with pytest.raises(EpubOutlineError, match="unknown pathway"):
        read_volume(path)


def test_a_volume_with_no_outcomes_section_is_refused(tmp_path):
    from ebooklib import epub

    book = epub.EpubBook()
    book.set_identifier("test")
    book.set_title(CORE)
    book.set_language("en")
    page = epub.EpubHtml(title="x", file_name="x.xhtml", lang="en")
    page.content = "<html><body><h1>Preface</h1><p>No outcomes here.</p></body></html>"
    book.add_item(page)
    book.spine = [page]
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())
    path = tmp_path / "empty.epub"
    epub.write_epub(str(path), book)
    with pytest.raises(EpubOutlineError, match="holds no 'Learning Outcomes' section"):
        read_volume(path)


def test_a_file_that_is_not_an_epub_is_refused(tmp_path):
    path = tmp_path / "not.epub"
    path.write_text("plain text", encoding="utf-8")
    with pytest.raises(EpubOutlineError, match="could not be read as an ePub"):
        read_volume(path)


def test_a_missing_file_says_so(tmp_path):
    with pytest.raises(FileNotFoundError):
        read_volume(tmp_path / "gone.epub")


# -- Cutting a volume into one part per module ------------------------------
#
# `textbook ingest` is one document, one unit: the candidates a chunk is tagged
# against are that unit's own outcomes. A volume holds five to ten modules, so
# it is cut up first. The cut follows the reading id every document of a
# module carries in its spine id, which is also what keeps the cover, the
# navigation and the glossary out of every part.


def make_volume(path: Path, title: str, modules: list[tuple[str, list[str]]]) -> Path:
    """A volume shaped like the real book: front matter, then per module an
    outcomes page, a reading, and practice questions, all sharing a reading
    id; then a glossary at the back."""
    from ebooklib import epub

    book = epub.EpubBook()
    book.set_identifier("volume")
    book.set_title(title)
    book.set_language("en")

    def page(item_id: str, name: str, content: str):
        item = epub.EpubHtml(title=name, file_name=name, lang="en")
        item.id = item_id
        item.content = content
        book.add_item(item)
        return item

    spine = [page("cover", "cover.xhtml", "<html><body><h1>Cover</h1></body></html>")]
    for n, (title_, statements) in enumerate(modules, start=1):
        reading = f"CFA{1800 + n}"
        spine.append(page(f"{reading}-L", f"{reading}-L.xhtml", _los_page(title_, statements)))
        spine.append(
            page(
                f"{reading}-LM",
                f"{reading}-LM.xhtml",
                _reading_page(title_, statements[0]).replace(
                    "</article>", '<p><img src="images/exh1.png" alt="An exhibit"/></p></article>'
                ),
            )
        )
        spine.append(
            page(f"{reading}-P-s01", f"{reading}-P.xhtml", f"<html><body><h1>Practice</h1><p>{title_}</p></body></html>")
        )
    spine.append(page("glossary", "glossary.xhtml", "<html><body><h1>Glossary</h1></body></html>"))

    image = epub.EpubItem(
        uid="exh1", file_name="images/exh1.png", media_type="image/png", content=b"\x89PNG\r\n\x1a\n"
    )
    book.add_item(image)
    book.spine = spine
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())
    epub.write_epub(str(path), book)
    return path


@pytest.fixture
def volume(tmp_path):
    return make_volume(
        tmp_path / "volume.epub",
        CORE,
        [
            ("Choosing Widgets", ["describe a widget", "compare two widgets"]),
            ("Paying for Widgets", ["explain what a widget costs"]),
        ],
    )


def test_a_module_keeps_every_document_of_its_reading(volume):
    modules = read_volume(volume).modules
    assert [m.items for m in modules] == [
        ("CFA1801-L", "CFA1801-LM", "CFA1801-P-s01"),
        ("CFA1802-L", "CFA1802-LM", "CFA1802-P-s01"),
    ]


def test_front_and_back_matter_belong_to_no_module(volume):
    owned = {item for m in read_volume(volume).modules for item in m.items}
    assert "cover" not in owned and "glossary" not in owned


def test_one_part_per_module_named_for_its_unit(volume, tmp_path):
    parts = split_volume(volume, tmp_path / "parts", names=["L3-WA-01", "L3-WA-02"])
    assert [p.name for p in parts] == ["L3-WA-01.epub", "L3-WA-02.epub"]
    assert all(p.exists() for p in parts)


def test_a_part_carries_its_own_module_and_no_other(volume, tmp_path):
    first, second = split_volume(volume, tmp_path / "parts", names=["L3-WA-01", "L3-WA-02"])
    text = extract(first).text
    assert "Choosing Widgets" in text
    assert "Paying for Widgets" not in text, "the next module is a separate part"
    assert "Glossary" not in text, "back matter belongs to no module"


def test_a_part_keeps_the_images_its_documents_reference(volume, tmp_path):
    first, _ = split_volume(volume, tmp_path / "parts", names=["L3-WA-01", "L3-WA-02"])
    assert extract(first).assets, "the exhibit must survive the cut, or it is lost at ingest"


def test_parts_are_named_by_number_and_title_when_no_names_are_given(volume, tmp_path):
    parts = split_volume(volume, tmp_path / "parts")
    assert [p.name for p in parts] == ["01-choosing-widgets.epub", "02-paying-for-widgets.epub"]


def test_a_count_the_taxonomy_disagrees_with_writes_nothing(volume, tmp_path):
    out = tmp_path / "parts"
    with pytest.raises(EpubOutlineError, match="1 name.* for 2 learning module"):
        split_volume(volume, out, names=["L3-WA-01"])
    assert not out.exists() or not list(out.glob("*.epub"))
