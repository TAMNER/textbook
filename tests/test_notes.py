"""Note contracts: what an outcome, unit, or concept note must look like.

Validation is in code and never in a prompt, so each rule a later reader
relies on has a test that shows the exact refusal.
"""

import pytest

from textbook.notes import MAX_LINKS, NoteError, parse_note, split_sections

OUTCOME_HEAD = """\
---
type: outcome
id: L3-NAV-01a
level: 3
unit: "[[L3-NAV-01]]"
statement: Explain something invented.
year: 2027
status: draft
---
"""

OUTCOME_BODY = """
## In plain words

Something in the wiki's own voice.

## Key points

- One point.

## Links

## Cards
"""

GOOD_OUTCOME = OUTCOME_HEAD + OUTCOME_BODY

GOOD_UNIT = """\
---
type: unit
id: L3-NAV-01
level: 3
topic: NAV
title: Passage planning
outcomes: [L3-NAV-01a, L3-NAV-01b]
---

A hub.
"""

GOOD_CONCEPT = """\
---
type: concept
levels: [1, 3]
---

## Level 1

Simple.

## Level 3

Harder.
"""


def with_links(text: str, n: int) -> str:
    lines = "\n".join(f"- [[Note {i}]] — see-also: because {i}" for i in range(n))
    return text.replace("## Links\n", f"## Links\n{lines}\n")


# --- outcome ----------------------------------------------------------------


def test_good_outcome_parses():
    note = parse_note(GOOD_OUTCOME)
    assert note.type == "outcome"
    assert [s.title for s in note.sections] == ["In plain words", "Key points", "Links", "Cards"]


def test_outcome_id_format_is_enforced():
    with pytest.raises(NoteError, match="not an outcome id"):
        parse_note(GOOD_OUTCOME.replace("id: L3-NAV-01a", "id: nav-1a"))


def test_outcome_level_must_agree_with_id():
    with pytest.raises(NoteError, match="level 2 disagrees"):
        parse_note(GOOD_OUTCOME.replace("level: 3", "level: 2"))


def test_outcome_unit_must_be_the_id_prefix():
    with pytest.raises(NoteError, match="unit .* disagrees"):
        parse_note(GOOD_OUTCOME.replace("[[L3-NAV-01]]", "[[L3-NAV-02]]"))


def test_outcome_unit_must_be_a_wikilink():
    with pytest.raises(NoteError, match="wikilink"):
        parse_note(GOOD_OUTCOME.replace('"[[L3-NAV-01]]"', "L3-NAV-01"))


def test_outcome_status_is_closed():
    with pytest.raises(NoteError, match="status"):
        parse_note(GOOD_OUTCOME.replace("status: draft", "status: done"))


def test_outcome_missing_required_section():
    with pytest.raises(NoteError, match="missing required section.*Key points"):
        parse_note(GOOD_OUTCOME.replace("## Key points\n\n- One point.\n", ""))


def test_outcome_sections_must_be_in_order():
    swapped = OUTCOME_HEAD + """
## Key points

- One point.

## In plain words

Words.

## Links

## Cards
"""
    with pytest.raises(NoteError, match="out of order"):
        parse_note(swapped)


def test_outcome_unknown_section_is_refused():
    with pytest.raises(NoteError, match="unknown section.*'Summary'"):
        parse_note(GOOD_OUTCOME.replace("## Key points", "## Summary\n\nx\n\n## Key points"))


def test_outcome_optional_sections_allowed_in_place():
    text = GOOD_OUTCOME.replace(
        "## Links", "## Formulas\n\n$x$\n\n## Worked example\n\nOne.\n\n## Discrepancies\n\nNone.\n\n## Links"
    )
    assert [s.title for s in parse_note(text).sections] == [
        "In plain words", "Key points", "Formulas", "Worked example", "Discrepancies", "Links", "Cards",
    ]


def test_empty_skeleton_may_have_blank_sections():
    text = OUTCOME_HEAD.replace("status: draft", "status: empty") + (
        "\n## In plain words\n\n## Key points\n\n## Links\n\n## Cards\n"
    )
    assert parse_note(text).meta.status == "empty"


def test_draft_must_fill_plain_words_and_key_points():
    text = OUTCOME_HEAD + "\n## In plain words\n\n## Key points\n\n## Links\n\n## Cards\n"
    with pytest.raises(NoteError, match="status is draft but 'In plain words'"):
        parse_note(text)


def test_sources_are_short_tokens():
    with pytest.raises(NoteError, match="short lower-case tokens"):
        parse_note(GOOD_OUTCOME.replace("year: 2027", "year: 2027\nsources: [Second Notes]"))


# --- links -------------------------------------------------------------------


