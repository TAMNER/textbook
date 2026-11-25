"""Note markdown to safe HTML, for reading in the study app.

A note is markdown written by a model and by the owner, so the renderer
trusts none of it: raw HTML is escaped, never passed through, and an image
is shown only when it points into `raw/`, served through the app's one
read-only route for it. Maths is left as TeX for KaTeX to draw in the
browser; the renderer's only job there is to keep markdown's emphasis rules
away from the underscores and asterisks a formula is full of.

Wikilinks are resolved through a function the caller supplies, so this
module never decides which notes exist or what their URLs are. A link to a
note that does not exist renders as marked text, not as a link to nowhere.

The generated Navigation footer and the Cards section are not reading
matter: the app draws the footer as its own controls and shows cards in
Practice. `render_note` leaves both out and reads the footer's three stems.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from urllib.parse import unquote

import frontmatter
from markdown_it import MarkdownIt
from markdown_it.common.utils import escapeHtml
from markdown_it.rules_block import StateBlock
from markdown_it.rules_inline import StateInline
from mdit_py_plugins.dollarmath import dollarmath_plugin

from textbook.layout import PROSE_FILES, TYPED_DIRS
from textbook.navigation import SECTION as NAVIGATION, drop_footer
from textbook.notes import Note, split_sections
from textbook.write import split_frontmatter

#: A wikilink target (a note's filename stem or one of its aliases) → the
#: URL that note is read at, or None when there is no such note.
Resolver = Callable[[str], str | None]

#: Sections that are not read as prose: cards are practised, the footer is
#: drawn by the page itself.
SKIPPED_SECTIONS = ("Cards", NAVIGATION)

UNVERIFIED = "unverified"

_WIKILINK = re.compile(r"\[\[([^\[\]\n]+?)\]\]")
_CLOZE_OPEN = re.compile(r"\{\{c\d+::")
_COMMENT = re.compile(r"<!--(.*?)-->", re.DOTALL)
#: A display formula on one line with marks after it: `$$ x $$ <!-- unverified -->`.
#: dollarmath only takes `$$…$$` as a block when nothing follows it.
_DISPLAY_LINE = re.compile(r"^\$\$(?P<tex>.+?)\$\$\s*(?P<marks>(?:<!--.*?-->\s*)+)$")
#: The last line of the same thing written over several lines.
_DISPLAY_CLOSE = re.compile(r"^(?P<tex>(?:(?!\$\$).)*)\$\$\s*(?P<marks>(?:<!--.*?-->\s*)+)$")

_PREVIOUS = re.compile(r"^- ← Previous: \[\[([^\[\]|#]+)", re.MULTILINE)
_UP = re.compile(r"^- ↑ [^:\n]*: \[\[([^\[\]|#]+)", re.MULTILINE)
_NEXT = re.compile(r"^- → Next: \[\[([^\[\]|#]+)", re.MULTILINE)


@dataclass
class RenderedSection:
    slug: str
    title: str
    html: str


@dataclass
class RenderedNote:
    sections: list[RenderedSection]
    #: Stems (or aliases, as written) the rendered body links to, first
    #: appearance first.
    links: list[str] = field(default_factory=list)
    previous: str | None = None
    next: str | None = None
    up: str | None = None


# --- inline rules ----------------------------------------------------------------


def _split_wikilink(inner: str) -> tuple[str, str, str | None]:
    """(target, label, heading) of the text between `[[` and `]]`."""
    target_part, _, label = inner.partition("|")
    target, _, heading = target_part.partition("#")
    target = target.strip()
    return target, (label.strip() or target_part.strip()), (heading.strip() or None)


def _wikilink_rule(state: StateInline, silent: bool) -> bool:
    match = _WIKILINK.match(state.src, state.pos)
    if not match or match.end() > state.posMax:
        return False
    target, label, heading = _split_wikilink(match[1])
    if not target:
        return False
    if not silent:
        token = state.push("wikilink", "", 0)
        token.meta = {"target": target, "label": label, "heading": heading}
        state.env.setdefault("wikilinks", []).append(target)
    state.pos = match.end()
    return True


def _comment_rule(state: StateInline, silent: bool) -> bool:
    """An HTML comment produces no output. One that says `unverified` marks
    the formula just before it."""
    if not state.src.startswith("<!--", state.pos):
        return False
    end = state.src.find("-->", state.pos + 4, state.posMax)
    if end < 0:
        return False
    if not silent and UNVERIFIED in state.src[state.pos + 4 : end]:
        last = state.tokens[-1] if state.tokens else None
        if last is not None and last.type.startswith("math_inline") and not state.pending.strip():
            last.meta = {**(last.meta or {}), UNVERIFIED: True}
    state.pos = end + 3
    return True


def _cloze_rule(state: StateInline, silent: bool) -> bool:
    """`{{c1::answer}}` or `{{c1::answer::hint}}`, only when rendering a cloze.
    Braces inside the answer (TeX) nest; the closing `}}` is the first at
    depth zero."""
    if not state.env.get("cloze"):
        return False
    match = _CLOZE_OPEN.match(state.src, state.pos)
    if not match:
        return False
    depth, i, end, answer_end = 0, match.end(), None, None
    src, limit = state.src, state.posMax
    while i < limit:
        char = src[i]
        if char == "\\":
            i += 2
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            if depth == 0:
                if src.startswith("}}", i):
                    end = i
                    break
                return False
            depth -= 1
        elif depth == 0 and answer_end is None and src.startswith("::", i):
            answer_end = i
        i += 1
    if end is None or end + 2 > limit:
        return False
    if not silent:
        if state.env.get("reveal"):
            state.push("cloze_open", "mark", 1)
            old_max = state.posMax
            state.pos, state.posMax = match.end(), answer_end if answer_end is not None else end
            state.md.inline.tokenize(state)
            state.posMax = old_max
            state.push("cloze_close", "mark", -1)
        else:
            state.push("cloze_blank", "", 0)
    state.pos = end + 2
    return True


# --- block rules -----------------------------------------------------------------


def _line(state: StateBlock, line: int) -> str:
    return state.src[state.bMarks[line] + state.tShift[line] : state.eMarks[line]]


def _comment_block_rule(state: StateBlock, start: int, end: int, silent: bool) -> bool:
    """Lines that hold only an HTML comment produce nothing at all."""
    if state.sCount[start] - state.blkIndent >= 4:
        return False
    first = _line(state, start)
    if not first.startswith("<!--"):
        return False
    text, line = first, start
    while "-->" not in text[4:]:
        line += 1
        if line >= end:
            return False
        text += "\n" + _line(state, line)
    if text[text.find("-->", 4) + 3 :].strip():
        return False  # something follows the comment: let the paragraph have it
    state.line = line + 1
    return True


def _display_marked_rule(state: StateBlock, start: int, end: int, silent: bool) -> bool:
    """A display formula with comments after its closing `$$`, on one line
    or several. dollarmath takes `$$…$$` as a block only when nothing
    follows the closing delimiter, so without this the mark would turn the
    formula into a paragraph of stray dollars."""
    if state.sCount[start] - state.blkIndent >= 4:
        return False
    first = _line(state, start).rstrip()
    if not first.startswith("$$"):
        return False
    match = _DISPLAY_LINE.match(first)
    last = start
    if match is None:
        if "$$" in first[2:]:
            return False
        lines = [first[2:]]
        for line in range(start + 1, end):
            text = _line(state, line).rstrip()
            if "$$" in text:
                match = _DISPLAY_CLOSE.match(text)
                if match is None:
                    return False
                lines.append(match["tex"])
                last = line
                break
            lines.append(text)
        if match is None:
            return False
        tex = "\n".join(lines)
    else:
        tex = match["tex"]
    if not silent:
        token = state.push("math_block", "math", 0)
        token.block = True
        token.content = tex
        token.map = [start, last + 1]
        token.markup = "$$"
        if UNVERIFIED in " ".join(_COMMENT.findall(match["marks"])):
            token.meta = {UNVERIFIED: True}
    state.line = last + 1
    return True


# --- renderers -------------------------------------------------------------------


def _math_html(tag: str, kind: str, token) -> str:
    classes = f"math {kind}" + (f" {UNVERIFIED}" if (token.meta or {}).get(UNVERIFIED) else "")
    # A comment is never TeX; one inside the delimiters means a stray `$`
    # in the note swallowed it, and it must not leak either way.
    tex = _COMMENT.sub("", token.content).strip()
    return f'<{tag} class="{classes}">{escapeHtml(tex)}</{tag}>'


def _render_math_inline(self, tokens, idx, options, env) -> str:
    return _math_html("span", "inline", tokens[idx])


def _render_math_inline_double(self, tokens, idx, options, env) -> str:
    # display maths written inside a paragraph: a div cannot sit in a <p>
    return _math_html("span", "block", tokens[idx])


def _render_math_block(self, tokens, idx, options, env) -> str:
    return _math_html("div", "block", tokens[idx]) + "\n"


def _slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "section"


def _render_wikilink(self, tokens, idx, options, env) -> str:
    meta = tokens[idx].meta
    label = escapeHtml(meta["label"])
    resolve = env.get("resolve")
    url = resolve(meta["target"]) if resolve else None
    if url is None:
        return f'<span class="wikilink missing">{label}</span>'
    if meta["heading"]:
        url = f"{url}#{_slugify(meta['heading'])}"
    return (
        f'<a class="wikilink" href="{escapeHtml(url)}" '
        f'data-stem="{escapeHtml(meta["target"])}">{label}</a>'
    )


def _vault_image_src(src: str) -> str | None:
    """`/vault/raw/…` for an image under `raw/`, else None. Notes write the
    path relative to their own folder (`../raw/…`) or to the vault (`raw/…`)."""
    if "\\" in src or "?" in src or "#" in src:
        return None
    path = src
    while path.startswith(("./", "../")):
        path = path[2:] if path.startswith("./") else path[3:]
    parts = unquote(path).split("/")
    # `raw/` holds exhibits lifted from the sources, `figures/` the charts
    # the owner has drawn under them; the app serves images from those two.
    if len(parts) < 2 or parts[0] not in ("raw", "figures") or any(p in ("", ".", "..") for p in parts):
        return None
    return "/vault/" + path


def _render_image(self, tokens, idx, options, env) -> str:
    token = tokens[idx]
    alt = self.renderInlineAsText(token.children or [], options, env)
    src = _vault_image_src(str(token.attrGet("src") or ""))
    if src is None:
        return escapeHtml(alt)
    return f'<img src="{escapeHtml(src)}" alt="{escapeHtml(alt)}" loading="lazy">'


def _render_cloze_open(self, tokens, idx, options, env) -> str:
    return '<mark class="cloze">'


def _render_cloze_close(self, tokens, idx, options, env) -> str:
    return "</mark>"


def _render_cloze_blank(self, tokens, idx, options, env) -> str:
    return '<span class="cloze blank">[…]</span>'


def _build() -> MarkdownIt:
    md = MarkdownIt("commonmark", {"html": False}).enable("table")
    dollarmath_plugin(md, double_inline=True, allow_labels=False)
    md.block.ruler.before("math_block", "math_display_marked", _display_marked_rule)
    md.block.ruler.before("html_block", "comment_block", _comment_block_rule)
    md.inline.ruler.before("link", "wikilink", _wikilink_rule)
    md.inline.ruler.before("autolink", "comment", _comment_rule)
    md.inline.ruler.before("link", "cloze", _cloze_rule)
    md.add_render_rule("math_inline", _render_math_inline)
    md.add_render_rule("math_inline_double", _render_math_inline_double)
    md.add_render_rule("math_block", _render_math_block)
    md.add_render_rule("wikilink", _render_wikilink)
    md.add_render_rule("image", _render_image)
    md.add_render_rule("cloze_open", _render_cloze_open)
    md.add_render_rule("cloze_close", _render_cloze_close)
    md.add_render_rule("cloze_blank", _render_cloze_blank)
    return md


_MD = _build()


# --- public ----------------------------------------------------------------------


def render_markdown(text: str, *, resolve: Resolver) -> str:
    """Markdown to safe HTML: CommonMark plus tables and dollar maths, raw
    HTML escaped, comments dropped, wikilinks resolved through `resolve`."""
    return _MD.render(text, {"resolve": resolve})


def render_cloze(text: str, *, reveal: bool, resolve: Resolver) -> str:
    """A cloze card's text with each deletion blanked, or shown marked."""
    return _MD.render(text, {"resolve": resolve, "cloze": True, "reveal": reveal})


