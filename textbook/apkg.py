"""`textbook cards export --apkg`: the canonical card list as an Anki package.

The first adapter over `_build/cards.json`. Every card becomes one Anki note
whose GUID is the card id, in one of exactly two note types with fixed model
ids, so that importing a later export into the same collection updates the
existing notes in place instead of duplicating them: Anki matches on GUID and
model. One deck per unit, named under the subject, plus one for concept
cards. Formula delimiters are rewritten from `$` to the `\\(` `\\)` and
`\\[` `\\]` forms MathJax in Anki renders; nothing else is touched.
"""

from __future__ import annotations

import json
import re
import sqlite3
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from zlib import crc32

import genanki

# Imported rather than restated: see `formulas.DISPLAY_MATH` for what
# happened when these two were written out in both modules.
from textbook.formulas import DISPLAY_MATH as _DISPLAY
from textbook.formulas import INLINE_MATH as _INLINE
from textbook.taxonomy import Taxonomy

#: Fixed on purpose and never changed: a different id would be a different
#: note type to Anki, and every re-import would duplicate the collection.
BASIC_MODEL_ID = 1_726_000_001
CLOZE_MODEL_ID = 1_726_000_002

_CSS = ".card { font-family: -apple-system, Helvetica, Arial, sans-serif; font-size: 20px; text-align: left; color: #111; background: #fff; }"

BASIC_MODEL = genanki.Model(
    BASIC_MODEL_ID, "Wiki Basic",
    fields=[{"name": "Front"}, {"name": "Back"}],
    templates=[{"name": "Card 1", "qfmt": "{{Front}}", "afmt": '{{FrontSide}}<hr id="answer">{{Back}}'}],
    css=_CSS,
)
CLOZE_MODEL = genanki.Model(
    CLOZE_MODEL_ID, "Wiki Cloze",
    fields=[{"name": "Text"}, {"name": "Back Extra"}],
    templates=[{"name": "Cloze", "qfmt": "{{cloze:Text}}", "afmt": "{{cloze:Text}}<br>{{Back Extra}}"}],
    css=_CSS,
    model_type=genanki.Model.CLOZE,
)

@dataclass
class ExportReport:
    path: Path
    notes: int = 0
    decks: list[str] = field(default_factory=list)
    media: list[str] = field(default_factory=list)
    #: Card sides whose formulas mathtext could not draw (source drawn as text).
    unparsed: list[str] = field(default_factory=list)


_IMG_TAG = re.compile(r"<img [^>]*>")


def anki_html(text: str) -> str:
    """Note text to an Anki field: math delimiters MathJax renders, the prose
    HTML-escaped so `a<b` and `&` survive, line breaks kept."""
    import html

    # Image tags the field builder already produced are markup, not prose.
    tags: list[str] = []
    text = _IMG_TAG.sub(lambda m: (tags.append(m.group(0)), f"\x00{len(tags) - 1}\x00")[1], text)
    out: list[str] = []
    pos = 0
    spans = sorted(
        [(m.start(), -m.end(), f"\\[{m.group(1)}\\]") for m in _DISPLAY.finditer(text)]
        + [(m.start(), -m.end(), f"\\({m.group(1)}\\)") for m in _INLINE.finditer(text)]
    )
    spans = [(start, -neg_end, rendered) for start, neg_end, rendered in spans]  # display first at equal starts
    for start, end, rendered in spans:
        if start < pos:
            continue  # inline match inside a display span
        out.append(html.escape(text[pos:start], quote=False))
        out.append(rendered)
        pos = end
    out.append(html.escape(text[pos:], quote=False))
    rendered = "".join(out).replace("\n", "<br>")
    for index, tag in enumerate(tags):
        rendered = rendered.replace(f"\x00{index}\x00", tag)
    return rendered


def deck_id(name: str) -> int:
    """Deterministic deck id in Anki's range, from the name."""
    return (crc32(name.encode("utf-8")) % (1 << 30)) + (1 << 30)


def deck_name(card: dict, taxonomy: Taxonomy | None) -> str:
    subject = taxonomy.subject if taxonomy else "Wiki"
    if card["unit"]:
        unit = taxonomy.unit(card["unit"]) if taxonomy else None
        title = f" {unit.title}" if unit else ""
        return f"{subject}::{card['unit']}{title}"
    return f"{subject}::Concepts"


_IMAGE_LINK = re.compile(r"!\[(?P<caption>[^\]]*)\]\((?P<target>[^)\s]+)\)")


