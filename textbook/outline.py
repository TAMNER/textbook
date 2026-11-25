"""Outline formats: plain text in, a Taxonomy out.

Every format is a function `parse(text) -> Taxonomy` that raises OutlineError
with a line number on the first line it cannot read. Parsing is all-or-nothing
by construction: a Taxonomy exists only once every line was understood, so
the load command has nothing to write until the whole outline is sound.

Two formats. The subject's own outline (`outline_syllabus.py`) is the only module
in the package that may say the subject's words; the generic one
(`outline_generic.py`) is how any other subject reaches the same tree.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator

from textbook.taxonomy import Taxonomy

FORMATS = ("syllabus", "generic")


class OutlineError(ValueError):
    """A line the parser could not read. Carries the line number."""

    def __init__(self, line_no: int, message: str) -> None:
        self.line_no = line_no
        self.message = message
        super().__init__(f"line {line_no}: {message}")


def content_lines(text: str) -> Iterator[tuple[int, str]]:
    """(line number, stripped text) for every line that carries content.

    Blank lines and `#` comments are skipped so an outline can be annotated by
    hand; everything else must be readable, or it is an error. Line numbers
    are 1-based over the whole file, so an error can be found in an editor.
    """
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        yield number, line


def _parsers() -> dict[str, Callable[[str], Taxonomy]]:
    from textbook import outline_syllabus, outline_generic

    return {"syllabus": outline_syllabus.parse, "generic": outline_generic.parse}


def parse_outline(text: str, fmt: str) -> Taxonomy:
    try:
        parser = _parsers()[fmt]
    except KeyError:
        raise ValueError(f"unknown outline format {fmt!r} (expected one of {', '.join(FORMATS)})")
    return parser(text)
