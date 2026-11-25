"""Formulas: LaTeX in the text, and whether each one can be trusted.

A formula is canonical as LaTeX between `$` (inline) or `$$` (display), in
raw text, notes, and card fields alike. Three ways one arrives:

- **MathML in an ePub or HTML file.** Converted here. An embedded TeX
  annotation (`<annotation encoding="application/x-tex">`) is taken as it
  is; otherwise pandoc's texmath converts the MathML. A fragment texmath
  cannot parse falls back to its plain text and is marked *unverified*.
- **A PDF text layer.** Formulas survive extraction as mangled text. Lines
  that look like a formula are kept as one, marked unverified, and stay so
  until the same formula is matched to a parsed form from another source.
- **A note or card written by the compiler.** Verified only when it matches
  a verified formula in the passages it was compiled from.

The mark is an HTML comment on the same line, `<!-- unverified -->`, which
Obsidian hides in reading view and lint can grep. `verify()` is the one
place the mark is decided for a note body.
"""

from __future__ import annotations

import hashlib
import html
import re
import warnings
from dataclasses import dataclass
from functools import lru_cache

UNVERIFIED = "<!-- unverified -->"

_DISPLAY = re.compile(r"\$\$(?P<latex>.+?)\$\$", re.DOTALL)
#: pandoc's rule, the same one `apkg.anki_html` applies: the opening `$` is
#: followed by a non-space, the closing `$` is preceded by a non-space and not
#: followed by a digit. Without it "$1,000 and $1,050" is one formula, and on
#: the real 2027 Portfolio Management ePub 197 of 300 finds were prose -- one
#: a 745-character paragraph of exam commentary -- which left the trusted set
#: `verify()` compares against two-thirds junk, 289 entries where 98 are real.
_INLINE = re.compile(
    r"(?<![\\$\w])\$(?!\$)(?=[^\s$])(?P<latex>[^$\n]+?)(?<=[^\s$])(?<!\\)\$(?!\$)(?!\d)"
)
#: The two patterns, public because `apkg.anki_html` has to apply exactly the
#: same rule when it rewrites a field for Anki. They were written out twice and
#: drifted: this module's body excludes `$` and a newline, apkg's was `(.+?)`
#: with DOTALL, so a card saying "a fund holding $1,250 ... a ratio $F = A/L$"
#: was one span from the first dollar to the last and the prose between it
#: vanished into MathJax. One definition, imported, cannot drift again.
DISPLAY_MATH = _DISPLAY
INLINE_MATH = _INLINE

_MARK_AFTER = re.compile(r"\s*" + re.escape(UNVERIFIED))
_TEX_ANNOTATION = re.compile(
    r"<annotation[^>]*encoding=[\"']application/x-tex[\"'][^>]*>(?P<tex>.*?)</annotation>", re.DOTALL | re.IGNORECASE
)
_PANDOC_MATH = re.compile(r"^\\[\(\[](?P<latex>.*)\\[\)\]]$", re.DOTALL)


@dataclass(frozen=True)
class Formula:
    latex: str
    display: bool
    verified: bool
    #: Character offsets of the whole match (delimiters and any mark) in the text.
    start: int
    end: int

    @property
    def key(self) -> str:
        return normalise(self.latex)

    @property
    def keys(self) -> set[str]:
        return keys(self.latex)


#: A sizing command: `\Big(` is a parenthesis drawn larger and nothing else.
_SIZING = re.compile(r"\\(?:big|Big|bigg|Bigg)[lrm]?(?![A-Za-z])")


def _unsized(latex: str) -> str:
    return _SIZING.sub("", latex)


def normalise(latex: str) -> str:
    """Whitespace-insensitive identity of a formula. A sizing command is
    dropped too: it changes how big a bracket is drawn, not what it says."""
    return re.sub(r"\s+", "", _unsized(latex))


#: Prefixed onto a structural key so it can never be confused with a
#: normalised-text one; the two live in the same set.
_STRUCTURE = "sympy:"
#: A LaTeX environment: an aligned block, a matrix, a cases list.
_ENVIRONMENT = re.compile(r"\\begin\s*\{")
#: A named quantity: `\text{tracking error}`, `\mathrm{TE}`, `\operatorname{f}`.
_NAMED = re.compile(r"\\(?:text|textrm|textit|textbf|mathrm|mathbf|mathit|mbox|operatorname)\s*\{(?P<name>[^{}]*)\}")


