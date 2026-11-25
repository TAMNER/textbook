"""Formulas: MathML to LaTeX, PDF text-layer marking, and verification.

The arithmetic reading exists in three formats: HTML/ePub with MathML (three
formulas that parse, one deliberately broken), Markdown with the same
LaTeX, and a PDF whose text layer has lost the delimiters.
"""

from pathlib import Path

import pytest

from textbook.extract import extract
from textbook.formulas import (
    UNVERIFIED,
    find,
    is_term,
    keys,
    looks_like_formula,
    mark_pdf_formulas,
    mathml_to_latex,
    normalise,
    source_keys,
    structural_key,
    verify,
)


def trusted_keys(*latex: str) -> set[str]:
    """The trusted set as compile builds it: every key of every source formula."""
    return {k for one in latex for k in source_keys(one)}

READINGS = Path(__file__).parent / "fixtures" / "readings"

WEIGHT = r"w_{i} = \frac{V_{i}}{\sum\limits_{j}V_{j}}"
DRIFT = r"w_{g}' = \frac{w_{g}(1 + r)}{1 + w_{g} r}"
FEE = "F = ncm"


def test_mathml_with_a_tex_annotation_is_taken_verbatim():
    fragment = '<math><semantics><mrow><mi>x</mi></mrow><annotation encoding="application/x-tex">\\sigma_p^2 = \\sum w_i^2</annotation></semantics></math>'
    assert mathml_to_latex(fragment, plain_text="x") == ("\\sigma_p^2 = \\sum w_i^2", True)


def test_a_tex_annotation_is_unescaped():
    # The annotation is markup text, so a `<` or an alignment `&` in it is
    # written as an entity; the LaTeX is what the entity stands for.
    fragment = '<math><semantics><annotation encoding="application/x-tex">\\begin{aligned} a &amp;= b \\\\ E &lt; 0 \\end{aligned}</annotation></semantics></math>'
    assert mathml_to_latex(fragment, plain_text="") == ("\\begin{aligned} a &= b \\\\ E < 0 \\end{aligned}", True)


def test_plain_mathml_is_converted_by_pandoc():
    fragment = '<math xmlns="http://www.w3.org/1998/Math/MathML"><mfrac><mi>a</mi><mi>b</mi></mfrac></math>'
    assert mathml_to_latex(fragment, plain_text="a b") == (r"\frac{a}{b}", True)


def test_a_fragment_that_does_not_parse_falls_back_to_text_unverified():
    fragment = '<math xmlns="http://www.w3.org/1998/Math/MathML"><mfrac><mi>d</mi></mfrac></math>'
    assert mathml_to_latex(fragment, plain_text="d") == ("d", False)


@pytest.mark.parametrize("name", ["jars-arithmetic.html", "jars-arithmetic.epub"])
def test_the_three_fixture_formulas_round_trip_and_the_fourth_is_flagged(name):
    text = extract(READINGS / name).text
    formulas = find(text)
    verified = [f.latex for f in formulas if f.verified and f.display]
    assert verified == [WEIGHT, DRIFT]
    assert FEE in [f.latex for f in formulas if f.verified and not f.display]
    flagged = [f for f in formulas if not f.verified]
    assert [f.latex for f in flagged] == ["d"]
    assert f"$d$ {UNVERIFIED}" in text


def test_markdown_twin_carries_the_same_formulas_verified():
    formulas = find(extract(READINGS / "jars-arithmetic.md").text)
    assert {f.key for f in formulas if f.display} == {normalise(WEIGHT), normalise(DRIFT)}
    assert all(f.verified for f in formulas)


def test_pdf_text_layer_formulas_are_kept_as_unverified_latex():
    text = extract(READINGS / "jars-arithmetic.pdf").text
    flagged = [f for f in find(text) if not f.verified]
    assert {f.key for f in flagged} >= {normalise(WEIGHT), normalise(DRIFT)}
    assert all(not f.verified for f in find(text)), "nothing from a PDF is trusted on its own"


