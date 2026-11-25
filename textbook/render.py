"""Formulas to pictures, for the places that cannot render LaTeX.

matplotlib's mathtext draws fractions, sub- and superscripts, Greek, sums,
roots, and most of what a curriculum formula needs, with no TeX installed.
Two consumers: the quiz-bot feed, whose messages have no math entity in any
library the bot can use today, and the Anki package's images switch, for
review on AnkiWeb, which is not documented to render MathJax.

A formula mathtext cannot draw is not dropped: its LaTeX source is drawn as
plain text instead and the caller is told, so the export never fails on one
odd fragment.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

#: TeX that mathtext does not know but a curriculum formula may carry.
_STRIP = (r"\limits", r"\displaystyle", r"\left", r"\right", r"\,", r"\;", r"\!", r"\text")
_DOLLARS = re.compile(r"\$")


@dataclass(frozen=True)
class Rendered:
    path: Path
    #: False when mathtext refused the LaTeX and the source was drawn as text.
    parsed: bool


def _prepare(latex: str) -> str:
    out = latex.strip()
    for token in _STRIP:
        out = out.replace(token, "")
    return _DOLLARS.sub("", out)


def render_formulas(latexes: list[str], out: Path, *, dpi: int = 200, fontsize: int = 16) -> Rendered:
    """Draw one or more formulas, stacked, into a PNG at `out`."""
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib import mathtext
    from matplotlib.figure import Figure

    lines: list[tuple[str, bool]] = []
    for latex in latexes:
        prepared = _prepare(latex)
        try:
            mathtext.MathTextParser("path").parse(f"${prepared}$")
            lines.append((f"${prepared}$", True))
        except Exception:
            lines.append((latex.strip(), False))

    fig = Figure(figsize=(6, 0.7 * max(len(lines), 1) + 0.3), dpi=dpi)
    for n, (text, parsed) in enumerate(lines):
        y = 1 - (n + 0.5) / max(len(lines), 1)
        fig.text(0.03, y, text, fontsize=fontsize if parsed else fontsize - 4,
                 family="serif" if parsed else "monospace", va="center")
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, bbox_inches="tight", pad_inches=0.15, facecolor="white")
    return Rendered(out, all(parsed for _, parsed in lines))


def formula_image_name(latexes: list[str]) -> str:
    """A stable file name for a set of formulas, so a re-export overwrites."""
    digest = hashlib.sha256("\n".join(l.strip() for l in latexes).encode("utf-8")).hexdigest()[:12]
    return f"formula-{digest}.png"
