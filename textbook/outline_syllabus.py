"""The CFA outline: the Learning Outcome Statement list as pasted from the
Learning Ecosystem, with topic codes added by hand.

This module is the only place in the tooling that knows the words CFA, LOS,
learning module and the names of the pathways. Everything downstream sees a
Taxonomy whose labels say "Learning module" and "LOS", and speaks only of
units and outcomes.

    year: 2027
    level: III
    pathway: portfolio-management
    topic AA: Asset Allocation
    module 3: Rebalancing Between Two Jars
    a. describe ...
    b. explain ...

Accepted variants, because the Ecosystem's text is pasted rather than typed:
"Level III" and "level: 3" both name the third level; "Learning Module 3:"
and "module 3." both open a module; "LOS a." and "a)" both open a statement;
the line "The candidate should be able to:" is skipped. Ids follow the note
contract, `L{level}-{TOPIC}-{module:02}{letter}`: L3-AA-03a. Letters must run
a, b, c without a gap, because a gap is what a lost line in a paste looks
like. A module with no pathway line is core, sat by every candidate.
"""

from __future__ import annotations

import re
import string
from dataclasses import dataclass, replace
from pathlib import Path

from textbook.outline import OutlineError, content_lines
from textbook.taxonomy import Labels, Level, Outcome, Taxonomy, Topic, Unit

SUBJECT = "CFA"
LABELS = Labels(level="Level", topic="Topic", unit="Learning module", outcome="LOS")

#: The Level III pathways, plus "core" for the modules every candidate sits.
PATHWAYS = ("core", "portfolio-management", "private-wealth", "private-markets")

_ROMAN = {"i": 1, "ii": 2, "iii": 3, "1": 1, "2": 2, "3": 3}
_TITLES = {1: "Level I", 2: "Level II", 3: "Level III"}

_YEAR = re.compile(r"^(?:curriculum\s+)?year\s*:\s*(?P<year>\d{4})$", re.IGNORECASE)
_LEVEL = re.compile(r"^level\s*:?\s*(?P<level>III|II|I|[123])$", re.IGNORECASE)
_PATHWAY = re.compile(r"^pathway\s*:\s*(?P<pathway>\S.*)$", re.IGNORECASE)
_TOPIC = re.compile(r"^topic\s+(?P<code>[A-Za-z]{2,6})\s*[:.\-—]\s*(?P<title>\S.*)$", re.IGNORECASE)
_MODULE = re.compile(
    r"^(?:learning\s+)?module\s+(?P<number>\d{1,2})\s*[:.\-—]\s*(?P<title>\S.*)$", re.IGNORECASE
)
_LOS = re.compile(r"^(?:LOS\s+)?(?P<letter>[a-z])[.)]\s+(?P<statement>\S.*)$")
_PREAMBLE = re.compile(r"^the\s+candidate\s+should\s+be\s+able\s+to\s*:?$", re.IGNORECASE)

_EXPECTED = (
    "year:, level:, pathway:, topic <CODE>: <title>, module <n>: <title>, "
    "or <letter>. <statement>"
)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.strip().lower()).strip("-")


