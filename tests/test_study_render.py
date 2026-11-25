"""Note markdown to safe HTML for the study app's Library.

The renderer is pure: text in, HTML out, with wikilinks resolved through a
function the caller supplies. Every test here runs without a server.
"""

import shutil
from pathlib import Path

import pytest

from textbook.index import write_index
from textbook.notes import parse_note
from textbook.study.render import backlinks, render_cloze, render_markdown, render_note
from textbook.taxonomy import read_taxonomy

FIXTURE = Path(__file__).parent / "fixtures" / "vault"

KNOWN = {"L3-NAV-01a", "L3-NAV-01b", "L3-NAV-01c", "L3-NAV-01", "Tidal stream"}


def resolve(target: str) -> str | None:
    return f"/note/{target}" if target in KNOWN else None


@pytest.fixture
def vault(tmp_path):
    root = tmp_path / "vault"
    shutil.copytree(FIXTURE, root)
    return root


# --- wikilinks ---------------------------------------------------------------


def test_wikilink_resolves_and_keeps_its_label():
    html = render_markdown("See [[Tidal stream]] and [[L3-NAV-01b|the arithmetic]].", resolve=resolve)
    assert '<a class="wikilink" href="/note/Tidal stream" data-stem="Tidal stream">Tidal stream</a>' in html
    assert '<a class="wikilink" href="/note/L3-NAV-01b" data-stem="L3-NAV-01b">the arithmetic</a>' in html


def test_missing_wikilink_is_marked_not_linked():
    html = render_markdown("A link to [[Nowhere at all|somewhere]].", resolve=resolve)
    assert '<span class="wikilink missing">somewhere</span>' in html
    assert "<a" not in html


def test_wikilink_is_not_parsed_inside_code_or_maths():
    html = render_markdown("`[[Tidal stream]]` and $[[x]]$", resolve=resolve)
    assert "wikilink" not in html


# --- maths -------------------------------------------------------------------


def test_inline_and_display_math_survive_untouched():
    html = render_markdown(
        "Ratio $\\frac{a}{b}$ and $x_1 * y_2 * z_3$ here.\n\n$$\nv_{\\text{g}} = a_b * c_d\n$$\n",
        resolve=resolve,
    )
    assert '<span class="math inline">\\frac{a}{b}</span>' in html
    assert '<span class="math inline">x_1 * y_2 * z_3</span>' in html
    assert '<div class="math block">' in html
    assert "v_{\\text{g}} = a_b * c_d" in html
    assert "<em>" not in html and "<strong>" not in html


def test_math_is_html_escaped():
    html = render_markdown("$a < b$", resolve=resolve)
    assert '<span class="math inline">a &lt; b</span>' in html


def test_unverified_mark_becomes_a_class_and_no_comment_leaks():
    text = (
        "The GP earns $\\max[0,\\; p(r - r_h)] = 2.0\\%$ <!-- unverified -->, and so on.\n\n"
        "$$ r_{GP} = \\max[0,\\; p(r - r_h)] $$ <!-- unverified -->\n\n"
        "A trusted one: $t = d / v$.\n\n"
        "<!-- a note to self -->\n"
    )
    html = render_markdown(text, resolve=resolve)
    assert "<!--" not in html and "&lt;!--" not in html and "unverified -->" not in html
    assert '<span class="math inline unverified">\\max[0,\\; p(r - r_h)] = 2.0\\%</span>' in html
    assert '<div class="math block unverified">' in html
    assert "r_{GP} = \\max[0,\\; p(r - r_h)]" in html
    assert '<span class="math inline">t = d / v</span>' in html
    assert "a note to self" not in html


def test_unverified_mark_after_a_display_formula_over_several_lines():
    html = render_markdown("$$ a_1 =\n  b_2 * c_3 $$ <!-- unverified -->\n\nAfter.\n", resolve=resolve)
    assert '<div class="math block unverified">a_1 =\nb_2 * c_3</div>' in html
    assert "<p>After.</p>" in html and "$" not in html


def test_a_comment_swallowed_by_a_stray_dollar_does_not_leak():
    html = render_markdown("Costs $1.00 at $t=5$ <!-- unverified --> then $x$.", resolve=resolve)
    assert "<!--" not in html and "&lt;!--" not in html


# --- safety ------------------------------------------------------------------


def test_raw_html_is_escaped():
    html = render_markdown("Hello <script>alert(1)</script>\n\n<div onclick=x>hi</div>\n", resolve=resolve)
    assert "<script>" not in html and "<div onclick" not in html
    assert "&lt;script&gt;" in html


# --- images ------------------------------------------------------------------