def _footer_stem(pattern: re.Pattern[str], body: str) -> str | None:
    match = pattern.search(body)
    return match[1].strip() if match else None


def render_note(note: Note, *, resolve: Resolver) -> RenderedNote:
    """Every H2 section but Cards and Navigation, in order, with text before
    the first heading as an untitled `intro` section; and the footer's
    previous, next and up stems."""
    preamble, sections = split_sections(note.body)
    env: dict = {"resolve": resolve}
    rendered: list[RenderedSection] = []
    used: set[str] = set()

    def add(slug_base: str, title: str, body: str) -> None:
        slug, n = slug_base, 1
        while slug in used:
            n += 1
            slug = f"{slug_base}-{n}"
        used.add(slug)
        rendered.append(RenderedSection(slug, title, _MD.render(body, env)))

    if preamble.strip():
        add("intro", "", preamble)
    footer = ""
    for section in sections:
        if section.title == NAVIGATION:
            footer = section.body
        if section.title in SKIPPED_SECTIONS:
            continue
        add(_slugify(section.title), section.title, section.body)

    links = list(dict.fromkeys(env.get("wikilinks", [])))
    return RenderedNote(
        sections=rendered,
        links=links,
        previous=_footer_stem(_PREVIOUS, footer),
        next=_footer_stem(_NEXT, footer),
        up=_footer_stem(_UP, footer),
    )