def parse(text: str) -> Taxonomy:  # noqa: C901 — one pass, one state machine
    year: int | None = None
    levels: list[Level] = []
    topics: list[Topic] = []
    units: list[Unit] = []
    outcomes: list[Outcome] = []
    level: Level | None = None
    pathway: str | None = None
    topic: Topic | None = None
    unit: Unit | None = None

    for no, line in content_lines(text):
        if _PREAMBLE.match(line):
            continue

        if m := _YEAR.match(line):
            year = int(m["year"])
            continue

        if m := _LEVEL.match(line):
            n = _ROMAN[m["level"].lower()]
            level = next((lv for lv in levels if lv.number == n), None)
            if level is None:
                level = Level(number=n, title=_TITLES[n], year=year or 0)
                levels.append(level)
            pathway = topic = unit = None
            continue

        if m := _PATHWAY.match(line):
            if level is None:
                raise OutlineError(no, "pathway before any level")
            slug = _slug(m["pathway"])
            if slug not in PATHWAYS:
                raise OutlineError(
                    no, f"unknown pathway {m['pathway']!r} (expected one of {', '.join(PATHWAYS)})"
                )
            pathway = slug
            topic = unit = None
            continue

        if m := _TOPIC.match(line):
            if level is None:
                raise OutlineError(no, "topic before any level")
            code = m["code"].upper()
            topic = next((t for t in topics if t.level == level.number and t.code == code), None)
            if topic is None:
                topic = Topic(code=code, level=level.number, title=m["title"].strip())
                topics.append(topic)
            unit = None
            continue

        if m := _MODULE.match(line):
            if topic is None or level is None:
                raise OutlineError(no, "learning module before any topic")
            number = int(m["number"])
            unit_id = f"L{level.number}-{topic.code}-{number:02d}"
            if any(u.id == unit_id for u in units):
                raise OutlineError(no, f"learning module {unit_id} appears twice")
            unit = Unit(
                id=unit_id, level=level.number, topic=topic.code, number=number,
                title=m["title"].strip(), pathway=pathway,
            )
            units.append(unit)
            continue

        if m := _LOS.match(line):
            if unit is None:
                raise OutlineError(no, "LOS before any learning module")
            if len(unit.outcomes) >= len(string.ascii_lowercase):
                raise OutlineError(no, f"{unit.id} already has {len(string.ascii_lowercase)} LOS; letters run out")
            expected = string.ascii_lowercase[len(unit.outcomes)]
            if m["letter"] != expected:
                raise OutlineError(
                    no, f"expected LOS {expected} in {unit.id}, got {m['letter']} — a missing line?"
                )
            outcome = Outcome(id=f"{unit.id}{m['letter']}", unit=unit.id, statement=m["statement"])
            outcomes.append(outcome)
            unit.outcomes.append(outcome.id)
            continue

        raise OutlineError(no, f"cannot read {line!r}: expected {_EXPECTED}")

    if year is None:
        raise OutlineError(1, "outline has no year: line")
    if not outcomes:
        raise OutlineError(1, "outline holds no LOS")
    empty = [u.id for u in units if not u.outcomes]
    if empty:
        raise OutlineError(1, f"learning module(s) with no LOS: {', '.join(empty)}")

    # The year line may sit above or below the first level line, so every
    # level takes it once it is known rather than at construction.
    for lv in levels:
        lv.year = year

    taxonomy = Taxonomy(
        subject=SUBJECT, labels=LABELS,
        levels=levels, topics=topics, units=units, outcomes=outcomes,
    )
    taxonomy.check()
    return taxonomy


# -- Generating an outline from the subject's own book ----------------------
#
# The outline above is described as "pasted from the Learning Ecosystem", and
# that is how the first one was made. It need not be: the curriculum ePub
# carries every piece of an outline except one. The volume's `dc:title` gives
# the year, the level, whether the volume is core or a pathway, and the topic
# title; each learning module has a "Learning Outcomes" section whose list
# items are the LOS statements verbatim; and the spine gives the modules their
# order, which is their numbering.
#
# The one piece the book does not carry is the **topic code**. Nothing in the
# curriculum abbreviates "Asset Allocation" to AA — that is this vault's id
# scheme, needed because `L{level}-{TOPIC}-{unit:02}{letter}` becomes a
# filename and a note is never renamed. So a code is *proposed* from the
# title's initials and the owner is told to check it before loading. Proposing
# is not deciding: the generator writes a text outline and `taxonomy load`
# stays the only way into the taxonomy, so the owner reads and edits the file
# in between.

_VOLUME_TITLE = re.compile(
    r"^(?P<year>\d{4})\s+CFA\s+Program\s+Level\s+(?P<level>III|II|I)\s+"
    r"(?P<track>.+?)\s+Volume\s+\d+\s+(?P<topic>\S.*)$",
    re.IGNORECASE,
)
#: The reading a document belongs to, from its spine id: CFA1816-L, CFA1816-LM.
_READING_ID = re.compile(r"^(?P<reading>CFA\d+)")
_LEARNING_OUTCOMES = re.compile(r"^\s*learning\s+outcomes?\s*$", re.IGNORECASE)
_HEADINGS = ("h1", "h2", "h3", "h4", "h5", "h6")
#: Dropped when a topic code is proposed, so "Derivatives and Risk Management"
#: proposes DRM rather than DARM.
_CODE_SKIP = {"a", "an", "and", "at", "for", "in", "of", "on", "or", "the", "to", "with"}
#: The check box each LOS list item opens with in the ePub.
_BALLOT = "☐"


