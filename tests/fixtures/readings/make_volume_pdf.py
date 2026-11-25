"""Regenerate the fixture curriculum volumes, the shape `outline from-pdf` reads.

Two invented volumes, written in the implementer's own words. Nothing here is
curriculum text. They carry the four things the PDF reader depends on, and
each is here because the real books have it:

* a cover line giving the year, the level and the volume number;
* a bookmark tree of topic -> learning module -> section, with page
  destinations, which is the document tree and the reason no model is needed;
* a learning-outcomes block per module whose statements are separated by
  nothing but a wider line gap -- there is no bullet glyph in a text layer,
  so the reader segments them by leading and this fixture reproduces that;
* the awkward cases: a front-matter pseudo-topic, a glossary and an appendix
  bookmarked among the modules with no outcomes of their own, and one topic
  continued into a second volume with its module numbers starting over.

The real books also bookmark a glossary with no destination at all, which the
reader skips down the same branch as a bookmark carrying no outcomes; that
one shape is not reproduced here because reportlab will not write it.

Run from this directory: ``../../../../.venv/bin/python make_volume_pdf.py``.
"""

from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

HERE = Path(__file__).parent
WIDTH, HEIGHT = A4

BODY_X, LOS_X, SIDEBAR_X = 84.0, 141.1, 400.0
LEADING, LOS_GAP = 12.5, 15.3  # within a statement; between two of them
WRAP = 68

#: A note set in the outer column of a module's opening page, beside the
#: outcomes and in a smaller size, as the books set one.
SIDEBAR = [
    "Two invented bodies set the rules",
    "referred to throughout this made-up",
    "learning module, and not all of",
    "them are named here.",
]

#: title, outcomes, sections, and optionally a sidebar. An empty outcome list
#: is a module the reader must skip: the real books carry one, an appendix
#: filed as a module.
VOLUMES = {
    "jars-volume-1": {
        "cover": ["JAR METHODS,", "CHART READING"],
        "year": 2027,
        "level": "I",
        "number": 1,
        "topics": [
            ("How to Use the Invented Curriculum", [("Errata", [], ["Feedback"])]),
            ("Jar Methods", [
                ("Allocating a Made-Up Portfolio", [
                    "describe how an invented investor splits savings between a rainy-day jar and a growth jar",
                    "explain why the size of the rainy-day jar depends on how soon the money is needed",
                    "calculate the weight of each jar after one jar has grown and the other has not",
                ], ["Introduction", "Sizing the Rainy-Day Jar", "Practice Problems"]),
                # A note set in the outer column beside the outcomes, as the
                # books set one. Its lines interleave with the statements by
                # baseline, so a reader that stops at the first line off the
                # measure cuts this module's outcomes in half, and one that
                # takes everything indented swallows the note into them.
                ("Rebalancing the Jars", [
                    "contrast a rule that rebalances on a calendar with one that rebalances on a threshold",
                    "calculate the drift of a jar between two rebalancing dates",
                ], ["Introduction", "Calendar and Threshold Rules"], SIDEBAR),
                ("Glossary", [], ["Terms"]),
            ]),
            ("Chart Reading", [
                ("Reading a Made-Up Chart", [
                    "interpret a chart of jar weights drawn over a single made-up year",
                ], ["Introduction", "Axes and Scales"]),
                # Every statement here fits on one line, so the block holds no
                # within-statement gap and the page's prose is the only thing
                # that says what the line leading is.
                ("Scaling an Axis", [
                    "describe a linear scale",
                    "contrast a linear scale with a log one",
                ], ["Introduction"]),
                ("Appendices", [], ["Tables"]),
            ]),
        ],
    },
    "jars-volume-2": {
        "cover": ["JAR METHODS"],
        "year": 2027,
        "level": "I",
        "number": 2,
        "topics": [
            ("How to Use the Invented Curriculum", [("Errata", [], [])]),
            # The module numbers start over, as they do in a real volume that
            # continues a topic: these are the topic's third and fourth.
            ("Jar Methods", [
                ("Funding a Third Jar", [
                    "explain when a third jar earns its place beside the first two",
                ], ["Introduction", "The Case for a Third Jar"]),
                ("Emptying a Jar", [
                    "describe the order in which an invented investor empties the jars",
                    "calculate how long a jar lasts at a fixed rate of withdrawal",
                ], ["Introduction", "Withdrawal Order"]),
            ]),
        ],
    },
}

FILLER = (
    "This paragraph is invented filler so that a section has text under it for "
    "the chunker to cut and for a passage to be quoted from. It says nothing "
    "about any real subject and is written in the implementer's own words."
)


def wrap(text: str, width: int = WRAP) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        candidate = f"{line} {word}".strip()
        if len(candidate) > width and line:
            lines.append(line)
            line = word
        else:
            line = candidate
    if line:
        lines.append(line)
    return lines


