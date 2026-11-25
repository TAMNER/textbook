"""Filing a tutor's answer into the vault as a query note.

The vault's guide says a good answer is filed back as
`queries/<YYYY-MM-DD>-<slug>.md`, so questions compound into the reference.
This is the app's one write into the notes besides its own log, so it goes
through the vault's own door: the note is built in the query shape, passed
through `write_note` (which validates it with the same parser lint uses),
and logged with `append_log` in the form `textbook log append` writes.

Everything that names something is checked against what exists, by listing,
never by joining a name onto a path: outcomes against the taxonomy and the
outcome notes on disk, concepts against the concept notes on disk, and
provenance refs against the stored document trees with lint's own check. A
name that does not check out is left out; an answer left with no outcome is
refused, because a query must be routed through at least one.

A file is never overwritten and never renamed: a slug already taken gets
`-2`, `-3` and so on.
"""

from __future__ import annotations

import re
import threading
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from textbook import lint
from textbook.layout import TYPED_DIRS, Vault
from textbook.log import append_log
from textbook.notes import MAX_LINKS
from textbook.taxonomy import read_taxonomy
from textbook.write import WriteRefused, render_frontmatter, write_note

#: The longest slug, in characters; the date and any `-n` come on top.
MAX_SLUG = 60
#: What a question that cleans away to nothing is filed as.
FALLBACK_SLUG = "answer"
#: The most numbered variants tried before giving up on a slug.
MAX_COLLISIONS = 999

#: A `<doc-id>:<node-id>` ref, the shape the query contract accepts, not
#: glued to a longer word on either side.
_REF = re.compile(r"(?<![A-Za-z0-9_-])([a-z0-9][a-z0-9-]*:[A-Za-z0-9_-]+)(?![A-Za-z0-9_:/-])")
_CARD_FENCE = re.compile(r"^```\s*card\s*$")
_HEADING = re.compile(r"^#{1,2} ")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
#: A markdown image link, matched exactly as lint matches it.
_IMAGE_LINK = re.compile(r"!\[(?P<caption>[^\]]*)\]\((?P<target>[^)\s]+)\)")
#: A wikilink or embed, its target read exactly as lint reads it.
_WIKILINK = re.compile(r"(?P<embed>!?)\[\[(?P<target>[^\[\]|#]+)(?P<rest>(?:[|#][^\[\]]*)?)\]\]")

#: One filing at a time in this process, so two clicks cannot pick the same
#: free name between them.
_LOCK = threading.Lock()


class FilingError(ValueError):
    """An answer that cannot be filed, with a reason the page can show.
    Nothing was written."""


@dataclass(frozen=True)
class FiledAnswer:
    path: Path
    #: The name after the date, with any `-n`: the log entry's subject.
    slug: str


def slugify(question: str) -> str:
    """Lower-case ASCII words joined by hyphens, at most MAX_SLUG characters,
    never empty. Accents fold to their letters; anything else that is not a
    letter or digit (separators, dots, scripts with no ASCII form) is a gap."""
    folded = unicodedata.normalize("NFKD", question).encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", folded).strip("-")
    if len(slug) > MAX_SLUG:
        cut = slug[: MAX_SLUG + 1]
        slug = cut.rsplit("-", 1)[0] if "-" in cut[1:] else slug[:MAX_SLUG]
        slug = slug.strip("-")[:MAX_SLUG].strip("-")
    return slug or FALLBACK_SLUG


def _stems(root: Path, kind: str) -> set[str]:
    """The note stems in one typed directory, from a listing. Lint looks for
    a query's outcomes and concepts directly in these directories."""
    base = root / TYPED_DIRS[kind]
    return {p.stem for p in base.glob("*.md")} if base.is_dir() else set()


def _unique(values) -> list[str]:
    seen: dict[str, None] = {}
    for value in values:
        seen.setdefault(str(value), None)
    return list(seen)