class EpubOutlineError(ValueError):
    """An ePub no outline could be read from. Carries the file."""

    def __init__(self, path: Path, message: str) -> None:
        self.path = path
        self.message = message
        super().__init__(f"{path}: {message}")


@dataclass(frozen=True)
class Module:
    """One learning module as the book states it: a title and its LOS.

    `items` are the spine documents that belong to it, in reading order, so a
    volume can be cut into one file per module -- see `split_volume`. A module
    read from a PDF has no spine documents and carries `pages` instead, the
    inclusive one-based page range `split_volume_pdf` cuts on. `number` is the
    number the book prints on the module, kept for the diagnostics only: a
    topic split across two volumes numbers both from one, so the outline
    numbers modules by their order and not by this.
    """

    title: str
    statements: tuple[str, ...]
    items: tuple[str, ...] = ()
    pages: tuple[int, int] | None = None
    number: int | None = None


@dataclass(frozen=True)
class Volume:
    """One curriculum volume, read from its ePub and not yet an outline.

    `code` is proposed, never authoritative — see the note above.
    """

    year: int
    level: int
    pathway: str | None
    topic_title: str
    code: str
    modules: tuple[Module, ...]


def propose_code(title: str) -> str:
    """A topic code proposed from a topic title's initials: AA, PC, DRM.

    A one-word topic -- Economics, Derivatives -- has only one initial, which
    is too short to be a code, so it gives its first three letters instead.
    Proposing is not deciding either way: the owner checks every code before
    the outline is loaded.
    """
    words = [w for w in re.findall(r"[A-Za-z]+", title) if w.lower() not in _CODE_SKIP]
    initials = "".join(w[0] for w in words).upper()[:6]
    if len(initials) >= 2:
        return initials
    longest = max(words, key=len) if words else ""
    return longest[:3].upper()


def _text(node) -> str:
    return " ".join(node.get_text(" ", strip=True).split())


def _statement(node) -> str:
    """One LOS list item, with the ballot box the ePub opens it with stripped."""
    return " ".join(_text(node).lstrip(_BALLOT).split())


def read_volume(path: Path, *, code: str | None = None) -> Volume:
    """Read one curriculum ePub into a Volume, or raise EpubOutlineError.

    Nothing is written and no model is called: the book's own markup carries
    all of it. `code` overrides the proposed topic code.
    """
    import ebooklib
    from bs4 import BeautifulSoup
    from ebooklib import epub

    try:
        book = epub.read_epub(str(path), options={"ignore_ncx": True})
    except FileNotFoundError:
        raise
    except Exception as exc:  # ebooklib raises bare exceptions for a bad archive
        raise EpubOutlineError(path, f"could not be read as an ePub ({exc})") from exc

    titles = book.get_metadata("DC", "title")
    raw_title = " ".join(titles[0][0].split()) if titles else ""
    matched = _VOLUME_TITLE.match(raw_title)
    if not matched:
        raise EpubOutlineError(
            path,
            f"title {raw_title!r} is not a curriculum volume title (expected "
            "'<year> CFA Program Level <I|II|III> <track> Volume <n> <topic>')",
        )

    track = matched["track"].strip()
    if track.lower() == "core":
        pathway = None
    else:
        slug = _slug(re.sub(r"\s+pathway$", "", track, flags=re.IGNORECASE))
        if slug not in PATHWAYS:
            raise EpubOutlineError(
                path, f"unknown pathway {track!r} (expected one of {', '.join(PATHWAYS)})"
            )
        pathway = slug

    topic_title = matched["topic"].strip()
    proposed = code.upper() if code else propose_code(topic_title)
    if not re.fullmatch(r"[A-Z]{2,6}", proposed):
        raise EpubOutlineError(
            path,
            f"no topic code could be proposed for {topic_title!r} (got {proposed!r}); "
            "name one with --topic",
        )

    by_id = {item.get_id(): item for item in book.get_items_of_type(ebooklib.ITEM_DOCUMENT)}
    ordered = [by_id[item_id] for item_id, _ in book.spine if item_id in by_id]
    if not ordered:
        ordered = list(by_id.values())
    # Every document of one module carries that reading's id: CFA1816-L is the
    # outcomes page, CFA1816-LM the reading, then references, practice
    # questions, answers and footnotes. Grouping on it keeps a module whole and
    # leaves the cover, the navigation and the glossary out of every module,
    # which grouping by position between outcome pages would not.
    owned: dict[str, list[str]] = {}
    for item in ordered:
        reading = _READING_ID.match(item.get_id())
        if reading:
            owned.setdefault(reading["reading"], []).append(item.get_id())

    modules: list[Module] = []
    for item in ordered:
        soup = BeautifulSoup(item.get_content().decode("utf-8", errors="replace"), "html.parser")
        headings = [h for h in soup.find_all(_HEADINGS) if _text(h)]
        if not headings:
            continue
        # The reading itself repeats each LOS in a per-section box headed
        # "Learning Outcome", one rung below that section's own heading. Only
        # the module's own list sits at the document's top heading level, so
        # that is the one taken; without this every module is found twice.
        top = min(h.name for h in headings)
        heading = next(
            (h for h in headings if h.name == top and _LEARNING_OUTCOMES.match(_text(h))), None
        )
        if heading is None:
            continue
        listing = None
        for following in heading.find_all_next():
            if following.name in _HEADINGS:
                break
            if following.name in ("ul", "ol"):
                listing = following
                break
        statements = [text for item in (listing.find_all("li") if listing else []) if (text := _statement(item))]
        if not statements:
            continue
        title = next(
            (_text(h) for h in headings if h is not heading),
            _text(soup.title) if soup.title else "",
        )
        if not title:
            raise EpubOutlineError(path, f"a learning module with {len(statements)} LOS has no title")
        reading = _READING_ID.match(item.get_id())
        items = tuple(owned.get(reading["reading"], [])) if reading else (item.get_id(),)
        modules.append(Module(title=title, statements=tuple(statements), items=items))

    if not modules:
        raise EpubOutlineError(path, "holds no 'Learning Outcomes' section")

    return Volume(
        year=int(matched["year"]),
        level=_ROMAN[matched["level"].lower()],
        pathway=pathway,
        topic_title=topic_title,
        code=proposed,
        modules=tuple(modules),
    )


