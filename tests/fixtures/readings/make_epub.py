"""Build jars-arithmetic.epub from jars-arithmetic.html and jars-drift.png.

The ePub is the fixture for MathML conversion and exhibit extraction through
the heading-parser adapter. Run from this directory:
``../../../../.venv/bin/python make_epub.py``.
"""

from pathlib import Path

from ebooklib import epub

HERE = Path(__file__).parent


def main() -> None:
    book = epub.EpubBook()
    book.set_identifier("jars-arithmetic-fixture")
    book.set_title("The Arithmetic of Two Jars")
    book.set_language("en")
    chapter = epub.EpubHtml(title="The Arithmetic of Two Jars", file_name="chapter.xhtml", lang="en")
    chapter.content = HERE.joinpath("jars-arithmetic.html").read_text(encoding="utf-8")
    book.add_item(chapter)
    image = epub.EpubItem(uid="jars-drift", file_name="jars-drift.png", media_type="image/png",
                          content=HERE.joinpath("jars-drift.png").read_bytes())
    book.add_item(image)
    book.spine = [chapter]
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())
    epub.write_epub(str(HERE / "jars-arithmetic.epub"), book)


if __name__ == "__main__":
    main()