class FieldBuilder:
    """Turns a card side into an Anki field, collecting the media it needs.

    Exhibits (`![caption](path)`) always become `<img>` tags with the file
    packaged. Formulas stay LaTeX for MathJax by default; with `images` on,
    each side's formulas are drawn to one PNG and the LaTeX is replaced by
    an `<img>`, for review where MathJax is not rendered.
    """

    def __init__(self, root: Path | None, media_dir: Path, *, images: bool = False):
        self.root = root
        self.media_dir = media_dir
        self.images = images
        self.media: dict[str, Path] = {}
        self.unparsed: list[str] = []

    def field(self, text: str, card_id: str, side: str) -> str:
        from textbook.formulas import UNVERIFIED, find

        text = text.replace(UNVERIFIED, "").rstrip()
        for m in list(_IMAGE_LINK.finditer(text)):
            source = self._resolve(m["target"])
            if source is None:
                continue
            self.media[source.name] = source
            text = text.replace(m.group(0), f'<img src="{source.name}">')
        if self.images:
            formulas = find(text)
            if formulas:
                from textbook.render import formula_image_name, render_formulas

                # One picture per formula, where the formula stood. Drawing a
                # side's formulas into a single stacked image and appending it
                # to the field is what the first real card did, and it read
                # "Using , the variance is ..." with the equation adrift at the
                # bottom: fine while every formula sat on its own line, wrong
                # the moment one appears inside a sentence.
                pieces: list[str] = []
                cursor = 0
                for formula in formulas:
                    name = formula_image_name([formula.latex])
                    drawn = render_formulas([formula.latex], self.media_dir / name)
                    if not drawn.parsed:
                        self.unparsed.append(f"{card_id} {side}")
                    self.media[name] = drawn.path
                    pieces.append(text[cursor:formula.start])
                    pieces.append(f'<img src="{name}">')
                    cursor = formula.end
                pieces.append(text[cursor:])
                # Through `anki_html` like every other field: it escapes the
                # prose and leaves these `<img>` tags alone, and no `$` is left
                # for it to turn into a MathJax delimiter.
                text = "".join(pieces)
        return anki_html(text)

    def _resolve(self, target: str) -> Path | None:
        if target.startswith(("http://", "https://")) or self.root is None:
            return None
        candidate = self.root / target
        return candidate if candidate.is_file() else None


def exportable(cards: list[dict]) -> list[dict]:
    """The cards a flip-card adapter can carry: every type but essay.

    An essay is a timed answer marked against a rubric; a front and a back
    in Anki or the quiz bot would turn it into a recall card it is not.
    """
    return [card for card in cards if card.get("type") != "essay"]


def build_package(cards: list[dict], taxonomy: Taxonomy | None, *, root: Path | None = None,
                  media_dir: Path | None = None, images: bool = False) -> tuple[genanki.Package, list[str], FieldBuilder]:
    builder = FieldBuilder(root, media_dir or Path(tempfile.mkdtemp(prefix="textbook-apkg-")), images=images)
    decks: dict[str, genanki.Deck] = {}
    for card in exportable(cards):
        name = deck_name(card, taxonomy)
        deck = decks.get(name)
        if deck is None:
            deck = decks[name] = genanki.Deck(deck_id(name), name)
        tags = [t.replace(" ", "_") for t in card["tags"]]
        front = builder.field(card["front"], card["id"], "front")
        if card["type"] == "cloze":
            note = genanki.Note(model=CLOZE_MODEL, fields=[front, ""], tags=tags, guid=card["id"])
        else:
            back = builder.field(card["back"], card["id"], "back")
            note = genanki.Note(model=BASIC_MODEL, fields=[front, back], tags=tags, guid=card["id"])
        deck.add_note(note)
    names = sorted(decks)
    package = genanki.Package([decks[n] for n in names], media_files=[str(p) for p in builder.media.values()])
    return package, names, builder


def export_apkg(cards: list[dict], out: Path, taxonomy: Taxonomy | None, *, root: Path | None = None,
                images: bool = False) -> ExportReport:
    with tempfile.TemporaryDirectory(prefix="textbook-apkg-") as tmp:
        package, names, builder = build_package(cards, taxonomy, root=root, media_dir=Path(tmp), images=images)
        out.parent.mkdir(parents=True, exist_ok=True)
        # A fixed timestamp keeps two exports of the same list byte-comparable.
        package.write_to_file(str(out), timestamp=0)
    return ExportReport(path=out, notes=len(exportable(cards)), decks=names, media=sorted(builder.media), unparsed=builder.unparsed)


def inspect_apkg(path: Path) -> dict:
    """What Anki will see: note GUIDs, fields, model ids, deck names, and the
    packaged media, read from the package's own SQLite and media map. This is
    how the tests check the no-duplicates promise without an Anki install."""
    with zipfile.ZipFile(path) as archive, tempfile.TemporaryDirectory() as tmp:
        member = next(n for n in archive.namelist() if n.startswith("collection.anki2"))
        db = Path(archive.extract(member, tmp))
        conn = sqlite3.connect(db)
        try:
            rows = conn.execute("select guid, flds from notes order by id").fetchall()
            models = conn.execute("select models from col").fetchone()[0]
            decks = conn.execute("select decks from col").fetchone()[0]
        finally:
            conn.close()
        media = json.loads(archive.read("media").decode("utf-8")) if "media" in archive.namelist() else {}
    return {
        "guids": [guid for guid, _ in rows],
        "fields": [flds for _, flds in rows],
        "model_ids": sorted(int(k) for k in json.loads(models)),
        "deck_names": sorted(d["name"] for d in json.loads(decks).values() if d["name"] != "Default"),
        "media": sorted(media.values()),
    }