def render_outline(volumes: list[Volume], *, command: str = "from-epub") -> str:
    """Volumes to outline text `parse` reads back, topic codes marked to check.

    A `level:` line opens every volume, not only the first, because that is
    what clears the pathway of the volume before it: without it a core volume
    following a pathway volume would inherit the pathway.
    """
    if not volumes:
        raise ValueError("no volumes to render")
    years = sorted({v.year for v in volumes})
    if len(years) > 1:
        raise ValueError(f"volumes disagree on the year: {', '.join(str(y) for y in years)}")
    seen: dict[tuple[int, str], str] = {}
    for volume in volumes:
        key = (volume.level, volume.code)
        if seen.get(key, volume.topic_title) != volume.topic_title:
            raise ValueError(
                f"topic code {volume.code} is proposed for both {seen[key]!r} and "
                f"{volume.topic_title!r}; name one of them with --topic"
            )
        seen[key] = volume.topic_title

    lines = [
        f"# Generated by `textbook outline {command}` from the curriculum's own books.",
        "# The year, level, pathway, module titles, and LOS statements are the",
        "# book's. The topic codes are not: nothing in the curriculum abbreviates",
        "# a topic, so each is proposed from its title's initials. Check them",
        "# before loading — a code becomes part of every filename under it, and a",
        "# note is never renamed.",
        f"year: {volumes[0].year}",
    ]
    if command == "from-pdf":
        lines[6:6] = [
            "# Modules are numbered by the order they were read, not by the number",
            "# the book prints on them: a topic carried across two volumes numbers",
            "# both from one. Check the order before loading, for the same reason.",
        ]
    for volume in volumes:
        lines.append("")
        lines.append(f"level: {_TITLES[volume.level].split()[-1]}")
        if volume.pathway:
            lines.append(f"pathway: {volume.pathway}")
        lines.append(f"topic {volume.code}: {volume.topic_title}")
        for number, module in enumerate(volume.modules, start=1):
            lines.append("")
            lines.append(f"module {number}: {module.title}")
            for letter, statement in zip(string.ascii_lowercase, module.statements):
                lines.append(f"{letter}. {statement}")
    return "\n".join(lines) + "\n"


def from_epub(paths: list[Path], *, codes: dict[str, str] | None = None) -> str:
    """Every ePub given, in order, as one outline `parse` reads back."""
    by_name = {name.lower(): code for name, code in (codes or {}).items()}
    volumes = [read_volume(path, code=by_name.get(path.name.lower())) for path in paths]
    return render_outline(volumes)


