"""The fenced card block grammar. A bad card fails with its line number."""

import pytest

from textbook.cards import CardError, find_card_blocks, parse_card, parse_cards


def one(text: str):
    (block,) = find_card_blocks(text)
    return parse_card(block)


def test_basic_card():
    card = one("```card\ntype: basic\nQ: front\nA: back\n```\n")
    assert card.type == "basic" and card.fields["Q"] == "front" and card.id is None


def test_card_with_id():
    assert one("```card\ntype: calc\nid: abc-123\nQ: q\nA: a\n```\n").id == "abc-123"


def test_multiline_field_continues_until_next_field():
    card = one("```card\ntype: explain\nQ: q\nA: first line\n   second line\n```\n")
    assert card.fields["A"] == "first line\nsecond line"


def test_cloze_card():
    card = one("```card\ntype: cloze\nText: The {{c1::spring}} tide.\n```\n")
    assert card.type == "cloze"


def test_block_remembers_its_section_and_line():
    text = "## Links\n\n## Cards\n\n```card\ntype: basic\nQ: q\nA: a\n```\n"
    card = one(text)
    assert (card.section, card.line) == ("Cards", 5)


def test_other_fences_are_not_cards():
    assert find_card_blocks("```python\ntype: basic\n```\n") == []


@pytest.mark.parametrize(
    "text, reason",
    [
        ("```card\nQ: q\nA: a\n```", "missing 'type'"),
        ("```card\ntype: riddle\nQ: q\nA: a\n```", "unknown type 'riddle'"),
        ("```card\ntype: basic\nQ: q\n```", "needs a non-empty 'A'"),
        ("```card\ntype: basic\nQ: q\nA:\n```", "needs a non-empty 'A'"),
        ("```card\ntype: cloze\nText: no deletion here\n```", "needs at least one"),
        ("```card\ntype: cloze\nText: {{c1::x}}\nQ: q\n```", "must not carry 'Q'"),
        ("```card\ntype: basic\nQ: q\nA: a\nText: t\n```", "must not carry 'Text'"),
        ("```card\ntype: basic\nQ: q\nAnswer: a\n```", "unknown field 'Answer'"),
        ("```card\ntype: basic\nQ: q\nQ: again\nA: a\n```", "given twice"),
        ("```card\ntype: basic\nid: has space\nQ: q\nA: a\n```", "single token"),
        ("```card\nstray text\ntype: basic\nQ: q\nA: a\n```", "text before the first field"),
        ("```card\ntype: basic\nQ: q\nA: a\n", "never closed"),
    ],
)
def test_malformed_blocks_name_the_reason(text, reason):
    with pytest.raises(CardError, match=reason):
        one(text)


def test_error_carries_the_line_number():
    with pytest.raises(CardError, match="card at line 3"):
        one("\n\n```card\ntype: basic\n```\n")


ESSAY = (
    "```card\n"
    "type: essay\n"
    "Q: Discuss two reasons a foul stream costs more than a headwind.\n"
    "Marks: 4\n"
    "A: A model answer in prose. May run over several lines.\n"
    "Rubric:\n"
    "- 2 | Names that the stream moves the water itself\n"
    "- 2 | Shows speed over ground falls by the full stream rate\n"
    "```\n"
)


def test_essay_card_parses():
    from textbook.cards import parse_rubric

    card = one(ESSAY)
    assert card.type == "essay"
    assert parse_rubric(card.fields["Rubric"]) == [
        (2, "Names that the stream moves the water itself"),
        (2, "Shows speed over ground falls by the full stream rate"),
    ]


@pytest.mark.parametrize(
    "text, reason",
    [
        (
            ESSAY.replace("- 2 | Shows", "- 1 | Shows"),
            "rubric sums to 3, Marks says 4",
        ),
        (ESSAY.replace("Marks: 4", "Marks: four"), "Marks must be a positive whole number"),
        (
            "```card\ntype: essay\nQ: q\nMarks: 2\nA: a\n```\n",
            "needs Rubric",
        ),
        (ESSAY.replace("- 2 | Names", "- two | Names"), "rubric line"),
        (ESSAY.replace("A: A model", "Text: t\nA: A model"), "does not take"),
        ("```card\ntype: basic\nQ: q\nA: a\nMarks: 2\n```\n", "does not take"),
    ],
)
def test_malformed_essays_name_the_reason(text, reason):
    with pytest.raises(CardError, match=reason):
        one(text)


def test_parse_cards_collects_every_problem():
    text = "```card\ntype: nope\n```\n\n```card\ntype: basic\nQ: q\nA: a\n```\n\n```card\nQ: q\n```\n"
    cards, problems = parse_cards(text)
    assert len(cards) == 1 and len(problems) == 2


# -- One math rule, not two --------------------------------------------------
#
# `formulas` and `apkg` each wrote the inline pattern out, and they drifted:
# this module's excluded `$` and a newline, apkg's was `(.+?)` with DOTALL. A
# card reading "a fund holding $1,250 million ... a funded ratio $F =
# \frac{A}{L}$ of about 1.15" became one span from the first dollar to the
# last, and every word between them was swallowed into MathJax. Found on a
# hand-made check deck, not in the suite, which is why these are here now.


def test_the_two_modules_share_one_inline_rule():
    from textbook import apkg
    from textbook.formulas import DISPLAY_MATH, INLINE_MATH

    assert apkg._INLINE is INLINE_MATH
    assert apkg._DISPLAY is DISPLAY_MATH


def test_money_either_side_of_a_formula_stays_prose():
    from textbook.apkg import anki_html

    out = anki_html(
        r"A fund holding $1,250 million against liabilities of $1,087 million "
        r"has a funded ratio $F = \frac{A}{L}$ of about 1.15."
    )
    assert "$1,250 million" in out, "the first amount is prose"
    assert "$1,087 million" in out, "so is the second"
    assert r"\(F = \frac{A}{L}\)" in out, "only the formula becomes math"
    assert out.count(r"\(") == 1


def test_math_does_not_run_across_a_blank_line():
    from textbook.apkg import anki_html

    out = anki_html("The cost is $50 a share.\n\nThe ratio is $x$ today.")
    assert out.count(r"\(") == 1
    assert "$50 a share" in out
