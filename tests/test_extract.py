"""Text extraction: every supported format comes out Markdown-shaped."""

from pathlib import Path

import pytest

from textbook.extract import ExtractError, extract, format_of

READINGS = Path(__file__).parent / "fixtures" / "readings"

HTML = """<html><head><title>t</title><style>x{}</style></head><body>
<h1>Two jars</h1><p>First paragraph with <em>emphasis</em>.</p>
<h2>1.1 Split</h2><p>Second.</p><ul><li>one</li><li>two</li></ul>
<table><tr><th>Rule</th><th>Trigger</th></tr><tr><td>Calendar</td><td>A date</td></tr></table>
<pre>code here</pre><p>Formula <math><mi>w</mi><mo>=</mo><mn>1</mn></math> inline.</p>
</body></html>"""


def test_markdown_passes_through_tidied(tmp_path):
    src = tmp_path / "r.md"
    src.write_text("# T\r\n\r\n\r\n\r\nBody  \r\n", encoding="utf-8")
    out = extract(src)
    assert out.format == "markdown" and out.text == "# T\n\nBody\n"


def test_html_becomes_markdown(tmp_path):
    src = tmp_path / "r.html"
    src.write_text(HTML, encoding="utf-8")
    text = extract(src).text
    assert text.startswith("# Two jars\n\nFirst paragraph with emphasis.\n\n## 1.1 Split\n\nSecond.\n\n- one\n- two\n")
    assert "| Rule | Trigger |\n| --- | --- |\n| Calendar | A date |" in text, "a delimiter row, or it is no table"
    assert "```\ncode here\n```" in text
    assert "Formula $w = 1$ inline." in text, "MathML becomes LaTeX"
    assert "x{}" not in text and "<" not in text


def test_epub_chapters_in_spine_order(tmp_path):
    from ebooklib import epub

    book = epub.EpubBook()
    book.set_identifier("x")
    book.set_title("Jars")
    book.set_language("en")
    chapters = []
    for n, body in ((1, "<h1>One</h1><p>First chapter.</p>"), (2, "<h1>Two</h1><p>Second chapter.</p>")):
        chapter = epub.EpubHtml(title=f"c{n}", file_name=f"c{n}.xhtml", lang="en")
        chapter.content = f"<html><body>{body}</body></html>"
        book.add_item(chapter)
        chapters.append(chapter)
    book.spine = [chapters[1], chapters[0]]  # deliberately reversed: the spine wins
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())
    src = tmp_path / "r.epub"
    epub.write_epub(str(src), book)
    text = extract(src).text
    assert text.index("# Two") < text.index("# One")
    assert "Second chapter." in text and "First chapter." in text


def test_spanned_cells_keep_their_columns(tmp_path):
    src = tmp_path / "r.html"
    src.write_text("""<table><thead><tr><th></th><th></th><th colspan="2">Fiscal</th></tr>
<tr><th></th><th></th><th>Loose</th><th>Tight</th></tr></thead>
<tbody><tr><td rowspan="2">Monetary</td><td>Loose</td><td>High</td><td>Mid</td></tr>
<tr><td>Tight</td><td>Mid</td><td>Low | very</td></tr></tbody></table>""", encoding="utf-8")
    assert extract(src).text.strip().split("\n") == [
        "|  |  | Fiscal |  |",
        "| --- | --- | --- | --- |",
        "|  |  | Loose | Tight |",
        "| Monetary | Loose | High | Mid |",
        r"|  | Tight | Mid | Low \| very |",
    ]


def test_docx_headings_by_style(tmp_path):
    import docx

    document = docx.Document()
    document.add_heading("Two jars", level=1)
    document.add_paragraph("A paragraph.")
    document.add_heading("1.1 Split", level=2)
    document.add_paragraph("Bullet", style="List Bullet")
    table = document.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text, table.rows[0].cells[1].text = "Rule", "Trigger"
    src = tmp_path / "r.docx"
    document.save(str(src))
    text = extract(src).text
    assert text.startswith("# Two jars\n\nA paragraph.\n\n## 1.1 Split\n\n- Bullet\n\n| Rule | Trigger |")


def test_pdf_pages_are_marked():
    out = extract(READINGS / "allocating-jars.pdf")
    assert out.format == "pdf" and len(out.pages) == 6
    assert out.text.startswith("<!-- page 1 -->\nAllocating a Made-Up Portfolio")
    assert out.text.count("<!-- page ") == 6
    assert "3. Calendar rules and threshold rules" in out.pages[3]


def test_unknown_format_is_refused(tmp_path):
    src = tmp_path / "r.xyz"
    src.write_text("x", encoding="utf-8")
    with pytest.raises(ExtractError, match="unsupported format '.xyz'"):
        format_of(src)


def test_bad_pdf_is_refused(tmp_path):
    src = tmp_path / "r.pdf"
    src.write_bytes(b"not a pdf")
    with pytest.raises(ExtractError, match="cannot read PDF"):
        extract(src)


def test_bare_rows_are_repaired_and_a_fence_is_left_alone():
    from textbook.extract import repair_tables

    text = "Intro\n| A | B |\n| 1 | 2 | 3 |\n\n```card\n| not | a table |\n```\n| X |\n| --- |\n| y |"
    assert repair_tables(text) == (
        "Intro\n| A | B |  |\n| --- | --- | --- |\n| 1 | 2 | 3 |\n\n```card\n| not | a table |\n```\n| X |\n| --- |\n| y |"
    )


def test_a_picture_inside_a_list_item_follows_the_list(tmp_path):
    (tmp_path / "step.png").write_bytes(b"png")
    src = tmp_path / "r.html"
    src.write_text(
        "<html><body><ol><li>Open the dialog.<figure><img src='step.png' alt='x'/>"
        "<figcaption>The dialog box</figcaption></figure></li><li>Press OK.</li></ol></body></html>",
        encoding="utf-8",
    )
    result = extract(src)
    assert "1. Open the dialog.\n2. Press OK." in result.text
    assert "![The dialog box](" in result.text and len(result.assets) == 1