# -- Reading an outline out of the subject's own PDFs -----------------------
#
# The same job as `read_volume` above, from the other binding. A curriculum
# PDF carries no MathML and no markup at all -- it is a text layer and a
# stream of drawing operations -- so three of the four things `read_volume`
# reads out of an ePub have to be found somewhere else.
#
# **The spine comes from the bookmarks.** A curriculum PDF is bookmarked
# topic -> learning module -> section, every entry pointing at a page, which
# is the publisher's own structure and better than any inferred one. This is
# why `ingest` needs no model for these files: `tree.bookmarks_tree` reads the
# same outline. Entries that are not modules -- the front matter, a glossary,
# an appendix filed among the modules -- are skipped, but they still bound the
# module before them, so they are read and then dropped rather than ignored.
#
# **The year and level come from the cover.** Not from the title metadata,
# which is an InDesign filename; the printed cover line carries them.
#
# **The statements come from the page, by their spacing.** This is the only
# part that is not simply read off. An ePub gives each LOS as a list item; a
# PDF gives a stack of lines with the bullet drawn as a vector, so nothing in
# the text layer says where one statement ends and the next begins.
#
# What says it is the leading, measured against the type size. Over the
# ninety-three modules of a real level the block's line gaps take four values
# and only four: 1.25 times the type size between the lines of one statement,
# and 1.53, 1.54 or 1.84 times it between two statements. So a gap wider than
# 1.4 type sizes ends a statement, and nothing else does. The size is read off
# the text matrix rather than the font, which reports 1.0 for every run here.
#
# Two rules that look more obvious were tried against the real books and both
# are wrong. Splitting on the smallest gap *in the block* fuses every
# statement of a module whose statements all fit on one line, because then the
# smallest gap is the one between them -- five modules. Splitting on the
# commonest gap *on the page* breaks wherever the page's prose is set tighter
# than the block, which is most of two volumes. Neither can work, because both
# ask a relative question; the ratio to the type size is an absolute one.
#
# **The block is the run of lines sharing a left edge.** Not everything
# indented below the preamble: a page may carry a sidebar, indented too, and
# taking it swept a note about accounting standard setters into the outcomes
# of six modules. Every statement is set to the same measure, so the block
# ends at the first line that does not start where the first one did.

#: The printed cover line: "2024 - LEVEL 1 - VOLUME 1", whatever the
#: separator glyph decodes to.
_PDF_COVER = re.compile(
    r"(?P<year>\d{4})\s*\W\s*LEVEL\s+(?P<level>III|II|I|[123])\b\s*\W\s*VOLUME\s+(?P<number>\d+)",
    re.IGNORECASE,
)
#: A module bookmark. The book separates number from title with a tab.
_PDF_MODULE = re.compile(
    r"^(?:learning\s+)?module\s+(?P<number>\d{1,2})\s*[:.\-—]?\s+(?P<title>\S.*)$", re.IGNORECASE
)
#: The front-matter entry bookmarked as though it were a topic.
_PDF_FRONT_MATTER = re.compile(r"^how\s+to\s+use\b", re.IGNORECASE)
_PDF_PREAMBLE = re.compile(r"the\s+candidate\s+should\s+be\s+able\s+to\s*:?\s*$", re.IGNORECASE)
#: A line gap wider than this many type sizes ends a statement. The measured
#: values are 1.25 within a statement and 1.53 or more between two, over every
#: module of a real level, so the threshold sits in open country either way.
_STATEMENT_RATIO = 1.4
#: How far two lines' left edges, or type sizes, may differ and still count as
#: the same measure. A statement is set flush; a sidebar is not.
_SAME_MEASURE = 1.0
#: A gap of this many type sizes is not leading. The widest measured inside a
#: block is 1.84, so this ends the block rather than a statement.
_BLOCK_END_RATIO = 4.0