def furniture(pdf: canvas.Canvas, running: str, folio: int) -> None:
    """The header and footer every page of a real volume repeats.

    The head carries the folio, which is the only thing about it that is
    regular: the title beside it changes with the section. The footer is the
    same line throughout. The extractor has to drop both.
    """
    pdf.setFont("Helvetica", 8)
    pdf.drawString(BODY_X, HEIGHT - 60, f"{running} {folio}")
    pdf.drawString(BODY_X, 30, "(c) Invented Institute. For candidate use only. Not for distribution.")


def build(stem: str, spec: dict) -> Path:
    target = HERE / f"{stem}.pdf"
    pdf = canvas.Canvas(str(target), pagesize=A4)
    # The folio the book prints, which is not the page's position in the file:
    # the front matter is numbered apart, as it is in the real volumes.
    folio = 100

    # -- cover
    pdf.setFont("Helvetica-Bold", 24)
    y = HEIGHT - 200
    for line in spec["cover"]:
        pdf.drawString(BODY_X, y, line)
        y -= 28
    pdf.setFont("Helvetica", 12)
    pdf.drawString(BODY_X, y - 20, "Invented Program Curriculum")
    pdf.drawString(BODY_X, y - 40, f"{spec['year']} • LEVEL {spec['level']} • VOLUME {spec['number']}")
    pdf.showPage()

    for topic_title, modules in spec["topics"]:
        topic_key = f"topic-{topic_title}"
        pending_topic = topic_key
        for number, entry in enumerate(modules, start=1):
            title, outcomes, sections = entry[0], entry[1], entry[2]
            sidebar = entry[3] if len(entry) > 3 else []
            running = f"Learning Module {number} {title}" if outcomes else title
            pdf.bookmarkPage(f"mod-{topic_title}-{number}")
            if pending_topic:
                pdf.bookmarkPage(topic_key)
                pdf.addOutlineEntry(topic_title, topic_key, level=0)
                pending_topic = ""
            label = f"Learning Module {number}\t{title}" if outcomes else title
            pdf.addOutlineEntry(label, f"mod-{topic_title}-{number}", level=1)

            folio += 1
            furniture(pdf, running, folio)
            pdf.setFont("Helvetica-Bold", 16)
            pdf.drawString(BODY_X, HEIGHT - 120, title)
            y = HEIGHT - 170
            if outcomes:
                pdf.setFont("Helvetica-Bold", 11)
                pdf.drawString(BODY_X + 4, y, "LEARNING OUTCOMES")
                y -= 18.5
                pdf.setFont("Helvetica-Bold", 9)
                pdf.drawString(BODY_X + 9, y, "Mastery The candidate should be able to:")
                y -= 21.1
                pdf.setFont("Helvetica", 10)
                top = y
                for outcome in outcomes:
                    for line in wrap(outcome, 60):
                        pdf.drawString(LOS_X, y, line)
                        y -= LEADING
                    y -= LOS_GAP - LEADING  # the wider gap that ends a statement
                if sidebar:
                    # Set beside the block, a point off its first baseline so
                    # the two interleave the way the books' do, in the smaller
                    # size the books use for it.
                    pdf.setFont("Helvetica", 9)
                    side = top - 1.0
                    for line in sidebar:
                        pdf.drawString(SIDEBAR_X, side, line)
                        side -= 11.0
                    pdf.setFont("Helvetica", 10)
            # The books open the reading itself under the outcomes block, on
            # the same page. Its prose is what tells the reader the leading
            # when no statement runs to a second line.
            y -= 40
            pdf.setFont("Helvetica-Bold", 12)
            pdf.drawString(BODY_X, y, "INTRODUCTION")
            y -= 20
            pdf.setFont("Helvetica", 10)
            for line in wrap(FILLER):
                pdf.drawString(BODY_X, y, line)
                y -= LEADING
            pdf.showPage()

            for section in sections:
                pdf.bookmarkPage(f"sec-{topic_title}-{number}-{section}")
                pdf.addOutlineEntry(section, f"sec-{topic_title}-{number}-{section}", level=2)
                folio += 1
                furniture(pdf, running, folio)
                pdf.setFont("Helvetica-Bold", 12)
                pdf.drawString(BODY_X, HEIGHT - 120, section)
                y = HEIGHT - 145
                pdf.setFont("Helvetica", 10)
                for line in wrap(f"{section}. {FILLER}"):
                    pdf.drawString(BODY_X, y, line)
                    y -= LEADING
                pdf.showPage()

    pdf.save()
    return target


if __name__ == "__main__":
    for stem, spec in VOLUMES.items():
        print(build(stem, spec))