def test_exhibit_image_is_served_from_vault_raw():
    html = render_markdown("![Exhibit 5: phases](raw/src/doc-exhibits/exh5.png)", resolve=resolve)
    assert 'src="/vault/raw/src/doc-exhibits/exh5.png"' in html
    assert 'alt="Exhibit 5: phases"' in html
    # notes link exhibits relative to their own folder
    html = render_markdown("![Exhibit 5](../raw/src/doc-exhibits/exh5.png)", resolve=resolve)
    assert 'src="/vault/raw/src/doc-exhibits/exh5.png"' in html


@pytest.mark.parametrize(
    "src",
    ["../anki/chart.png", "https://example.com/x.png", "raw/../_meta/reviews.jsonl", "/etc/passwd.png"],
)
def test_image_outside_raw_is_dropped_to_its_caption(src):
    html = render_markdown(f"![A chart of rates]({src})", resolve=resolve)
    assert "<img" not in html
    assert "A chart of rates" in html


# --- cloze -------------------------------------------------------------------


def test_cloze_blank_and_revealed():
    blank = render_cloze("Speed over ground is {{c1::boat speed minus stream}}.", reveal=False, resolve=resolve)
    assert '<span class="cloze blank">[…]</span>' in blank
    assert "boat speed minus stream" not in blank
    shown = render_cloze("Speed over ground is {{c1::boat speed minus stream}}.", reveal=True, resolve=resolve)
    assert '<mark class="cloze">boat speed minus stream</mark>' in shown
    braces = render_cloze("Ratio {{c1::$\\frac{a}{b}$}} here.", reveal=True, resolve=resolve)
    assert '<mark class="cloze"><span class="math inline">\\frac{a}{b}</span></mark>' in braces
    hinted = render_cloze("A {{c1::foul stream::which way?}} costs more.", reveal=True, resolve=resolve)
    assert '<mark class="cloze">foul stream</mark>' in hinted and "which way" not in hinted
    # outside a cloze card, the braces are just text
    assert "{{c1::x}}" in render_markdown("{{c1::x}}", resolve=resolve)


# --- tables ------------------------------------------------------------------


def test_table_renders():
    html = render_markdown("| Assets | 2017 |\n|---|---|\n| Goodwill | 21,274 |\n", resolve=resolve)
    assert "<table>" in html
    assert "<th>Assets</th>" in html
    assert "<td>21,274</td>" in html


# --- whole notes -------------------------------------------------------------


def test_render_note_skips_cards_and_navigation_and_reads_the_footer(vault):
    write_index(vault, read_taxonomy(vault))
    note = parse_note((vault / "outcomes" / "L3-NAV-01b.md").read_text(encoding="utf-8"))
    rendered = render_note(note, resolve=resolve)
    titles = [s.title for s in rendered.sections]
    assert titles == ["In plain words", "Key points", "Formulas", "Worked example", "Links"]
    assert [s.slug for s in rendered.sections] == [
        "in-plain-words", "key-points", "formulas", "worked-example", "links",
    ]
    assert rendered.previous == "L3-NAV-01a"
    assert rendered.next == "L3-NAV-01c"
    assert rendered.up == "L3-NAV-01"
    assert not any("tag:L3-NAV-01b" in s.html or "INPUT[" in s.html for s in rendered.sections)


def test_render_note_links_and_intro(vault):
    note = parse_note((vault / "outcomes" / "L3-NAV-01a.md").read_text(encoding="utf-8"))
    rendered = render_note(note, resolve=resolve)
    assert rendered.links == ["Tidal stream", "L3-NAV-01b"]
    text = (vault / "concepts" / "Tidal stream.md").read_text(encoding="utf-8")
    text = text.replace("## Level 1", "A word before the first heading.\n\n## Level 1", 1)
    concept = render_note(parse_note(text), resolve=resolve)
    assert concept.sections[0].slug == "intro" and concept.sections[0].title == ""
    assert concept.previous is None and concept.next is None and concept.up is None


def test_slugs_are_unique():
    from textbook.notes import Note

    note = Note(type="query", meta=None, body="## Notes\n\none\n\n## Notes\n\ntwo\n")  # type: ignore[arg-type]
    rendered = render_note(note, resolve=resolve)
    assert [s.slug for s in rendered.sections] == ["notes", "notes-2"]


def test_backlinks_exclude_the_footer(vault):
    links = backlinks(vault)
    assert links["L3-NAV-01a"] == ["2026-09-11-foul-tide-or-headwind", "Tidal stream"]
    assert links["L3-NAV-01b"] == ["L3-NAV-01a"]
    assert "L3-NAV-01c" not in links
    assert links["Tidal stream"] == ["L3-NAV-01", "L3-NAV-01a"]


def test_a_figure_the_owner_drew_is_served_from_vault_figures():
    html = render_markdown("![Exhibit charts](../figures/chart.png)", resolve=resolve)
    assert '<img src="/vault/figures/chart.png"' in html