def _pdf_rows(page) -> list[tuple[float, float, float, str]]:
    """One row per baseline: (baseline, left edge, type size, text), top first.

    pypdf hands the visitor a fragment at a time, so fragments sharing a
    baseline are joined left to right before anything is read off them.

    The type size is taken as the larger of what the text matrix scales by
    and what the font operator sets, because a writer uses one or the other
    and leaves the one it does not use at 1. The curriculum's books scale the
    matrix and report a font size of 1; reportlab, which the fixtures are
    built with, does the opposite.
    """
    fragments: dict[float, list[tuple[float, float, str]]] = {}

    def visit(text, _cm, tm, _font, size) -> None:
        if text.strip():
            fragments.setdefault(round(tm[5], 1), []).append((
                round(tm[4], 1),
                max(abs(round(tm[0], 2)), abs(round(size or 0, 2))),
                " ".join(text.split()),
            ))

    page.extract_text(visitor_text=visit)
    return [
        (
            baseline,
            min(x for x, _, _ in parts),
            max(size for _, size, _ in parts),
            " ".join(text for _, _, text in sorted(parts, key=lambda p: p[0])),
        )
        for baseline, parts in sorted(fragments.items(), reverse=True)
    ]


def _pdf_statements(page) -> list[str] | None:
    """A module's LOS off its opening page, or None if it carries no block."""
    rows = _pdf_rows(page)
    opening = next((i for i, row in enumerate(rows) if _PDF_PREAMBLE.search(row[3])), None)
    if opening is None:
        return None
    rest = rows[opening + 1:]
    if not rest:
        return []
    # The block is the run set to the first statement's measure and type size.
    # Lines at another measure are taken out rather than taken as the end of
    # it: a sidebar runs down the outer column beside the block, so its lines
    # interleave with the statements by baseline, and stopping at the first of
    # them cuts the block off halfway.
    left, body = rest[0][1], rest[0][2]
    block: list[tuple[float, float, str]] = []
    for baseline, x, size, text in rest:
        if abs(x - left) > _SAME_MEASURE or abs(size - body) > _SAME_MEASURE:
            continue
        # A gap this wide is not leading at all; whatever is below it is
        # another part of the page that happens to share the measure.
        if block and block[-1][0] - baseline > body * _BLOCK_END_RATIO:
            break
        block.append((baseline, size, text))
    if not block:
        return []
    size = max(size for _, size, _ in block)
    if size <= 0:  # nothing to measure the gaps against; take the block whole
        return [" ".join(" ".join(text for _, _, text in block).split())]
    statements, current = [], [block[0][2]]
    for (previous, _, _), (baseline, _, text) in zip(block, block[1:]):
        if previous - baseline > size * _STATEMENT_RATIO:
            statements.append(" ".join(current))
            current = [text]
        else:
            current.append(text)
    statements.append(" ".join(current))
    return [" ".join(s.split()) for s in statements if s.strip()]


def read_volume_pdf(path: Path, *, codes: dict[str, str] | None = None) -> list[Volume]:
    """Read one curriculum PDF into a Volume per topic, or raise.

    Nothing is written and no model is called. A PDF volume holds several
    topics where an ePub volume holds one, so this returns a list; `codes`
    overrides a proposed topic code and is keyed by topic title or by the
    code that would be proposed for it, either case.
    """
    from pypdf import PdfReader

    try:
        reader = PdfReader(str(path))
    except FileNotFoundError:
        raise
    except Exception as exc:
        raise EpubOutlineError(path, f"could not be read as a PDF ({exc})") from exc

    cover = next(
        (m for page in reader.pages[:3] if (m := _PDF_COVER.search(page.extract_text() or ""))), None
    )
    if cover is None:
        raise EpubOutlineError(
            path, "no cover line giving the year, level and volume (expected '<year> LEVEL <n> VOLUME <n>')"
        )

    overrides = {key.strip().lower(): value.upper() for key, value in (codes or {}).items()}

    def page_of(entry) -> int | None:
        """One-based, or None for a bookmark with no resolvable destination —
        which is how the books leave a glossary."""
        try:
            return reader.get_destination_page_number(entry) + 1
        except Exception:
            return None

    # The bookmark list interleaves an entry with the list of its children.
    def children(items: list, index: int) -> list:
        following = items[index + 1] if index + 1 < len(items) else None
        return following if isinstance(following, list) else []

    try:
        outline = reader.outline
    except Exception as exc:
        raise EpubOutlineError(path, f"has no readable bookmarks ({exc})") from exc

    # Every entry one rung below a topic bounds the module before it, whether
    # or not it is a module itself: without the glossary in this list the last
    # module of a topic would swallow it.
    boundaries = sorted(
        {
            page
            for index, entry in enumerate(outline)
            if not isinstance(entry, list)
            for page in (
                [page_of(entry)] + [page_of(child) for child in children(outline, index) if not isinstance(child, list)]
            )
            if page is not None
        }
    )
    last_page = len(reader.pages)

    volumes: list[Volume] = []
    for index, entry in enumerate(outline):
        if isinstance(entry, list):
            continue
        topic_title = " ".join(entry.title.split())
        if _PDF_FRONT_MATTER.match(topic_title):
            continue
        modules: list[Module] = []
        for child in children(outline, index):
            if isinstance(child, list):
                continue
            matched = _PDF_MODULE.match(" ".join(child.title.split()))
            start = page_of(child)
            if not matched or start is None:
                continue
            statements = _pdf_statements(reader.pages[start - 1])
            if not statements:  # an appendix or a glossary filed as a module
                continue
            after = [page for page in boundaries if page > start]
            modules.append(Module(
                title=matched["title"].strip(),
                statements=tuple(statements),
                pages=(start, (after[0] - 1) if after else last_page),
                number=int(matched["number"]),
            ))
        if not modules:
            continue
        proposed = overrides.get(topic_title.lower()) or propose_code(topic_title)
        proposed = overrides.get(proposed.lower(), proposed)
        if not re.fullmatch(r"[A-Z]{2,6}", proposed):
            raise EpubOutlineError(
                path,
                f"no topic code could be proposed for {topic_title!r} (got {proposed!r}); "
                "name one with --topic",
            )
        volumes.append(Volume(
            year=int(cover["year"]),
            level=_ROMAN[cover["level"].lower()],
            pathway=None,  # a PDF cover states no pathway; the owner adds one
            topic_title=topic_title,
            code=proposed,
            modules=tuple(modules),
        ))

    if not volumes:
        raise EpubOutlineError(path, "holds no bookmarked learning module with outcomes")
    return volumes


