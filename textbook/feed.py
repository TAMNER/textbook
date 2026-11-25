"""`textbook cards export --feed`: the quiz-bot feed, with pictures.

The bot's messages have no math entity in any library it can use today, so
a card side that carries a formula or an exhibit ships with an image: the
exhibit itself, copied out of raw, or the side's formulas drawn by the
renderer. The JSON keeps the LaTeX too, so a bot on a library that renders
math natively can choose the text. Image paths are relative to the feed
directory; the bot resolves them against the JSON file's location.
"""

from __future__ import annotations

import json
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from textbook.apkg import exportable
from textbook.formulas import UNVERIFIED, find
from textbook.render import formula_image_name, render_formulas

MEDIA = "media"
_IMAGE_LINK = re.compile(r"!\[(?P<caption>[^\]]*)\]\((?P<target>[^)\s]+)\)")


@dataclass
class FeedReport:
    path: Path
    cards: int = 0
    images: int = 0
    unparsed: list[str] = field(default_factory=list)
    missing_exhibits: list[str] = field(default_factory=list)


def side_image(text: str, card_id: str, side: str, root: Path, media_dir: Path, report: FeedReport) -> str | None:
    """The image a side needs, written under media_dir; its feed-relative path, or None."""
    exhibit = _IMAGE_LINK.search(text)
    if exhibit:
        source = root / exhibit["target"]
        if not source.is_file():
            report.missing_exhibits.append(f"{card_id} {side}: {exhibit['target']}")
            return None
        media_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, media_dir / source.name)
        return f"{MEDIA}/{source.name}"
    formulas = [f.latex for f in find(text)]
    if not formulas:
        return None
    name = formula_image_name(formulas)
    rendered = render_formulas(formulas, media_dir / name)
    if not rendered.parsed:
        report.unparsed.append(f"{card_id} {side}")
    return f"{MEDIA}/{name}"


def export_feed(cards: list[dict], out_dir: Path, root: Path) -> FeedReport:
    out_dir.mkdir(parents=True, exist_ok=True)
    media_dir = out_dir / MEDIA
    cards = exportable(cards)  # essay cards are not for the quiz bot
    report = FeedReport(path=out_dir / "cards.json", cards=len(cards))
    enriched: list[dict] = []
    for card in cards:
        entry = dict(card)
        for side in ("front", "back"):
            text = entry.get(side) or ""
            entry[side] = text.replace(UNVERIFIED, "").rstrip()
            image = side_image(text, card["id"], side, root, media_dir, report) if text else None
            entry[f"{side}_image"] = image
            if image:
                report.images += 1
        enriched.append(entry)
    report.path.write_text(json.dumps(enriched, indent=2, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
    return report
