"""Scheduling: FSRS replay of the review log, the queues and the daily target.

Every `now` is fixed. "Today" is the local calendar date, so the tests pin
`now` to local noon and keep same-day events within an hour of it.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from textbook.study.reviewlog import Event
from textbook.study.schedule import (
    DEFAULT_NEW_PER_DAY,
    CardState,
    Today,
    continue_queue,
    new_allowance,
    practice_queue,
    replay,
    interval_preview,
    today,
)
from textbook.study.settings import Settings

NOW = datetime(2026, 11, 17, 12, 0).astimezone()  # local noon, timezone-aware
APPROVED = "outcomes/L3-AB-01a.md"
DRAFT = "outcomes/L3-AB-01b.md"


def answer(card: str, grade: int, at: datetime) -> Event:
    return Event(ts=at, card=card, event="review", data={"grade": grade, "secs": 10, "session": "s"})


def mark(card: str, event: str, at: datetime) -> Event:
    return Event(ts=at, card=card, event=event, data={})


def entry(card: str, note: str = APPROVED, level: int | None = 3) -> dict:
    return {"id": card, "note": note, "level": level}


def test_grade_good_moves_due_into_the_future():
    states = replay([answer("a", 3, NOW)])
    state = states["a"]
    assert state.due > NOW
    assert state.answers == 1 and state.correct == 1 and state.last_grade == 3
    assert state.first_seen == state.last_seen == NOW
    assert state.total_secs == 10
    assert not state.is_new


def test_again_is_due_sooner_than_easy():
    states = replay([answer("again", 1, NOW), answer("easy", 4, NOW)])
    assert states["again"].due < states["easy"].due
    assert states["again"].correct == 0


def test_an_essay_is_scheduled_by_its_share_of_the_marks():
    essay = Event(ts=NOW, card="e", event="essay", data={
        "points": [0], "marks": 1, "max": 4, "secs": 300, "allowed_secs": 480,
        "session": "s", "marker": "self", "answer": "x",
    })
    states = replay([essay])
    assert states["e"].last_grade == 1
    assert states["e"].total_secs == 300


def test_undone_answer_leaves_the_card_new():
    states = replay([answer("a", 3, NOW), mark("a", "undo", NOW + timedelta(seconds=5))])
    assert states.get("a") is None or states["a"].is_new


def test_unknown_card_in_the_log_is_skipped():
    events = [answer("a", 3, NOW), answer("ghost", 3, NOW), mark("ghost", "flag", NOW)]
    states = replay(events, known={"a"})
    assert "ghost" not in states
    assert "a" in states


def test_suspended_card_leaves_every_queue():
    earlier = NOW - timedelta(days=30)
    events = [
        answer("due", 3, earlier),
        mark("due", "suspend", earlier),
        mark("new", "suspend", earlier),
        answer("back", 3, earlier),
        mark("back", "suspend", earlier),
        mark("back", "unsuspend", earlier + timedelta(seconds=1)),
        mark("back", "flag", earlier),
    ]
    states = replay(events)
    assert states["due"].suspended and states["new"].suspended
    assert not states["back"].suspended and states["back"].flagged
    cards = [entry("due"), entry("new"), entry("back")]
    assert continue_queue(cards, states, {APPROVED}, Settings(), NOW) == ["back"]
    assert practice_queue(["due", "new", "back"], states, NOW) == ["back"]


def test_new_allowance():
    assert new_allowance(100, date(2026, 11, 17), date(2027, 2, 15), 21) == 2  # ceil(100 / 69)
    assert new_allowance(100, date(2026, 11, 17), None, 21) == DEFAULT_NEW_PER_DAY == 20
    assert new_allowance(5, date(2026, 11, 17), None, 21) == 5
    assert new_allowance(100, date(2026, 11, 17), date(2026, 11, 16), 21) == 100
    assert new_allowance(100, date(2026, 11, 17), date(2026, 12, 8), 21) == 100  # no days left
    assert new_allowance(0, date(2026, 11, 17), date(2027, 2, 15), 21) == 0


def test_continue_takes_due_then_approved_new_up_to_allowance():
    events = [
        answer("due-late", 3, NOW - timedelta(days=40)),
        answer("due-soon", 3, NOW - timedelta(days=20)),
        answer("not-yet", 4, NOW - timedelta(days=1)),
        answer("concept-seen", 3, NOW - timedelta(days=40)),
    ]
    states = replay(events)
    assert states["due-late"].due < states["due-soon"].due <= NOW < states["not-yet"].due
    cards = [
        entry("due-soon"), entry("not-yet"), entry("due-late"),
        entry("concept-seen", note="concepts/Tidal stream.md", level=None),
        entry("concept-new", note="concepts/Tidal stream.md", level=None),
        entry("draft-new", note=DRAFT),
        entry("l1-new", note=APPROVED, level=1),
    ] + [entry(f"new-{i:02}") for i in range(30)]
    settings = Settings(exam_date=date(2027, 2, 15))  # 69 days left: ceil(30 / 69) == 1
    queue = continue_queue(cards, states, {APPROVED, "concepts/Tidal stream.md"}, settings, NOW)
    # equal due times keep catalogue order; the seen concept card comes due like any other
    assert queue == ["due-late", "concept-seen", "due-soon", "new-00"]

    no_date = continue_queue(cards, states, {APPROVED}, Settings(), NOW)
    assert no_date[3:] == [f"new-{i:02}" for i in range(20)]
    assert "draft-new" not in no_date and "l1-new" not in no_date and "concept-new" not in no_date


def test_no_exam_date_or_one_in_the_past_still_queues():
    cards = [entry(f"n{i}") for i in range(3)]
    assert continue_queue(cards, {}, {APPROVED}, Settings(), NOW) == ["n0", "n1", "n2"]
    past = Settings(exam_date=date(2026, 1, 1))
    assert continue_queue(cards, {}, {APPROVED}, past, NOW) == ["n0", "n1", "n2"]
    assert today(cards, {}, {APPROVED}, past, NOW).new == 3


def test_cards_introduced_today_count_against_the_allowance():
    cards = [entry(f"n{i}") for i in range(30)]
    states = replay([answer("n0", 3, NOW - timedelta(minutes=30)), answer("n1", 1, NOW - timedelta(minutes=20))])
    queue = continue_queue(cards, states, {APPROVED}, Settings(), NOW)
    new = [c for c in queue if states.get(c) is None or states[c].is_new]
    assert new == [f"n{i}" for i in range(2, 20)]  # 20 a day, 2 already introduced

    # yesterday's introductions do not count against today
    states = replay([answer("n0", 3, NOW - timedelta(days=1)), answer("n1", 3, NOW - timedelta(days=1))])
    queue = continue_queue(cards, states, {APPROVED}, Settings(), NOW)
    new = [c for c in queue if states.get(c) is None or states[c].is_new]
    assert new == [f"n{i}" for i in range(2, 22)]

    # an allowance used up leaves no new cards, never a negative count
    states = replay([answer(f"n{i}", 3, NOW - timedelta(minutes=30)) for i in range(25)])
    queue = continue_queue(cards, states, {APPROVED}, Settings(), NOW)
    assert all(not states[c].is_new for c in queue if c in states)
    assert [c for c in queue if c not in states] == []


def test_practice_queue_orders_due_new_rest():
    states = replay([
        answer("due-late", 3, NOW - timedelta(days=40)),
        answer("due-soon", 3, NOW - timedelta(days=20)),
        answer("later", 4, NOW - timedelta(hours=1)),
        answer("sooner", 3, NOW - timedelta(minutes=5)),
    ])
    assert states["sooner"].due > NOW and states["sooner"].due < states["later"].due
    ids = ["later", "new-b", "due-soon", "sooner", "new-a", "due-late"]
    assert practice_queue(ids, states, NOW) == ["due-late", "due-soon", "new-b", "new-a", "sooner", "later"]


def test_today_counts():
    states = replay([
        answer("old", 3, NOW - timedelta(days=40)),
        answer("fresh", 3, NOW - timedelta(minutes=50)),
        answer("fresh", 3, NOW - timedelta(minutes=40)),
        answer("yesterday", 4, NOW - timedelta(days=1)),
    ])
    cards = [entry("old"), entry("fresh"), entry("yesterday")] + [entry(f"n{i}") for i in range(30)]
    counts = today(cards, states, {APPROVED}, Settings(), NOW)
    assert isinstance(counts, Today)
    assert counts.due == 1  # "old"; "fresh" and "yesterday" are not due yet
    assert counts.new == 19  # 20 a day, "fresh" introduced today
    assert counts.done == 2  # two answers to "fresh" today
    assert counts.target == 22


def test_card_state_defaults():
    state = CardState(card="x")
    assert state.is_new and state.due is None and not state.suspended


# -- the next interval each grade would give ------------------------------------


def test_interval_preview_for_a_new_card_rises_with_the_grade():
    preview = interval_preview([], "fresh", NOW)
    assert sorted(preview) == [1, 2, 3, 4]
    assert all(gap > timedelta(0) for gap in preview.values())
    assert preview[1] <= preview[2] <= preview[3] < preview[4]


def test_interval_preview_matches_what_replay_gives_for_that_grade():
    history = [answer("a", 3, NOW - timedelta(days=10)), answer("a", 3, NOW - timedelta(days=4)),
               answer("b", 1, NOW - timedelta(days=1))]
    preview = interval_preview(history, "a", NOW)
    for grade in (1, 2, 3, 4):
        due = replay(history + [answer("a", grade, NOW)])["a"].due
        assert preview[grade] == due - NOW


def test_interval_preview_ignores_undone_answers_and_other_cards():
    plain = interval_preview([], "a", NOW)
    undone = [answer("a", 4, NOW - timedelta(days=3)), mark("a", "undo", NOW - timedelta(days=3, seconds=-5)),
              answer("other", 4, NOW - timedelta(days=3))]
    assert interval_preview(undone, "a", NOW) == plain


def test_interval_preview_counts_an_essay_by_its_mapped_grade():
    essay = Event(ts=NOW - timedelta(days=5), card="e", event="essay", data={
        "points": [0], "marks": 4, "max": 4, "secs": 300, "allowed_secs": 480,
        "session": "s", "marker": "self", "answer": "x",
    })
    as_review = interval_preview([answer("e", 4, NOW - timedelta(days=5))], "e", NOW)
    assert interval_preview([essay], "e", NOW) == as_review


# -- review fixes: only the cards the allowance covers use it up ------------------


def test_cards_outside_the_allowance_answered_today_do_not_use_it_up():
    """A draft note's card, another level's, or a concept's, practised from the
    tree today, is not one of the cards the new-card allowance spreads, so it
    must not stop Continue introducing approved ones."""
    cards = [
        entry("draft", note=DRAFT), entry("l1", note=APPROVED, level=1),
        entry("concept", note="concepts/Tidal stream.md", level=None),
        entry("approved-0"), entry("approved-1"),
    ]
    early = NOW - timedelta(minutes=30)
    states = replay([answer("draft", 3, early), answer("l1", 3, early), answer("concept", 3, early)])
    settings = Settings(exam_date=date(2027, 2, 15))  # 69 days left: ceil(2 / 69) == 1
    approved = {APPROVED, "concepts/Tidal stream.md"}
    queue = continue_queue(cards, states, approved, settings, NOW)
    assert [c for c in queue if c.startswith("approved")] == ["approved-0"]
    assert today(cards, states, approved, settings, NOW).new == 1

    # an approved card introduced today still counts against it
    states = replay([answer("draft", 3, early), answer("approved-0", 3, early)])
    queue = continue_queue(cards, states, approved, settings, NOW)
    assert "approved-1" not in queue
    assert today(cards, states, approved, settings, NOW).new == 0