def _aliases(head: str) -> list[str]:
    if not head:
        return []
    try:
        values = frontmatter.loads(head).metadata.get("aliases") or []
    except Exception:  # a note lint would refuse; it simply has no aliases here
        return []
    return [str(v) for v in values] if isinstance(values, list) else []


def backlinks(root: Path) -> dict[str, list[str]]:
    """Stem → sorted stems of the notes whose body links to it. The
    generated Navigation footer is left out: it is a reading order, not a
    relation. Links are matched to notes by filename stem, then by alias,
    then either ignoring case; a link to no note is not counted."""
    targets: dict[str, list[str]] = {}
    names: dict[str, str] = {}
    aliases: dict[str, str] = {}
    for directory in TYPED_DIRS.values():
        base = root / directory
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.md")):
            if path.name in PROSE_FILES:
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except OSError:
                continue
            head, body = split_frontmatter(text)
            env: dict = {}
            _MD.parse(drop_footer(body), env)
            targets[path.stem] = env.get("wikilinks", [])
            names[path.stem] = path.stem
            for alias in _aliases(head):
                aliases.setdefault(alias, path.stem)
    folded = {k.casefold(): v for k, v in {**aliases, **names}.items()}

    def stem_of(target: str) -> str | None:
        return names.get(target) or aliases.get(target) or folded.get(target.casefold())

    result: dict[str, set[str]] = {}
    for source, linked in targets.items():
        for target in linked:
            stem = stem_of(target)
            if stem is not None and stem != source:
                result.setdefault(stem, set()).add(source)
    return {stem: sorted(sources) for stem, sources in sorted(result.items())}