def test_five_links_is_the_cap():
    assert len(parse_note(with_links(GOOD_OUTCOME, MAX_LINKS)).links) == MAX_LINKS


def test_sixth_link_is_refused():
    with pytest.raises(NoteError, match="6 links"):
        parse_note(with_links(GOOD_OUTCOME, MAX_LINKS + 1))


def test_link_without_relation_is_refused():
    text = GOOD_OUTCOME.replace("## Links\n", "## Links\n- [[Tidal stream]] — because it matters\n")
    with pytest.raises(NoteError, match="malformed link line"):
        parse_note(text)


def test_link_without_reason_is_refused():
    text = GOOD_OUTCOME.replace("## Links\n", "## Links\n- [[Tidal stream]] — see-also:\n")
    with pytest.raises(NoteError, match="malformed link line"):
        parse_note(text)


def test_ascii_dash_and_alias_are_accepted():
    text = GOOD_OUTCOME.replace("## Links\n", "## Links\n- [[Tidal stream|the stream]] -- extends: adds detail\n")
    (link,) = parse_note(text).links
    assert (link.target, link.relation, link.reason) == ("Tidal stream", "extends", "adds detail")


def test_unknown_relation_warns_but_passes():
    text = GOOD_OUTCOME.replace("## Links\n", "## Links\n- [[Other]] — rhymes-with: no idea\n")
    note = parse_note(text)
    assert note.links and "rhymes-with" in note.warnings[0]


# --- unit --------------------------------------------------------------------


def test_good_unit_parses():
    assert parse_note(GOOD_UNIT).meta.outcomes == ["L3-NAV-01a", "L3-NAV-01b"]


def test_unit_outcomes_must_belong_to_it():
    with pytest.raises(NoteError, match="outcomes must be ids under L3-NAV-01"):
        parse_note(GOOD_UNIT.replace("L3-NAV-01b", "L3-NAV-02b"))


def test_unit_topic_must_agree_with_id():
    with pytest.raises(NoteError, match="topic 'XX' disagrees"):
        parse_note(GOOD_UNIT.replace("topic: NAV", "topic: XX"))


def test_unit_may_not_carry_cards():
    text = GOOD_UNIT + "\n```card\ntype: basic\nQ: q\nA: a\n```\n"
    with pytest.raises(NoteError, match="cards belong in outcome or concept notes"):
        parse_note(text)


# --- concept -----------------------------------------------------------------


def test_good_concept_parses():
    assert parse_note(GOOD_CONCEPT).meta.levels == [1, 3]


def test_concept_needs_a_section_per_level():
    with pytest.raises(NoteError, match=r"levels \[1, 3\] in frontmatter but sections for \[1\]"):
        parse_note(GOOD_CONCEPT.replace("## Level 3\n\nHarder.\n", ""))


def test_concept_section_without_a_level_is_refused():
    with pytest.raises(NoteError, match=r"sections for \[1, 2, 3\]"):
        parse_note(GOOD_CONCEPT + "\n## Level 2\n\nMiddle.\n")


def test_concept_unknown_section_is_refused():
    with pytest.raises(NoteError, match="unknown section 'History'"):
        parse_note(GOOD_CONCEPT + "\n## History\n\nx\n")


def test_concept_cards_may_sit_under_cards():
    text = GOOD_CONCEPT + "\n## Cards\n\n```card\ntype: basic\nQ: q\nA: a\n```\n"
    assert len(parse_note(text).cards) == 1


# --- generic -----------------------------------------------------------------


def test_unknown_note_type_is_refused():
    with pytest.raises(NoteError, match="unknown note type 'atom'"):
        parse_note(GOOD_UNIT.replace("type: unit", "type: atom"))


def test_no_frontmatter_is_refused():
    with pytest.raises(NoteError, match="no frontmatter"):
        parse_note("# Just prose\n")


def test_unparseable_frontmatter_is_a_refusal_not_a_crash():
    with pytest.raises(NoteError, match="not parseable"):
        parse_note("---\ntitle: a: b: [\nunclosed\n---\n")


def test_split_sections_ignores_headings_inside_fences():
    _, sections = split_sections("## A\n\n```card\n## not a heading\n```\n\n## B\n")
    assert [s.title for s in sections] == ["A", "B"]


# --- provenance and compiled ------------------------------------------------


def test_provenance_refs_must_point_at_tree_nodes():
    good = GOOD_OUTCOME.replace("year: 2027", "year: 2027\nprovenance: [allocating-jars-86c4534e:0003]\ncompiled: abc")
    assert parse_note(good).meta.provenance == ["allocating-jars-86c4534e:0003"]
    with pytest.raises(NoteError, match="<doc-id>:<node-id>"):
        parse_note(GOOD_OUTCOME.replace("year: 2027", "year: 2027\nprovenance: [just-a-doc]"))