@pytest.mark.parametrize(
    "line, expected",
    [
        (r"w_{i} = \frac{V_{i}}{\sum_{j} V_{j}}", True),
        ("F = n c m", True),
        ("The total is now 11,400 and the weight is about 26 percent.", False),
        ("Rebalance whenever a share moves; the rule is = simple.", False),
        ("| Rule = x |", False),
    ],
)
def test_formula_heuristic(line, expected):
    assert looks_like_formula(line) is expected


def test_mark_pdf_formulas_wraps_only_formula_lines():
    marked = mark_pdf_formulas("Prose first.\nF = n c m\nMore prose.")
    assert marked == f"Prose first.\n$$ F = n c m $$ {UNVERIFIED}\nMore prose."


def test_verify_marks_unmatched_formulas_and_clears_matched_ones():
    body = f"## Formulas\n\n$$ F = n c m $$ {UNVERIFIED}\n\nand $x = 1$ and $$ y = 2 $$\n"
    out = verify(body, {normalise("F=ncm"), normalise("y = 2")})
    assert out == f"## Formulas\n\n$$ F = n c m $$\n\nand $x = 1$ {UNVERIFIED} and $$ y = 2 $$\n"
    assert verify(out, set()).count(UNVERIFIED) == 3

@pytest.mark.parametrize(
    "text, expected",
    [
        # Two currency amounts on one line are prose, not one formula. This is
        # what `apkg.anki_html` already knew and `find()` did not.
        ("The fee was $1,000 and the cap $1,050 that year.", []),
        (r"Costs $500 while $\frac{a}{b}$ holds.", [r"\frac{a}{b}"]),
        ("The ratio is $w_i = V_i / V$ overall.", ["w_i = V_i / V"]),
        # A space just inside either delimiter is pandoc's tell for prose.
        ("Pay $ 20 $ now.", []),
        ("A $5 note and a $10 note.", []),
        # The closing delimiter may not be followed by a digit.
        ("$x = 1$5 is not math.", []),
        # Display math is untouched by the rule.
        ("Here $$ F = ncm $$ ends.", ["F = ncm"]),
    ],
)
def test_inline_math_follows_pandocs_rule(text, expected):
    assert [f.latex for f in find(text)] == expected


def test_a_prose_span_no_longer_swallows_the_line():
    """The 745-character find on the real ePub, in miniature.

    The old rule paired the first `$` with the next one anywhere on the line,
    so a sentence between two currency amounts became a formula and entered
    the trusted set `verify()` compares against.
    """
    line = "A is incorrect because $15.22 is the price and $16.40 is not."
    assert find(line) == []


# -- Structural verification ------------------------------------------------
#
# The rule this replaces compared the text of two formulas, which answers
# "was this string copied" rather than "is this the same formula". A note is
# written in the wiki's own voice and is never a copy, so almost every formula
# in a compiled note was marked unverified. These tests pin what is now the
# same formula, what is still a different one, and the fallback for anything
# sympy cannot read.


def test_a_formula_rewritten_in_the_notes_own_hand_is_still_verified():
    trusted = trusted_keys(r"\dfrac{r_p - r_f}{\sigma_p}")
    body = r"The ratio is $\frac{r_p-r_f}{\sigma_p}$ for the period."
    assert verify(body, trusted) == body, "no mark: the same formula, spelt differently"


def test_spacing_and_brace_style_do_not_change_a_formula():
    trusted = trusted_keys(r"\sigma_p^{2} = w^{2} \sigma_1^{2}")
    body = r"$\sigma_p^2 = w^2\sigma_1^2$"
    assert UNVERIFIED not in verify(body, trusted)


def test_the_sum_limits_may_be_braced_or_not():
    trusted = trusted_keys(r"R_p = \sum_{i=1}^{n} w_i R_i")
    body = r"$$ R_p = \sum_{i=1}^n w_i R_i $$"
    assert UNVERIFIED not in verify(body, trusted)


def test_a_different_formula_is_still_marked():
    """It takes a relation to make a claim: `a + b` on its own names a
    quantity and is not marked either way now, so the pair carries one."""
    trusted = trusted_keys("E = a + b")
    assert UNVERIFIED in verify("$E = a - b$", trusted)
    assert UNVERIFIED not in verify("$E = a + b$", trusted)