def merge_topics(volumes: list[Volume]) -> list[Volume]:
    """One Volume per topic, its modules in the order the volumes were given.

    A topic is split across two books more often than not, and each book
    numbers its own modules from one. Concatenating here is what stops the
    ninth module of a topic being given the id of the first.
    """
    merged: dict[tuple[int, str], Volume] = {}
    for volume in volumes:
        key = (volume.level, volume.code)
        held = merged.get(key)
        if held is None:
            merged[key] = volume
            continue
        if held.topic_title != volume.topic_title:
            raise ValueError(
                f"topic code {volume.code} is proposed for both {held.topic_title!r} and "
                f"{volume.topic_title!r}; name one of them with --topic"
            )
        merged[key] = replace(held, modules=held.modules + volume.modules)
    return list(merged.values())


def from_pdf(paths: list[Path], *, codes: dict[str, str] | None = None) -> str:
    """Every PDF given, in order, as one outline `parse` reads back."""
    volumes: list[Volume] = []
    for path in paths:
        volumes.extend(read_volume_pdf(path, codes=codes))
    return render_outline(merge_topics(volumes), command="from-pdf")


# -- Cutting a volume into one file per learning module ---------------------
#
# `textbook ingest` is one document, one unit, one source, and that is the right
# shape: the candidates a chunk is tagged against are the unit's own outcomes,
# a handful of letters rather than hundreds of ids. A curriculum volume is not
# that document -- it holds five to ten modules -- so it is cut up first, and
# each part ingested against the unit it belongs to.
#
# The cut is the book's own: every document of a module carries that reading's
# id in its spine id (`CFA1816-L` the outcomes page, `CFA1816-LM` the reading,
# then references, practice questions, answers, footnotes), which is what
# `read_volume` records on each Module. Grouping that way leaves the cover,
# the navigation and the glossary out of every part; grouping by position
# between outcome pages would sweep the glossary into the last module.

_IMAGE_SRC = re.compile(rb"""(?:src|href)\s*=\s*["']([^"']+\.(?:png|jpe?g|gif|svg))["']""", re.IGNORECASE)