def _opaque_names(latex: str) -> str:
    """Replace every named quantity with one symbol standing for its name.

    sympy's LaTeX parser does not know `\\text{}`: it reads
    `\\text{tracking error}` as the *product of its letters*, and a product
    commutes, so every anagram of a name parses to the same expression and two
    unrelated formulas would verify each other. Each name is therefore swapped
    for a single symbol derived from the name itself before parsing --
    distinct names stay distinct, the same name spelt `\\text` here and
    `\\mathrm` there still matches, and the structure around them survives.
    """
    return _NAMED.sub(
        lambda m: "N" + hashlib.sha1(" ".join(m["name"].split()).encode()).hexdigest()[:12],
        latex,
    )


def structural_key(latex: str) -> str | None:
    """A formula's identity as an expression, or None if it is not one.

    Comparing the text of two formulas answers "was this string copied", not
    "is this the same formula", and a note written in the wiki's own voice is
    never a copy: `\\dfrac` for `\\frac`, `w^{2}` for `w^2`, a space around a
    minus sign, and the note's formula is marked unverified though it says
    exactly what the source says. Parsing both sides and comparing the parse
    trees answers the question actually being asked. Measured over ten
    source/rewrite pairs, whitespace comparison agreed with a reader on 3,
    pandoc's MathML round-trip on 7, and this on 10.

    Two consequences worth stating. Sympy canonicalises, so `r_p - r_f` and
    `-r_f + r_p` come out equal: for "does the note restate the source" that
    is the right answer, but it does mean a formula is trusted on being the
    same expression, never on being the same string. And anything sympy
    cannot read -- a fragment, an unbalanced brace -- has no structural key at
    all and falls back to the text comparison, so this can only ever trust
    more than the old rule did, never less. Named quantities are dealt with
    before parsing; `_opaque_names` says why they have to be.
    """
    parsed = _parse(latex)
    return None if parsed is None else _STRUCTURE + _srepr(parsed)


def _clear_cache() -> None:
    _parse.cache_clear()


#: The parse is what is cached; clearing a key's cache clears that.
structural_key.cache_clear = _clear_cache  # type: ignore[attr-defined]


def _srepr(expr) -> str:
    from sympy import srepr

    return srepr(expr)


@lru_cache(maxsize=1024)
def _parse(latex: str):
    """The sympy expression a formula parses to, or None; see `structural_key`."""
    if _ENVIRONMENT.search(latex):
        # An aligned block or a matrix is several expressions, and sympy does
        # not know the environment: it reads `\begin{matrix}` as the product
        # of its letters, so every matrix in the book keys alike.
        return None
    try:
        from sympy import Symbol
        from sympy.parsing.latex import parse_latex
    except ImportError:  # sympy or its antlr runtime is not installed
        return None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            # sympy reads `\Big` as a word, so `\Big(` would become a call to
            # a function named Big: the sizing goes first.
            parsed = parse_latex(_opaque_names(_unsized(latex)))
    except Exception:  # every parse failure is a formula with no structure
        return None
    if parsed is None or not parsed.atoms(Symbol):
        # Nothing symbolic came back, so this is a computation rather than a
        # formula -- a line of a worked example. Sympy does the arithmetic
        # while parsing, so two different computations reaching the same value
        # key alike, and `3,323,625 x (1 + 0.037608/2)^11 = 4,079,520` comes
        # back as the single word False, which every wrong sum in the book
        # shares. Only its own text identifies a line like that.
        return None
    return parsed


#: A relation that may link a chain: `a = b = c`, `a < b \leq c`.
_LINK = re.compile(r"\\leq?(?![A-Za-z])|\\geq?(?![A-Za-z])|\\approx(?![A-Za-z])|=|<|>")


def links(latex: str) -> list[str]:
    """The links of a chained relation, each a relation of its own.

    `T = ab - c = (2)(3) - 1 = 5` says three things in a row: T is ab - c,
    ab - c is (2)(3) - 1, and that is 5. A book writes a formula and its
    worked numbers as one chain, so the formula on its own is a claim the
    source made though no passage formula is exactly it. Only a relation at
    the top level cuts: one inside braces or brackets, the `i=1` of a sum's
    limits, belongs to the expression around it. A formula with fewer than
    two relations has no links; it is its own one claim.
    """
    parts: list[str] = []
    relations: list[str] = []
    depth, start, i = 0, 0, 0
    while i < len(latex):
        ch = latex[i]
        if ch == "\\" and latex[i + 1:i + 2] in ("{", "}"):
            i += 2
            continue
        if ch in "{([":
            depth += 1
        elif ch in "})]":
            depth -= 1
        elif depth == 0:
            m = _LINK.match(latex, i)
            if m:
                parts.append(latex[start:i])
                relations.append(m.group())
                start = i = m.end()
                continue
        i += 1
    parts.append(latex[start:])
    if len(relations) < 2 or any(not part.strip() for part in parts):
        return []
    return [f"{parts[n].strip()} {relations[n]} {parts[n + 1].strip()}" for n in range(len(relations))]