def test_a_formula_from_no_source_at_all_is_marked():
    assert UNVERIFIED in verify(r"$E = mc^2$", set())


def test_structure_is_kept_apart_from_text_so_the_two_never_collide():
    assert normalise("a+b") in keys("a + b")
    assert any(k.startswith("sympy:") for k in keys("a + b"))
    assert keys("a + b") != keys("a - b")


def test_a_named_quantity_keeps_its_name_through_the_parse():
    """sympy reads `\\text{ab}` as a*b, and a product commutes, so without
    `_opaque_names` every anagram of a name would key the same and two
    unrelated formulas would verify each other."""
    one = r"\text{net} = a - b"
    other = r"\text{ten} = a - b"
    assert structural_key(one) is not None, "the structure around the name survives"
    assert structural_key(one) != structural_key(other), "an anagram is a different name"
    assert UNVERIFIED in verify(f"${other}$", trusted_keys(one))


def test_the_same_name_matches_however_it_is_set():
    trusted = trusted_keys(r"\text{tracking error} = p - b")
    assert UNVERIFIED not in verify(r"$\mathrm{tracking  error} = p-b$", trusted)


def test_a_fragment_that_is_not_an_expression_has_no_structural_key():
    assert structural_key(r"\frac{1}{") is None
    assert structural_key("") is None


def test_a_line_of_worked_arithmetic_is_identified_by_its_text_alone():
    """Sympy does the arithmetic as it parses, so a computation between
    constants comes back as a value -- and an inexact one as the single word
    False, which every wrong sum in a book would share."""
    one = r"3,323,625\times\left({1+\frac{0.037608}{2}}\right)^{11}=4,079,520"
    other = r"50,323,625\times\left({1+\frac{0.027608}{2}}\right)^{7}=55,392,367"
    assert structural_key(one) is None and structural_key(other) is None
    assert UNVERIFIED in verify(f"${other}$", trusted_keys(one)), "different sums, both False"
    assert UNVERIFIED not in verify(f"${one}$", trusted_keys(one)), "its own text still matches"


def test_an_environment_is_more_than_one_expression():
    """`\\begin{matrix}` is a word sympy reads as the product of its letters,
    so without this every matrix in a book keys alike."""
    one = r"\begin{matrix}{N_f = a - b}\end{matrix}"
    other = r"\begin{matrix}{ABO = m \times G}\end{matrix}"
    assert structural_key(one) is None
    assert UNVERIFIED in verify(f"${other}$", trusted_keys(one))


def test_redundant_brackets_do_not_make_a_new_formula():
    """The one merge the rule makes on the real volume, and it is right."""
    assert structural_key(r"\left(\sigma_{R_{A}}\right)") == structural_key(r"\sigma_{R_{A}}")


def test_verification_survives_sympy_not_being_installed(monkeypatch):
    """The dependency is declared, but a stripped install must degrade to the
    text comparison rather than crash: keys() is the only door sympy is
    behind."""
    import builtins

    real_import = builtins.__import__

    def no_sympy(name, *args, **kwargs):
        if name.startswith("sympy"):
            raise ImportError("no sympy here")
        return real_import(name, *args, **kwargs)

    structural_key.cache_clear()
    monkeypatch.setattr(builtins, "__import__", no_sympy)
    try:
        assert structural_key("a + b") is None
        assert keys("a + b") == {"a+b"}
        assert UNVERIFIED not in verify("$a + b$", {"a+b"})
    finally:
        monkeypatch.undo()
        structural_key.cache_clear()


# -- A name is not a claim ----------------------------------------
#
# Found on the first real module: L3-AA-03g carried eight unverified marks and
# every one was a symbol named in the sentence glossing a formula, while both
# actual formulas verified clean. A mark that is eight-parts noise stops being
# read, which is the thing worth protecting.


@pytest.mark.parametrize(
    "latex", ["w_i", "W_T", "W_0", r"w^*", r"\lambda", r"\mu", "r_f", r"\sigma^2"]
)
def test_a_name_used_in_prose_is_not_marked(latex):
    assert is_term(latex)
    assert UNVERIFIED not in verify(f"${latex}$ is the term", set())


