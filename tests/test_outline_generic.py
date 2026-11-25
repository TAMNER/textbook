"""The generic outline: any subject with a four-deep outcome tree reaches the
same taxonomy shape, with its own words for the rungs."""

from pathlib import Path

import pytest

from textbook.outline import FORMATS, OutlineError, parse_outline
from textbook.outline_generic import parse
from textbook.taxonomy import Labels

TINY = (Path(__file__).parent / "fixtures" / "tiny-generic-outline.txt").read_text(encoding="utf-8")


def test_tiny_outline_becomes_the_same_shape():
    t = parse(TINY)
    assert t.subject == "Coastal navigation" and [lv.year for lv in t.levels] == [2026]
    assert [(u.id, u.title) for u in t.units] == [("L1-NAV-01", "Tides"), ("L1-NAV-02", "Position")]
    assert sorted(t.outcome_ids()) == ["L1-NAV-01a", "L1-NAV-01b", "L1-NAV-02a"]
    assert t.outcome("L1-NAV-02a").statement == "fix a position from two compass bearings"
    assert t.units[0].pathway is None


def test_labels_come_from_the_outline_and_default_when_absent():
    assert parse(TINY).labels == Labels(level="Course", topic="Section", unit="Lesson", outcome="Objective")
    minimal = "subject: S\nyear: 2026\nlevel 1: One\ntopic AB: T\nunit 1: U\n- do a thing\n"
    assert parse(minimal).labels == Labels()
    partial = "subject: S\nyear: 2026\nlabels: outcome=Aim\nlevel 1: One\ntopic AB: T\nunit 1: U\n- do\n"
    assert parse(partial).labels == Labels(outcome="Aim")


def test_pathway_applies_to_units_until_the_next_level():
    text = (
        "subject: S\nyear: 2026\nlevel 1: One\npathway: Sea Route\ntopic AB: T\nunit 1: U\n- do\n"
        "level 2: Two\ntopic AB: T\nunit 1: V\n- do\n"
    )
    t = parse(text)
    assert t.unit("L1-AB-01").pathway == "sea-route"
    assert t.unit("L2-AB-01").pathway is None


def test_registry_reaches_both_formats():
    assert set(FORMATS) == {"syllabus", "generic"}
    assert parse_outline(TINY, "generic").subject == "Coastal navigation"
    with pytest.raises(ValueError, match="unknown outline format"):
        parse_outline(TINY, "yaml")


@pytest.mark.parametrize(
    "text, line, fragment",
    [
        ("subject: S\nyear: 2026\nlevel 1: One\n- stray\n", 4, "outcome before any unit"),
        ("subject: S\nyear: 2026\ntopic AB: T\n", 3, "topic before any level"),
        ("subject: S\nyear: 2026\nlevel 1: One\nunit 1: U\n", 4, "unit before any topic"),
        ("subject: S\nyear: 26\n", 2, "year must be four digits"),
        ("subject: S\nyear: 2026\nlabels: colour=red\n", 3, "label 'colour=red'"),
        ("subject: S\nyear: 2026\nlevel 12: too wide\n", 3, "cannot read"),
        ("subject: S\nyear: 2026\nlevel 1: One\ntopic A: too short\n", 4, "cannot read"),
        ("subject: S\nyear: 2026\npathway: x\n", 3, "pathway before any level"),
    ],
)
def test_malformed_line_fails_with_its_line_number(text, line, fragment):
    with pytest.raises(OutlineError) as excinfo:
        parse(text)
    assert excinfo.value.line_no == line and fragment in excinfo.value.message


@pytest.mark.parametrize(
    "text, fragment",
    [
        ("year: 2026\nlevel 1: One\ntopic AB: T\nunit 1: U\n- do\n", "no subject"),
        ("subject: S\nlevel 1: One\ntopic AB: T\nunit 1: U\n- do\n", "no year"),
        ("subject: S\nyear: 2026\n", "no outcomes"),
        ("subject: S\nyear: 2026\nlevel 1: One\ntopic AB: T\nunit 1: U\nunit 2: V\n- do\n", "L1-AB-01"),
    ],
)
def test_an_incomplete_outline_is_refused(text, fragment):
    with pytest.raises(OutlineError, match=fragment):
        parse(text)
