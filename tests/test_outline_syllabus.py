"""The CFA outline loader: the one module allowed to know the subject's words.

The fixture is an invented learning module with invented LOS, written in the
implementer's own words; nothing from the real curriculum is here.
"""

from pathlib import Path

import pytest

from textbook.outline import OutlineError, parse_outline
from textbook.outline_syllabus import LABELS, PATHWAYS, parse
from textbook.taxonomy import dumps_taxonomy

SMOKE = (Path(__file__).parent / "fixtures" / "smoke-outline.txt").read_text(encoding="utf-8")
TINY_GENERIC = (Path(__file__).parent / "fixtures" / "tiny-generic-outline.txt").read_text(encoding="utf-8")

HEAD = "year: 2027\nlevel: III\npathway: portfolio-management\ntopic AA: Asset Allocation\n"


def test_smoke_outline_becomes_a_tree_of_units_and_outcomes():
    t = parse(SMOKE)
    assert t.subject == "CFA" and [lv.year for lv in t.levels] == [2027]
    assert [lv.number for lv in t.levels] == [3]
    assert [(tp.level, tp.code, tp.title) for tp in t.topics] == [(3, "SM", "Smoke Topic")]
    (unit,) = t.units
    assert unit.id == "L3-SM-01" and unit.title == "Allocating a Made-Up Portfolio"
    assert unit.pathway == "portfolio-management"
    assert unit.outcomes == ["L3-SM-01a", "L3-SM-01b", "L3-SM-01c", "L3-SM-01d"]
    assert t.outcome("L3-SM-01c").statement.startswith("contrast a rule")


def test_labels_are_the_subjects_words():
    t = parse(SMOKE)
    assert t.labels == LABELS
    assert t.labels.unit == "Learning module" and t.labels.outcome == "LOS"


def test_accepts_the_ecosystems_pasted_variants():
    text = (
        "Curriculum year: 2027\nLevel III\nTopic AA — Asset Allocation\n"
        "Learning Module 3: Overview\nThe candidate should be able to:\n"
        "LOS a. describe one\nb) describe two\n"
    )
    t = parse(text)
    assert [o.id for o in t.outcomes] == ["L3-AA-03a", "L3-AA-03b"]
    assert t.units[0].pathway is None, "no pathway line means core"


def test_a_module_without_a_pathway_line_is_core_and_one_after_it_is_not():
    text = (
        "year: 2027\nlevel: III\ntopic ETH: Ethics\nmodule 1: Code\na. one\n"
        "pathway: private-wealth\ntopic PW: Wealth\nmodule 2: Planning\na. two\n"
    )
    t = parse(text)
    assert t.unit("L3-ETH-01").pathway is None
    assert t.unit("L3-PW-02").pathway == "private-wealth"


def test_two_levels_in_one_outline():
    text = "year: 2027\nlevel: I\ntopic QM: Quant\nmodule 1: Rates\na. one\nlevel: II\ntopic QM: Quant\nmodule 4: Regression\na. two\n"
    t = parse(text)
    assert sorted(t.outcome_ids()) == ["L1-QM-01a", "L2-QM-04a"]
    assert {(tp.level, tp.code) for tp in t.topics} == {(1, "QM"), (2, "QM")}


@pytest.mark.parametrize(
    "text, line, fragment",
    [
        (HEAD + "module 1: X\na. one\nc. three\n", 7, "expected LOS b"),
        (HEAD + "module 1: X\nb. one\n", 6, "expected LOS a"),
        (HEAD + "module 1: X\na. one\nbanana\n", 7, "cannot read 'banana'"),
        (HEAD + "a. stray\n", 5, "LOS before any learning module"),
        ("year: 2027\ntopic AA: X\n", 2, "topic before any level"),
        ("year: 2027\nlevel: III\nmodule 1: X\na. one\n", 3, "before any topic"),
        ("year: 2027\nlevel: III\npathway: quantum\n", 3, "unknown pathway 'quantum'"),
        (HEAD + "module 1: X\na. one\nmodule 1: X again\na. one\n", 7, "appears twice"),
        ("year: 2027\nlevel: IV\n", 2, "cannot read"),
    ],
)
def test_malformed_line_fails_with_its_line_number(text, line, fragment):
    with pytest.raises(OutlineError) as excinfo:
        parse(text)
    assert excinfo.value.line_no == line
    assert fragment in excinfo.value.message


def test_line_numbers_count_blank_and_comment_lines():
    text = "# a comment\n\nyear: 2027\n\nlevel: III\nnonsense\n"
    with pytest.raises(OutlineError) as excinfo:
        parse(text)
    assert excinfo.value.line_no == 6


@pytest.mark.parametrize(
    "text, fragment",
    [
        ("level: III\ntopic AA: X\nmodule 1: Y\na. one\n", "no year"),
        ("year: 2027\nlevel: III\ntopic AA: X\nmodule 1: Y\n", "no LOS"),
        (HEAD + "module 1: X\nmodule 2: Y\na. one\n", "L3-AA-01"),
    ],
)
def test_an_incomplete_outline_is_refused(text, fragment):
    with pytest.raises(OutlineError, match=fragment):
        parse(text)


def test_pathways_are_the_four_the_level_has():
    assert set(PATHWAYS) == {"core", "portfolio-management", "private-wealth", "private-markets"}


def test_generic_outline_through_the_same_path_carries_no_subject_words():
    """A non-CFA subject loads through `parse_outline` too, and nothing of
    this loader's vocabulary reaches it."""
    t = parse_outline(TINY_GENERIC, "generic")
    text = dumps_taxonomy(t)
    assert "CFA" not in text and "LOS" not in text and "Learning module" not in text
    assert "pathway" not in {k for u in t.units for k, v in u.model_dump().items() if v}


def test_a_twenty_seventh_statement_is_an_outline_error_not_a_crash():
    lines = ["year: 2027", "level: III", "topic KN: Knots", "module 1: Bends"]
    lines += [f"{chr(ord('a') + i)}. statement {i}" for i in range(26)] + ["a. one too many"]
    with pytest.raises(OutlineError, match="letters run out") as info:
        parse("\n".join(lines) + "\n")
    assert info.value.line_no == 31