@pytest.mark.parametrize(
    "latex",
    [
        "E = mc^2",
        r"\frac{a}{b}",
        r"w\text{*} = \frac{1}{\lambda}",
        # No relation in it, but a quotient is structure a name does not have:
        # this is the safety-first ratio being asserted, not a term named.
        r"\frac{E(R_P) - R_L}{\sigma_P}",
        # Arithmetic the note did for itself is exactly what can be got wrong.
        r"6.7 - 0.005(7)(11.9)^2 = 1.74\%",
    ],
)
def test_anything_that_says_something_is_still_checked(latex):
    assert not is_term(latex)
    assert UNVERIFIED in verify(f"${latex}$", set())


def test_the_gloss_is_unmarked_while_the_formula_it_glosses_is_not():
    body = r"$w^* = \frac{1}{\lambda}$ where $\lambda$ is risk aversion."
    out = verify(body, set())
    assert out.count(UNVERIFIED) == 1, "the formula is marked, the symbol is not"
    assert r"$\lambda$ is risk aversion" in out


# --- what a source formula vouches for, beyond itself ----------------------


def test_a_sizing_command_is_only_a_bigger_bracket():
    """`\\Big(` is a parenthesis drawn larger. Read as a word, sympy makes it a
    function called Big, and the note that writes a plain bracket never
    matches."""
    assert structural_key(r"W = \Big(\dfrac{a}{b}\Big)^2") == structural_key(r"W = (a/b)^2")
    assert normalise(r"\bigl(x\bigr)") == normalise("(x)")
    assert UNVERIFIED not in verify(r"$W = (a/b)^2$", trusted_keys(r"W = \Big(\dfrac{a}{b}\Big)^2"))


def test_a_term_of_a_source_formula_is_vouched_for_by_it():
    """A note names the pieces of a formula it explains: the rate per period
    $g/k$ inside a discount factor. The source wrote that expression, so a
    note writing it has copied nothing the source did not say."""
    trusted = trusted_keys(r"V = \dfrac{c}{1+\dfrac{g}{k}}")
    assert UNVERIFIED not in verify("the rate per period, $g/k$, is", trusted)
    assert UNVERIFIED not in verify(r"$\frac{c}{1 + g/k}$", trusted)
    assert UNVERIFIED in verify("$k/g$", trusted), "an expression the source never wrote"


def test_a_term_is_not_a_claim_the_source_made():
    """Only a term is vouched for, never a relation the note builds out of
    one: the source says V is c/d plus e, not that V is c/d."""
    trusted = trusted_keys(r"V = \dfrac{c}{d} + e")
    assert UNVERIFIED in verify("$V = c/d$", trusted)
    assert UNVERIFIED in verify("$c/d = e$", trusted)


def test_each_link_of_a_chain_in_the_source_is_a_claim_it_made():
    """`T = ab - c = (2)(3) - 1 = 5` says three things in a row, and the
    first is the formula: a note stating just that has stated the source."""
    trusted = trusted_keys(r"T = (a)(b)- c = (2)(3) - 1 = 5")
    assert UNVERIFIED not in verify("$T = (a)(b) - c$", trusted)
    assert UNVERIFIED not in verify("$T = ab - c$", trusted)
    assert UNVERIFIED not in verify("$(2)(3) - 1 = 5$", trusted)
    assert UNVERIFIED in verify("$T = ab + c$", trusted)


def test_a_chain_in_the_note_holds_when_every_link_does():
    trusted = trusted_keys(r"T = (a)(b)- c = (2)(3) - 1 = 5")
    assert UNVERIFIED not in verify("$T = ab - c = (2)(3) - 1$", trusted)
    assert UNVERIFIED in verify("$T = ab - c = 7$", trusted), "one false link is enough"


def test_a_relation_inside_brackets_does_not_cut_a_chain():
    """Only a top-level relation separates links; one inside braces or
    brackets belongs to the expression around it."""
    trusted = trusted_keys(r"S = \sum_{i=1}^{n} x_i")
    assert UNVERIFIED in verify("$i=1$", trusted)