def _terms(latex: str) -> set[str]:
    """The structural key of every term inside a formula: each subexpression
    that is not a bare symbol or number, and never a relation. `source_keys`
    says why a term is vouched for and a relation is not."""
    parsed = _parse(latex)
    if parsed is None:
        return set()
    from sympy import Number, Symbol
    from sympy.core.relational import Relational

    found: set[str] = set()
    stack = [parsed]
    while stack:
        expr = stack.pop()
        stack.extend(arg for arg in getattr(expr, "args", ()) if hasattr(arg, "args"))
        if isinstance(expr, (Relational, Symbol, Number)) or not getattr(expr, "free_symbols", None):
            continue
        found.add(_STRUCTURE + _srepr(expr))
    return found


def source_keys(latex: str) -> set[str]:
    """Everything a trusted source formula vouches for, as keys.

    Its own `keys`; those of each link when it is a chain (`links`); and the
    structure of every term inside it. A note explaining a formula names its
    pieces -- the rate per period `r/m` inside a discount factor -- and the
    source wrote that expression, so a note writing it has said nothing the
    source did not. A term asserts nothing. A relation does, so a relation is
    never taken from inside a formula, only from a link the source wrote out:
    `V = c/d + e` does not vouch for `V = c/d`.
    """
    found = keys(latex) | _terms(latex)
    for link in links(latex):
        found |= keys(link) | _terms(link)
    return found


def keys(latex: str) -> set[str]:
    """Every identity a formula may be matched by: its text, and its
    structure when sympy can read it. Both sides of a comparison are keyed
    this way, so a match on either one is a match."""
    found = {normalise(latex)}
    structural = structural_key(latex)
    if structural is not None:
        found.add(structural)
    return found


#: A relation: the thing that turns quantities into a claim about them.
_RELATION = re.compile(
    r"=|<|>|\\leq|\\geq|\\le\b|\\ge\b|\\neq|\\approx|\\equiv|\\propto|\\sim\b"
    r"|\\to\b|\\rightarrow|\\Rightarrow|\\implies"
)
#: Structure a name does not have: a quotient, a root, an operator with limits.
_COMPOSED = re.compile(r"\\d?frac|\\tfrac|\\over\b|\\sum|\\prod|\\int|\\sqrt|\\lim|/")
#: A sub- or superscript, which belongs to the name it hangs off.
_SCRIPT = re.compile(r"[_^]\s*(?:\{[^{}]*\}|\\[A-Za-z]+|[A-Za-z0-9*'])")
#: Adding two named quantities together still names one.
_ADDITIVE = re.compile(r"[+-]|\\times|\\cdot|\\pm")
#: How many of those a name may have before it is doing arithmetic.
_TERM_OPERATORS = 2


def is_term(latex: str) -> bool:
    """Does this name a quantity rather than assert something about one?

    A note explaining a formula names its parts in the sentence after it --
    "$w^*$ is the optimal weight", "where $X - M$ is the trade balance and
    $\\text{GDP}_t$ the level of output" -- and a name is not a claim that can
    be got wrong. Marking those unverified says "this equation may be
    corrupted" about the letter lambda. On the first five real modules 52
    marks were raised and around twenty were names of this kind; noise at that
    ratio is what stops a mark being read at all.

    A relation is what makes a claim, so anything carrying one is checked. So
    is anything with the structure a name does not have -- a quotient, a root,
    a sum over an index -- because `\\frac{E(R_P) - R_L}{\\sigma_P}` is the
    safety-first ratio being asserted, not a term being named, even with no
    equals sign in it. What is left is a name, a function of names, or a
    couple of them added together.

    The cost, stated plainly: a note that writes `$\\sigma$` where the source
    wrote `$\\rho$`, or `$X + M$` for `$X - M$`, is not caught. A misnamed
    term is a smaller harm than a mark nobody reads.
    """
    stripped = _opaque_names(latex)
    previous = None
    while previous != stripped:  # `_{R_{A}}` needs more than one pass
        previous = stripped
        stripped = _SCRIPT.sub("", stripped)
    if _RELATION.search(stripped) or _COMPOSED.search(stripped):
        return False
    return len(_ADDITIVE.findall(stripped)) <= _TERM_OPERATORS