def provenance_refs(root: Path, text: str) -> list[str]:
    """The `<doc-id>:<node-id>` refs in `text` that name a node in a stored
    tree, in order of first mention, checked as lint checks them."""
    lint._TREE_NODES.clear()  # lint's own cache, cleared as lint clears it, so a tree ingested since counts
    return [ref for ref in _unique(_REF.findall(text)) if lint._unresolved_provenance(root, [ref]) is None]


def _clean_question(question: str) -> str:
    return _CONTROL.sub("", question).strip()


def _answer_body(answer: str) -> str:
    """The reply as the body may carry it: a `## ` heading would open a
    section (a `## Links` one would be read as links), and a `card` fence
    would be a card, which a query may not hold. Headings outside a fence
    become `###`, as the note parser reads fences; card fences become text."""
    lines: list[str] = []
    in_fence = False
    for line in answer.strip().splitlines():
        if line.startswith("```"):
            if not in_fence and _CARD_FENCE.match(line):
                line = "```text"
            in_fence = not in_fence
        elif not in_fence and _HEADING.match(line):
            line = "### " + line.lstrip("#").lstrip()
        lines.append(line)
    return "\n".join(lines)


def _without_local_images(body: str) -> str:
    """The body with every image link that is not a web link turned into its
    caption as text. Lint requires a local image to resolve from the note's
    own directory; a model's reply or a question is never trusted to name a
    file, and nothing in it is looked up on disk, so every local image link
    goes, inside a code fence too, since lint reads those as well. Repeated
    until none is left, because dropping one can close the brackets of
    another."""
    def replace(m: re.Match) -> str:
        if m["target"].startswith(("http://", "https://")):
            return m[0]
        caption = m["caption"].strip()
        return f"(image: {caption})" if caption else "(image)"

    while True:
        cleaned = _IMAGE_LINK.sub(replace, body)
        if cleaned == body:
            return cleaned
        body = cleaned


def _note_names(root: Path) -> Callable[[str], str | None]:
    """A wikilink target → the stem of the note it names, or None. The
    stems are lint's own (every typed note on disk), matched exactly first;
    aliases and other cases are read only when that fails."""
    stems = {path.stem for _, path in Vault(root).iter_notes()}
    others: dict[str, str] = {}
    read = False

    def resolve(target: str) -> str | None:
        nonlocal read
        if target in stems:
            return target
        if not read:
            import frontmatter

            read = True
            for _, path in Vault(root).iter_notes():
                try:
                    aliases = frontmatter.load(path).metadata.get("aliases") or []
                except Exception:  # an unreadable note is lint's to report
                    continue
                for alias in aliases if isinstance(aliases, list) else []:
                    others.setdefault(str(alias).casefold(), path.stem)
            for stem in sorted(stems):
                others.setdefault(stem.casefold(), stem)
        return others.get(target.casefold())

    return resolve


def _settled_links(body: str, resolve: Callable[[str], str | None]) -> str:
    """The body with every wikilink lint would call dangling written as its
    text, so a filing never adds a warning to the vault. A link to a note by
    alias or in another case points at the note by name, its words kept as
    the display text. At most MAX_LINKS notes stay linked, the vault's cap
    on a note's links; a link to any further note is written as text too."""
    kept: list[str] = []

    def replace(m: re.Match) -> str:
        target, rest = m["target"].strip(), m["rest"]
        shown = rest.rsplit("|", 1)[1].strip() if "|" in rest else target
        stem = resolve(target)
        if stem is None or (stem not in kept and len(kept) >= MAX_LINKS):
            return shown or target
        if stem not in kept:
            kept.append(stem)
        if stem == target:
            return m[0]
        display = rest if "|" in rest else f"{rest}|{target}"
        return f"{m['embed']}[[{stem}{display}]]"

    return _WIKILINK.sub(replace, body)


