"""Text extraction: any supported file in, Markdown-shaped text out.

Every format is normalised to the same shape so one heading parser can
build the document tree: `#` headings, blank-line paragraphs, `- ` list
items, `|` table rows, fenced code. PDFs are the exception. Their text has
no headings a parser can trust, so they are written page by page with a
`<!-- page N -->` marker before each page, and the tree comes from the
PageIndex adapter instead.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

PAGE_MARKER = re.compile(r"^<!-- page (?P<n>\d+) -->$")

FORMATS = {
    ".md": "markdown",
    ".markdown": "markdown",
    ".txt": "markdown",
    ".html": "html",
    ".htm": "html",
    ".xhtml": "html",
    ".epub": "epub",
    ".docx": "docx",
    ".pdf": "pdf",
}


class ExtractError(ValueError):
    """A file whose text could not be extracted."""


@dataclass(frozen=True)
class Asset:
    """An exhibit image lifted out of a document: bytes plus where it sat.

    The text refers to it as `exhibits/<name>`; ingest writes the bytes under
    raw and rewrites that reference to the vault-relative path.
    """

    name: str
    data: bytes
    caption: str
    #: The page it was found on, for a PDF; None for anchored formats.
    page: int | None = None


@dataclass(frozen=True)
class Extracted:
    format: str
    text: str
    #: Page texts for a PDF, in order; empty for every other format.
    pages: tuple[str, ...] = ()
    #: Exhibit images, in document order.
    assets: tuple[Asset, ...] = ()


EXHIBIT_PREFIX = "exhibits/"
#: A table becomes an exhibit when a `Table: <caption>` line precedes its rows.
TABLE_CAPTION = re.compile(r"^Table:\s+(?P<caption>\S.*)$")
IMAGE_LINE = re.compile(r"^!\[(?P<caption>[^\]]*)\]\((?P<target>[^)\s]+)\)$")


def format_of(path: Path) -> str:
    try:
        return FORMATS[path.suffix.lower()]
    except KeyError:
        raise ExtractError(
            f"{path.name}: unsupported format {path.suffix!r} (one of {', '.join(sorted(FORMATS))})"
        ) from None


def extract(path: Path) -> Extracted:
    fmt = format_of(path)
    if fmt == "markdown":
        text, assets = markdown_assets(path.read_text(encoding="utf-8"), path.parent)
        return Extracted(fmt, _tidy(text), assets=tuple(assets))
    if fmt == "html":
        assets: list[Asset] = []
        text = html_to_markdown(path.read_text(encoding="utf-8", errors="replace"), assets=assets, base=path.parent)
        return Extracted(fmt, _tidy(text), assets=tuple(assets))
    if fmt == "epub":
        text, assets = epub_to_markdown(path)
        return Extracted(fmt, _tidy(text), assets=tuple(assets))
    if fmt == "docx":
        return Extracted(fmt, _tidy(docx_to_markdown(path)))
    pages, assets = pdf_pages(path)
    from textbook.formulas import mark_pdf_formulas

    marked = [mark_pdf_formulas(page) for page in pages]
    for asset in assets:
        marked[asset.page - 1] += f"\n\n![{asset.caption}]({EXHIBIT_PREFIX}{asset.name})"
    text = "\n\n".join(f"<!-- page {n} -->\n{page.strip()}" for n, page in enumerate(marked, start=1))
    return Extracted(fmt, _tidy(text), tuple(pages), tuple(assets))


def _asset_name(hint: str, used: set[str]) -> str:
    stem = re.sub(r"[^a-z0-9]+", "-", Path(hint).stem.lower()).strip("-") or "exhibit"
    suffix = Path(hint).suffix.lower() or ".png"
    name = f"{stem}{suffix}"
    n = 1
    while name in used:
        n += 1
        name = f"{stem}-{n}{suffix}"
    used.add(name)
    return name


def markdown_assets(text: str, base: Path) -> tuple[str, list[Asset]]:
    """Lift the images a Markdown file links to. A link whose file is missing
    is left as it is; the tree will carry it as an exhibit without an asset."""
    assets: list[Asset] = []
    used: set[str] = set()
    out: list[str] = []
    for line in text.splitlines():
        m = IMAGE_LINE.match(line.strip())
        if m and not m["target"].startswith(("http://", "https://", EXHIBIT_PREFIX)):
            source = base / m["target"]
            if source.is_file():
                name = _asset_name(source.name, used)
                assets.append(Asset(name, source.read_bytes(), m["caption"] or source.stem))
                out.append(f"![{m['caption'] or source.stem}]({EXHIBIT_PREFIX}{name})")
                continue
        out.append(line)
    return "\n".join(out), assets


def markdown_table(grid: list[list[str]]) -> list[str]:
    """Rows of cells as a pipe table a renderer will draw: every row padded to
    the widest, a `| --- |` delimiter under the first. Without the delimiter
    neither Obsidian nor Anki takes the rows for a table, and prints them as
    a paragraph of pipes; a ragged row is drawn short or not at all."""
    width = max((len(row) for row in grid), default=0)
    if not width:
        return []
    cells = [[" ".join(c.split()).replace("|", r"\|") for c in row] + [""] * (width - len(row)) for row in grid]
    line = lambda row: "| " + " | ".join(row) + " |"
    return [line(cells[0]), line(["---"] * width)] + [line(row) for row in cells[1:]]


_DELIMITER = re.compile(r"\|(\s*:?-+:?\s*\|)+")


def repair_tables(text: str) -> str:
    """Give every run of `|` rows outside a fence the delimiter row and the
    even width it needs to render. Text extracted before `markdown_table`
    carried bare rows, and a compiler shown those passages copies them as
    they stand; a ragged row is padded at its end, which is right unless a
    span in the source moved it, and that the rows no longer say."""
    lines, out, fence, i = text.split("\n"), [], False, 0
    while i < len(lines):
        if lines[i].lstrip().startswith("```"):
            fence = not fence
        if fence or not lines[i].startswith("|"):
            out.append(lines[i])
            i += 1
            continue
        j = i
        while j < len(lines) and lines[j].startswith("|"):
            j += 1
        block = lines[i:j]
        if len(block) > 1 and _DELIMITER.fullmatch(block[1].strip()):
            out += block
        else:
            out += markdown_table([[c.replace(r"\|", "|") for c in re.split(r"(?<!\\)\|", row.strip()[1:-1])]
                                   for row in block])
        i = j
    return "\n".join(out)


def _html_grid(table) -> list[list[str]]:
    """A table's cells laid on a rectangle. A cell spanning columns or rows
    keeps its text in its first slot and leaves the rest blank, so a row that
    starts under a `rowspan` keeps its cells in their own columns rather than
    sliding one to the left."""
    grid: list[list[str]] = []
    pending: dict[int, int] = {}  # column -> rows a span above still covers
    for tr in table.find_all("tr"):
        row: list[str] = []
        for cell in tr.find_all(["td", "th"]):
            while pending.get(len(row)):
                pending[len(row)] -= 1
                row.append("")
            span, down = (int(v) if str(v := cell.get(a) or 1).isdigit() and int(v) > 0 else 1
                          for a in ("colspan", "rowspan"))
            for k in range(span):
                if down > 1:
                    pending[len(row)] = down - 1
                row.append(cell.get_text(" ", strip=True) if k == 0 else "")
        while pending.get(len(row)):
            pending[len(row)] -= 1
            row.append("")
        grid.append(row)
    return grid


def _tidy(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+$", "", text, flags=re.MULTILINE)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip() + "\n"


# -- HTML and ePub ---------------------------------------------------------------

_BLOCK = {"p", "div", "section", "article", "blockquote", "figure", "figcaption", "header", "footer", "aside", "nav", "main"}


def html_to_markdown(html: str, *, assets: list[Asset] | None = None, base: Path | None = None,
                     image_bytes: dict[str, bytes] | None = None) -> str:
    """HTML to the Markdown shape. Images are lifted into `assets` (bytes read
    from `base` on disk or from `image_bytes`, keyed by href, for an ePub);
    MathML becomes LaTeX; a captioned table gets a `Table:` line."""
    from bs4 import BeautifulSoup, NavigableString, Tag

    from textbook.formulas import mathml_to_latex, render_delimited

    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "head", "title"]):
        tag.decompose()
    root = soup.body or soup
    out: list[str] = []
    used: set[str] = {a.name for a in assets} if assets is not None else set()

    def image(tag: Tag, caption: str | None) -> None:
        src = tag.get("src") or ""
        label = caption or tag.get("alt") or Path(src).stem or "exhibit"
        data = None
        if image_bytes is not None:
            data = image_bytes.get(src) or image_bytes.get(Path(src).name)
        elif base is not None and src and (base / src).is_file():
            data = (base / src).read_bytes()
        if data is None or assets is None:
            out.append(f"![{label}]({src})")
            return
        name = _asset_name(src, used)
        assets.append(Asset(name, data, label))
        out.append(f"![{label}]({EXHIBIT_PREFIX}{name})")

    def emit(block: str) -> None:
        block = re.sub(r"\s+", " ", block).strip()
        if block:
            out.append(block)

    def walk(node, inline: list[str]) -> None:
        for child in node.children:
            if isinstance(child, NavigableString):
                inline.append(str(child))
                continue
            if not isinstance(child, Tag):
                continue
            name = child.name.lower()
            if re.fullmatch(r"h[1-6]", name):
                flush(inline)
                emit("#" * int(name[1]) + " " + child.get_text(" ", strip=True))
            elif name in ("ul", "ol"):
                flush(inline)
                # A step of a worked example often carries its screenshot.
                # The pictures are lifted out and follow the list, so the
                # list keeps its numbering and no picture is lost.
                pictures: list[tuple[Tag, str | None]] = []
                for figure in child.find_all("figure"):
                    cap = figure.find("figcaption")
                    caption = " ".join(cap.get_text(" ", strip=True).split()) if cap is not None else None
                    pictures += [(img, caption) for img in figure.find_all("img")]
                    figure.extract()
                for img in child.find_all("img"):
                    pictures.append((img, None))
                    img.extract()
                items = [
                    (f"{i}. " if name == "ol" else "- ") + " ".join(item.get_text(" ", strip=True).split())
                    for i, item in enumerate(child.find_all("li", recursive=False), start=1)
                ]
                if items:
                    out.append("\n".join(items))
                for img, caption in pictures:
                    image(img, caption)
            elif name == "table":
                flush(inline)
                rows = markdown_table(_html_grid(child))
                caption = child.find("caption")
                if rows and caption is not None and caption.get_text(" ", strip=True):
                    rows.insert(0, "Table: " + " ".join(caption.get_text(" ", strip=True).split()))
                if rows:
                    out.append("\n".join(rows))
            elif name == "figure":
                flush(inline)
                cap = child.find("figcaption")
                caption = " ".join(cap.get_text(" ", strip=True).split()) if cap is not None else None
                img = child.find("img")
                if img is not None:
                    image(img, caption)
                else:
                    walk(child, inline)
                    flush(inline)
            elif name == "img":
                flush(inline)
                image(child, None)
            elif name == "pre":
                flush(inline)
                out.append("```\n" + child.get_text().strip("\n") + "\n```")
            elif name == "br":
                inline.append("\n")
            elif name == "math":
                latex, verified = mathml_to_latex(str(child), plain_text=child.get_text(" ", strip=True))
                display = (child.get("display") or "").lower() == "block"
                if display:
                    flush(inline)
                    out.append(render_delimited(latex, True, verified))
                else:
                    inline.append(" " + render_delimited(latex, False, verified) + " ")
            elif name in _BLOCK or name == "body":
                flush(inline)
                walk(child, inline)
                flush(inline)
            else:
                walk(child, inline)

    def flush(inline: list[str]) -> None:
        if inline:
            emit("".join(inline))
            inline.clear()

    inline: list[str] = []
    walk(root, inline)
    flush(inline)
    return "\n\n".join(out)


def epub_to_markdown(path: Path) -> tuple[str, list[Asset]]:
    import ebooklib
    from ebooklib import epub

    book = epub.read_epub(str(path), options={"ignore_ncx": True})
    by_id = {item.get_id(): item for item in book.get_items_of_type(ebooklib.ITEM_DOCUMENT)}
    ordered = [by_id[item_id] for item_id, _ in book.spine if item_id in by_id]
    if not ordered:
        ordered = list(by_id.values())
    images: dict[str, bytes] = {}
    for item in book.get_items_of_type(ebooklib.ITEM_IMAGE):
        images[item.get_name()] = item.get_content()
        images[Path(item.get_name()).name] = item.get_content()
    assets: list[Asset] = []
    parts = [
        html_to_markdown(item.get_content().decode("utf-8", errors="replace"), assets=assets, image_bytes=images)
        for item in ordered
    ]
    return "\n\n".join(p for p in parts if p.strip()), assets


# -- DOCX ------------------------------------------------------------------------

def docx_to_markdown(path: Path) -> str:
    import docx

    document = docx.Document(str(path))
    out: list[str] = []
    for block in document.element.body.iterchildren():
        tag = block.tag.rsplit("}", 1)[-1]
        if tag == "p":
            paragraph = docx.text.paragraph.Paragraph(block, document)
            text = paragraph.text.strip()
            if not text:
                continue
            style = (paragraph.style.name if paragraph.style is not None else "") or ""
            level = re.match(r"^(?:Heading|Title)\s*(\d)?", style)
            if level:
                depth = int(level[1]) if level[1] else 1
                out.append("#" * min(depth, 6) + " " + text)
            elif style.lower().startswith("list"):
                out.append("- " + text)
            else:
                out.append(text)
        elif tag == "tbl":
            table = docx.table.Table(block, document)
            rows = markdown_table([[c.text for c in row.cells] for row in table.rows])
            if rows:
                out.append("\n".join(rows))
    return "\n\n".join(out)


# -- PDF -------------------------------------------------------------------------

#: A line has to appear on at least this share of a document's pages, and on
#: at least this many, before it is taken for a running header or footer. A
#: real sentence does not repeat down a book; a copyright notice and a running
#: title repeat down every page of one.
FURNITURE_SHARE = 0.6
FURNITURE_PAGES = 3
#: The share of consecutive page pairs whose folios must run on by one before
#: the line carrying them is taken for a running head.
FOLIO_RUN_SHARE = 0.5
_FOLIO = re.compile(r"\s*(?P<folio>\d{1,4})$")


def strip_running_furniture(pages: list[str]) -> list[str]:
    """Drop the running headers and footers from a PDF's page texts.

    They are in the text layer like anything else, so without this they open
    most pages, and a node's one-line summary -- which is what an agent reads
    to decide whether to descend into it -- becomes the book's copyright
    notice rather than what the section says.

    Two shapes, because the books set two, and counting repeats finds only
    one of them. A notice set on every page is repeated verbatim and is found
    anywhere on the page by counting whole lines. A running head is not
    repeated at all: it carries the folio, so "Ethics 177" and "Ethics 178"
    are different lines, and on the right-hand pages it carries the current
    section's title as well, so a head may sit on two pages of a thirty-page
    reading and no threshold can be low enough to catch it without catching
    prose too.

    What every running head does have is the folio, and what the folio does
    is count. So the head is found by its arithmetic: take the number ending
    the first line of each page, and if those numbers run on by one down the
    document, that line is the head on every page that has one. Nothing but
    a folio counts through a book a page at a time, which is why this needs
    no threshold on what the line says.

    Matching is on the line with its spacing out, so a head that shifts a
    point either way still counts as the same line.
    """
    if len(pages) < FURNITURE_PAGES:
        return pages
    from collections import Counter

    def flat(line: str) -> str:
        return " ".join(line.split())

    flattened = [[flat(line) for line in page.splitlines() if line.strip()] for page in pages]
    whole = Counter(line for lines in flattened for line in set(lines))
    floor = max(FURNITURE_PAGES, int(len(pages) * FURNITURE_SHARE))
    furniture = {line for line, count in whole.items() if count >= floor}

    # Which edge of the page the head sits on, if either: the one whose
    # folios count on by one from page to page.
    heads: set[int] = set()
    for edge in (0, -1):
        folios = [
            int(m["folio"]) if lines and (m := _FOLIO.search(lines[edge])) else None
            for lines in flattened
        ]
        running = sum(
            1 for before, after in zip(folios, folios[1:])
            if before is not None and after == before + 1
        )
        if running >= max(2, int((len(pages) - 1) * FOLIO_RUN_SHARE)):
            heads.add(edge)
    if not furniture and not heads:
        return pages

    kept: list[str] = []
    for page, lines in zip(pages, flattened):
        drop = {lines[edge] for edge in heads if lines and _FOLIO.search(lines[edge])}
        kept.append("\n".join(
            line for line in page.splitlines()
            if flat(line) not in furniture and flat(line) not in drop
        ))
    return kept


def pdf_pages(path: Path) -> tuple[list[str], list[Asset]]:
    """Page texts, and the images embedded in each page as exhibits."""
    from pypdf import PdfReader

    try:
        reader = PdfReader(str(path))
        pages = [(page.extract_text() or "") for page in reader.pages]
    except Exception as exc:
        raise ExtractError(f"{path.name}: cannot read PDF: {exc}") from exc
    pages = strip_running_furniture(pages)
    assets: list[Asset] = []
    used: set[str] = set()
    for number, page in enumerate(reader.pages, start=1):
        try:
            images = list(page.images)
        except Exception:  # a page whose images pypdf cannot decode is text only
            continue
        for n, image in enumerate(images, start=1):
            if len(image.data) < 512:
                continue  # decorative fragments, not exhibits
            suffix = Path(image.name).suffix.lower() or ".png"
            name = _asset_name(f"page-{number}-image-{n}{suffix}", used)
            assets.append(Asset(name, image.data, f"Image {n} on page {number}", page=number))
    return pages, assets