def find(text: str) -> list[Formula]:
    """Every formula in a text, display ones first, with its verified flag."""
    found: list[Formula] = []
    taken: list[tuple[int, int]] = []
    for pattern, display in ((_DISPLAY, True), (_INLINE, False)):
        for m in pattern.finditer(text):
            if any(s <= m.start() < e for s, e in taken):
                continue
            end = m.end()
            mark = _MARK_AFTER.match(text, end)
            if mark:
                end = mark.end()
            taken.append((m.start(), end))
            found.append(Formula(m["latex"].strip(), display, mark is None, m.start(), end))
    return sorted(found, key=lambda f: f.start)


def render_delimited(latex: str, display: bool, verified: bool) -> str:
    body = f"$$ {latex.strip()} $$" if display else f"${latex.strip()}$"
    return body if verified else f"{body} {UNVERIFIED}"


def verify(body: str, trusted: set[str]) -> str:
    """Mark every formula in a body that does not match a trusted one, and
    unmark every one that does. `trusted` holds the `source_keys()` of every
    verified formula in the passages the note was compiled from, so a note's
    formula is trusted when it matches one of them, or a term or a link of
    one, by text or by structure; a chain in the note is trusted when every
    link is. A name is never marked; see `is_term` for why."""
    out: list[str] = []
    cursor = 0
    for formula in find(body):
        out.append(body[cursor:formula.start])
        chain = links(formula.latex)
        trustworthy = (
            is_term(formula.latex)
            or bool(formula.keys & trusted)
            or (bool(chain) and all(keys(link) & trusted for link in chain))
        )
        out.append(render_delimited(formula.latex, formula.display, trustworthy))
        cursor = formula.end
    out.append(body[cursor:])
    return "".join(out)


# -- MathML -------------------------------------------------------------------------

def mathml_to_latex(fragment: str, *, plain_text: str) -> tuple[str, bool]:
    """LaTeX for one `<math>` element and whether it is trusted.

    An embedded TeX annotation wins. Otherwise pandoc converts the fragment;
    when it returns no math (texmath could not parse it) the plain text of
    the element is kept and the result is unverified.
    """
    annotation = _TEX_ANNOTATION.search(fragment)
    if annotation:
        tex = " ".join(html.unescape(annotation["tex"]).split())
        if tex:
            return tex, True
    try:
        import pypandoc

        converted = pypandoc.convert_text(fragment, "latex", format="html").strip()
    except Exception:
        return " ".join(plain_text.split()), False
    match = _PANDOC_MATH.match(converted)
    if not match or not match["latex"].strip():
        return " ".join(plain_text.split()), False
    return " ".join(match["latex"].split()), True


# -- PDF text layer -------------------------------------------------------------------

_FORMULA_HINT = re.compile(r"[_^\\∑∏√±×÷≈≤≥≠∫]|[α-ωΑ-Ω]|\b[A-Za-z]{1,2}\s*=\s*[-(\d\\A-Za-z]")
_PROSE_HINT = re.compile(r"[.;:!?]\s+[A-Za-z]|\b(?:the|is|are|of|and)\b", re.IGNORECASE)


def looks_like_formula(line: str) -> bool:
    """A line of PDF text that is probably a formula rather than prose: short,
    carrying `=`, with a symbol prose does not use."""
    stripped = line.strip()
    if "=" not in stripped or len(stripped) > 100 or stripped.startswith(("|", "#", "!", "$")):
        return False
    return bool(_FORMULA_HINT.search(stripped)) and not _PROSE_HINT.search(stripped)


def mark_pdf_formulas(page_text: str) -> str:
    """Wrap formula-looking lines as unverified LaTeX so they survive as
    formulas rather than dissolve into prose."""
    out: list[str] = []
    for line in page_text.splitlines():
        if looks_like_formula(line):
            out.append(render_delimited(line.strip(), True, False))
        else:
            out.append(line)
    return "\n".join(out)