def split_volume(path: Path, out_dir: Path, *, names: list[str] | None = None) -> list[Path]:
    """Write one ePub per learning module and return the files, in book order.

    `names` are the stems to use, one per module -- the unit ids, so a part is
    named for the unit it will be ingested against. Default is the module's
    number and a slug of its title. Each part keeps the images its own
    documents reference, so the exhibits survive extraction.
    """
    import ebooklib
    from ebooklib import epub

    volume = read_volume(path)
    if names is not None and len(names) != len(volume.modules):
        raise EpubOutlineError(
            path,
            f"{len(names)} name(s) given for {len(volume.modules)} learning module(s)",
        )

    book = epub.read_epub(str(path), options={"ignore_ncx": True})
    documents = {item.get_id(): item for item in book.get_items_of_type(ebooklib.ITEM_DOCUMENT)}
    media = {
        item.get_name(): item
        for kind in (ebooklib.ITEM_IMAGE, ebooklib.ITEM_STYLE)
        for item in book.get_items_of_type(kind)
    }

    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for number, module in enumerate(volume.modules, start=1):
        stem = names[number - 1] if names else f"{number:02d}-{_slug(module.title)}"
        part = epub.EpubBook()
        part.set_identifier(f"{path.stem}-{stem}")
        part.set_title(f"{module.title} ({volume.topic_title})")
        part.set_language("en")
        spine = []
        wanted: set[str] = set()
        for item_id in module.items:
            document = documents.get(item_id)
            if document is None:
                continue
            content = document.get_content()
            for match in _IMAGE_SRC.finditer(content):
                name = match.group(1).decode("utf-8", errors="replace").lstrip("./")
                wanted.add(name)
                wanted.add(name.rsplit("/", 1)[-1])
            copied = epub.EpubHtml(
                title=document.get_name(), file_name=document.get_name(), lang="en"
            )
            copied.content = content
            part.add_item(copied)
            spine.append(copied)
        if not spine:
            raise EpubOutlineError(path, f"learning module {number} has no documents")
        for name, item in media.items():
            if name in wanted or name.rsplit("/", 1)[-1] in wanted:
                part.add_item(item)
        part.spine = spine
        part.add_item(epub.EpubNcx())
        part.add_item(epub.EpubNav())
        target = out_dir / f"{stem}.epub"
        epub.write_epub(str(target), part)
        written.append(target)
    return written


def split_volume_pdf(
    paths: list[Path], out_dir: Path, *, topic: str, names: list[str] | None = None
) -> list[Path]:
    """Write one PDF per learning module of `topic` and return them, in order.

    The cut is the book's own, as it is for an ePub: each module's bookmark
    gives its first page and the next entry beside it gives its last. The
    part keeps the bookmarks that fall inside it, rebased, so `ingest` builds
    its tree from them and still needs no model.

    Several volumes may be given, and must be when a topic is carried across
    two of them: the modules are taken from each in turn and numbered through,
    which is the order `outline from-pdf` numbered them in.
    """
    from pypdf import PdfReader, PdfWriter

    from textbook.tree import bookmark_entries

    wanted = topic.strip().lower()
    found: list[tuple[Path, Module]] = []
    held: set[str] = set()
    for path in paths:
        for volume in read_volume_pdf(path):
            held.add(f"{volume.code} ({volume.topic_title})")
            if wanted in (volume.code.lower(), volume.topic_title.lower()):
                found.extend((path, module) for module in volume.modules)
    if not found:
        raise EpubOutlineError(
            paths[0], f"no volume given holds topic {topic!r} (they hold {', '.join(sorted(held))})"
        )
    if names is not None and len(names) != len(found):
        raise EpubOutlineError(
            paths[0],
            f"{len(names)} name(s) given for {len(found)} learning module(s) of {topic}"
            + ("; a topic carried across two volumes needs both of them here" if len(paths) == 1 else ""),
        )

    readers = {path: PdfReader(str(path)) for path in {p for p, _ in found}}
    entries = {path: bookmark_entries(reader) for path, reader in readers.items()}
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for index, (path, module) in enumerate(found):
        if module.pages is None:  # only a module read from an ePub has no pages
            raise EpubOutlineError(path, f"learning module {module.title!r} has no page range")
        first, last = module.pages
        stem = names[index] if names else f"{index + 1:02d}-{_slug(module.title)}"
        writer = PdfWriter()
        for number in range(first, last + 1):
            writer.add_page(readers[path].pages[number - 1])
        parents: dict[int, object] = {}
        for page, depth, title in entries[path]:
            if not first <= page <= last:
                continue
            parent = next((parents[d] for d in range(depth - 1, -1, -1) if d in parents), None)
            parents[depth] = writer.add_outline_item(title, page - first, parent=parent)
            for deeper in [d for d in parents if d > depth]:
                del parents[deeper]
        target = out_dir / f"{stem}.pdf"
        with target.open("wb") as handle:
            writer.write(handle)
        written.append(target)
    return written


