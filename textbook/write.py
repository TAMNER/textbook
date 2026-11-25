"""The write gate: the one door through which tooling puts a note in the wiki.

Lint is the gate on what is already in the vault. This is the gate on what
is about to go in, and it is stricter in one way that matters: a note is
validated *before* it is written, so a sixth link, a malformed card, or a
link to a note that does not exist is refused at write time and never lands
on disk. Git is the undo for everything else; nothing should need undoing
that a parser could have caught.

Two helpers do the editing that compile needs without rewriting a note
wholesale: `set_section` swaps one `## ` section's body and leaves every
other byte alone; `insert_section_before` adds one.
"""

from __future__ import annotations

import re
from pathlib import Path
import yaml

from textbook.layout import Vault
from textbook.notes import NoteError, parse_note, split_sections

_WIKILINK_ANYWHERE = re.compile(r"\[\[(?P<target>[^\[\]|#]+)(?:[|#][^\[\]]*)?\]\]")


class WriteRefused(ValueError):
    """A note that must not be written. Nothing was."""


# --- frontmatter ---------------------------------------------------------------


def render_frontmatter(pairs: list[tuple[str, object]]) -> str:
    """YAML frontmatter with the keys in the order given. Each value goes
    through the emitter on its own so quoting is right and the key order is
    the contract's. Lists are flow style; scalars block style."""
    lines = ["---"]
    for key, value in pairs:
        dumped = yaml.safe_dump(
            {key: value}, default_flow_style=None if isinstance(value, list) else False,
            allow_unicode=True, width=10_000, sort_keys=False,
        )
        lines.append(dumped.rstrip("\n"))
    lines.append("---")
    return "\n".join(lines) + "\n"


def split_frontmatter(text: str) -> tuple[str, str]:
    """(head, body): the `---` block with its trailing newline, and the rest.
    A note with no frontmatter has an empty head."""
    if not text.startswith("---\n"):
        return "", text
    end = text.find("\n---\n", 4)
    if end < 0:
        return "", text
    return text[: end + 5], text[end + 5 :]


# --- sections --------------------------------------------------------------------


def _section_lines(body: str) -> list[tuple[str, int, int]]:
    """(title, first line index, line index after the last) for every `## `
    section, over line indexes into body.splitlines()."""
    lines = body.splitlines()
    found: list[tuple[str, int, int]] = []
    in_fence = False
    open_at: tuple[str, int] | None = None
    for index, line in enumerate(lines):
        if line.startswith("```"):
            in_fence = not in_fence
        if not in_fence and line.startswith("## "):
            if open_at is not None:
                found.append((open_at[0], open_at[1], index))
            open_at = (line[3:].strip(), index)
    if open_at is not None:
        found.append((open_at[0], open_at[1], len(lines)))
    return found


def get_section(body: str, title: str) -> str | None:
    """The text under `## title`, stripped; None when there is no such section."""
    for section in split_sections(body)[1]:
        if section.title == title:
            return section.body
    return None


def set_section(body: str, title: str, content: str) -> str:
    """Replace the text under `## title`. The heading line and everything
    outside the section are untouched. Raises when the section is absent."""
    lines = body.splitlines()
    for found, start, end in _section_lines(body):
        if found == title:
            replacement = [lines[start], ""]
            if content.strip():
                replacement += content.strip("\n").splitlines() + [""]
            return "\n".join(lines[:start] + replacement + lines[end:]).rstrip("\n") + "\n"
    raise WriteRefused(f"no section {title!r} to set")


def insert_section_before(body: str, before: str, title: str, content: str) -> str:
    """Add `## title` with `content` immediately before `## before`."""
    lines = body.splitlines()
    for found, start, _ in _section_lines(body):
        if found == before:
            block = [f"## {title}", ""] + ([*content.strip("\n").splitlines(), ""] if content.strip() else [])
            return "\n".join(lines[:start] + block + lines[start:]).rstrip("\n") + "\n"
    raise WriteRefused(f"no section {before!r} to insert before")


# --- links -----------------------------------------------------------------------


def wikilinks_in(text: str) -> list[str]:
    """Every `[[Target]]` target in `text`, in order, duplicates kept."""
    return [m["target"].strip() for m in _WIKILINK_ANYWHERE.finditer(text)]


def note_exists(root: Path, target: str) -> bool:
    """Whether a note titled `target` exists anywhere a note may live: the
    same recursive walk lint, the index, and compile use."""
    return any(path.stem == target for _, path in Vault(root).iter_notes())


# --- the gate ----------------------------------------------------------------------


def write_note(path: Path, text: str, *, root: Path | None = None) -> bool:
    """Validate, then write. Returns whether the file changed.

    With `root`, every link in the Links block must point at a note that
    exists, so compile cannot leave a dangling link behind; lint reports the
    ones the owner leaves by hand.
    """
    try:
        note = parse_note(text)
    except NoteError as exc:
        raise WriteRefused(f"{path.name}: {exc}") from exc
    if root is not None:
        missing = [l.target for l in note.links if not note_exists(root, l.target)]
        if missing:
            raise WriteRefused(
                f"{path.name}: links to {', '.join(f'[[{t}]]' for t in missing)}, which do not exist; "
                "create the note first"
            )
    if path.is_file() and path.read_text(encoding="utf-8") == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return True
