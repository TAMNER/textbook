"""Regenerate a fixture PDF from its Markdown with reportlab.

``make_pdf.py`` writes allocating-jars.pdf from allocating-jars.md;
``make_pdf.py jars-arithmetic`` writes jars-arithmetic.pdf, embedding the
chart it links and laying out its captioned table. Formulas lose their `$`
delimiters on the way, as a real PDF text layer would, so the PDF fixture is
the source whose formulas arrive unverified. One top-level section per
page. Run from this directory: ``../../../../.venv/bin/python make_pdf.py``.
"""

import re
import sys
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

HERE = Path(__file__).parent
styles = getSampleStyleSheet()
LEVELS = {1: "Title", 2: "Heading1", 3: "Heading2"}


def main(stem: str) -> None:
    story = []
    for block in HERE.joinpath(f"{stem}.md").read_text(encoding="utf-8").split("\n\n"):
        block = block.strip()
        if not block:
            continue
        heading = re.match(r"^(#{1,3})\s+(.+)$", block)
        if heading:
            level = len(heading[1])
            if level == 2 and story:
                story.append(PageBreak())  # one top-level section per page
            story.append(Paragraph(heading[2], styles[LEVELS[level]]))
            story.append(Spacer(1, 8))
            continue
        image = re.match(r"^!\[(.*)\]\((\S+)\)$", block)
        if image:
            story.append(Image(str(HERE / image[2]), width=360, height=216))
            story.append(Paragraph(image[1], styles["Italic"]))
            story.append(Spacer(1, 6))
            continue
        if block.startswith(("Table:", "|")):
            lines = block.splitlines()
            caption = lines.pop(0)[len("Table:"):].strip() if lines[0].startswith("Table:") else ""
            rows = [[c.strip() for c in line.strip("|").split("|")] for line in lines if not re.match(r"^\|?\s*-", line)]
            table = Table(rows)
            table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.grey)]))
            if caption:
                story.append(Paragraph(caption, styles["Italic"]))
            story.append(table)
            story.append(Spacer(1, 6))
            continue
        text = block.replace("$$", "").replace("$", "").replace("\n", " ")
        text = text.replace("&", "&amp;").replace("<", "&lt;")
        story.append(Paragraph(text, styles["Normal"]))
        story.append(Spacer(1, 6))
    SimpleDocTemplate(str(HERE / f"{stem}.pdf"), pagesize=A4, title=stem).build(story)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "allocating-jars")