def _note_text(*, question: str, answer: str, outcomes: list[str], concepts: list[str],
               provenance: list[str], asked: date, resolve: Callable[[str], str | None]) -> str:
    head = render_frontmatter([
        ("type", "query"),
        ("asked", asked),
        ("question", " ".join(question.split())),
        ("outcomes", [f"[[{o}]]" for o in outcomes]),
        ("concepts", [f"[[{c}]]" for c in concepts]),
        ("provenance", provenance),
        ("aliases", []),
    ])
    quoted = "\n".join(f"> {line}".rstrip() for line in question.splitlines())
    routed = ", ".join(f"`{TYPED_DIRS['outcome']}/{o}.md`" for o in outcomes)
    body = _settled_links(_without_local_images(
        f"**Question.**\n\n{quoted}\n\n"
        f"**Answer.**\n\n{_answer_body(answer)}\n\n"
        f"Filed from the Study chat, routed through {routed}.\n"
    ), resolve)
    return f"{head}\n{body}"


def file_answer(root: Path, *, question: str, answer_markdown: str, outcomes: list[str],
                concepts: list[str], asked: date, outcome_label: str = "outcome") -> FiledAnswer:
    """Write one query note for a question and its answer, then log it.

    Raises FilingError, having written nothing, when the question or the
    answer is blank, when no outcome checks out, or when the write gate
    refuses the note. `outcome_label` is the taxonomy's word for an
    outcome, for the message a refusal carries.
    """
    root = Path(root)
    question = _clean_question(question)
    if not question:
        raise FilingError("There is no question to file this answer under.")
    if not answer_markdown.strip():
        raise FilingError("There is no answer to file.")

    taxonomy = read_taxonomy(root)
    known = taxonomy.outcome_ids() if taxonomy is not None else set()
    on_disk = _stems(root, "outcome")
    kept_outcomes = [o for o in _unique(outcomes) if o in known and o in on_disk]
    if not kept_outcomes:
        word = outcome_label if outcome_label.isupper() else outcome_label.lower()
        raise FilingError(
            f"It could not be filed: a filed answer must be routed through at least one {word} note, "
            "and none is linked to what is open."
        )
    concept_stems = _stems(root, "concept")
    kept_concepts = [c for c in _unique(concepts) if c in concept_stems]
    provenance = provenance_refs(root, answer_markdown)

    base = slugify(question)
    directory = root / TYPED_DIRS["query"]
    with _LOCK:
        # Case folded, and checked on disk too: on a case-insensitive file
        # system a name differing only in case is the same file.
        taken = {p.name.casefold() for p in directory.glob("*")} if directory.is_dir() else set()
        slug = base
        for n in range(2, MAX_COLLISIONS + 2):
            name = f"{asked.isoformat()}-{slug}.md"
            if name.casefold() not in taken and not (directory / name).exists():
                break
            slug = f"{base}-{n}"
        else:
            raise FilingError("It could not be filed: too many answers already carry this name today.")
        path = directory / f"{asked.isoformat()}-{slug}.md"
        text = _note_text(question=question, answer=answer_markdown, outcomes=kept_outcomes,
                          concepts=kept_concepts, provenance=provenance, asked=asked,
                          resolve=_note_names(root))
        try:
            write_note(path, text, root=root)
        except WriteRefused as error:
            raise FilingError(f"It could not be filed: the vault's validator refused it ({error}).") from error
        try:
            append_log(root, "query", slug,
                       [f"routed via {o}" for o in kept_outcomes] + [f"cited {ref}" for ref in provenance])
        except OSError as error:
            # The note and its log entry go in together or not at all: the
            # note was created a moment ago under a name nothing else held,
            # so taking it back leaves the vault as it was, and a retry files
            # under the same name rather than a `-2` copy.
            path.unlink(missing_ok=True)
            raise FilingError(f"It could not be filed: the log could not be written ({error}).") from error
    return FiledAnswer(path=path, slug=slug)
