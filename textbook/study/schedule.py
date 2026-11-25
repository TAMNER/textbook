"""Scheduling: the review log replayed through FSRS, and the queues built on it.

Scheduling state is never stored. It is rebuilt here from the log, so the log
stays the one record and a change of scheduler never needs a migration. The
`fsrs` package is used only inside `replay`; nothing else in the app sees it.

`now` is always timezone-aware, and "today" is the local calendar date of
`now.astimezone()`: the day the owner is studying in, not the UTC one.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from math import ceil

import fsrs

from textbook.study.reviewlog import ANSWERS, Event, effective_events, essay_grade
from textbook.study.settings import Settings

DEFAULT_NEW_PER_DAY = 20


@dataclass
class CardState:
    card: str
    due: datetime | None = None
    answers: int = 0
    correct: int = 0
    last_grade: int | None = None
    total_secs: float = 0.0
    last_seen: datetime | None = None
    first_seen: datetime | None = None
    suspended: bool = False
    flagged: bool = False
    answered_at: list[datetime] = field(default_factory=list)

    @property
    def is_new(self) -> bool:
        return self.answers == 0


def _grade(event: Event) -> int:
    if event.event == "essay":
        return essay_grade(event.data["marks"], event.data["max"])
    return event.data["grade"]


def _scheduler() -> fsrs.Scheduler:
    # Fuzzing off: the same log must replay to the same due dates every start,
    # and a preview must show the interval the grade will really give.
    return fsrs.Scheduler(enable_fuzzing=False)


def _review(scheduler: fsrs.Scheduler, card: fsrs.Card | None, grade: int, ts: datetime) -> fsrs.Card:
    """One answer applied to a card's memory; a card never answered starts fresh."""
    card = card or fsrs.Card(card_id=0, due=ts)
    reviewed, _ = scheduler.review_card(card, fsrs.Rating(grade), review_datetime=ts)
    return reviewed


def replay(events: list[Event], known: set[str] | None = None) -> dict[str, CardState]:
    """Each card's state after every standing event in the log, in time order.

    With `known`, events for ids outside it are skipped: a card deleted from
    its note leaves its lines in the log, and they must not resurface.
    """
    scheduler = _scheduler()
    standing = [e for e in effective_events(events) if known is None or e.card in known]
    standing.sort(key=lambda e: e.ts)
    states: dict[str, CardState] = {}
    memory: dict[str, fsrs.Card] = {}
    for event in standing:
        state = states.setdefault(event.card, CardState(card=event.card))
        ts = event.ts.astimezone(timezone.utc)
        if event.event in ANSWERS:
            grade = _grade(event)
            card = _review(scheduler, memory.get(event.card), grade, ts)
            memory[event.card] = card
            state.due = card.due
            state.answers += 1
            state.correct += grade >= 2
            state.last_grade = grade
            state.total_secs += float(event.data["secs"])
            state.last_seen = ts
            if state.first_seen is None:
                state.first_seen = ts
            state.answered_at.append(ts)
        elif event.event in ("suspend", "unsuspend"):
            state.suspended = event.event == "suspend"
        elif event.event in ("flag", "unflag"):
            state.flagged = event.event == "flag"
    return states


def interval_preview(events: list[Event], card: str, now: datetime) -> dict[int, timedelta]:
    """Grade 1-4 → how long until `card` would next be due if that grade were
    given at `now`. The card's standing history is replayed exactly as
    `replay` does it, so the preview is the interval the grade will give."""
    scheduler = _scheduler()
    at = now.astimezone(timezone.utc)
    history = sorted(
        (e for e in effective_events(events) if e.card == card and e.event in ANSWERS),
        key=lambda e: e.ts,
    )
    memory: fsrs.Card | None = None
    for event in history:
        memory = _review(scheduler, memory, _grade(event), event.ts.astimezone(timezone.utc))
    # `review_card` copies the card it is given, so one memory serves all four.
    return {grade: _review(scheduler, memory, grade, at).due - at for grade in (1, 2, 3, 4)}


def new_allowance(remaining_new: int, today: date, exam_date: date | None, buffer_days: int) -> int:
    """How many new cards to introduce today, so the remainder is done
    `buffer_days` before the exam."""
    if exam_date is None:
        return min(remaining_new, DEFAULT_NEW_PER_DAY)
    days_left = (exam_date - today).days - buffer_days
    if days_left <= 0:
        return remaining_new
    return ceil(remaining_new / days_left)


def _local_date(when: datetime) -> date:
    return when.astimezone().date()


def _is_due(state: CardState | None, now: datetime) -> bool:
    return (
        state is not None
        and not state.suspended
        and not state.is_new
        and state.due is not None
        and state.due <= now
    )


def _is_new(state: CardState | None) -> bool:
    return state is None or (state.is_new and not state.suspended)


def allowance_cards(cards: list[dict], approved_notes: set[str], settings: Settings) -> list[dict]:
    """The cards the new-card allowance spreads: approved notes' cards at the
    chosen level. Nothing else is introduced by Continue, so nothing else
    answered today uses the allowance up."""
    return [
        c
        for c in cards
        if c.get("level") is not None and c.get("level") == settings.level and c.get("note") in approved_notes
    ]


def _queue_parts(
    cards: list[dict], states: dict[str, CardState], approved_notes: set[str], settings: Settings, now: datetime
) -> tuple[list[str], list[str]]:
    due = [c["id"] for c in cards if _is_due(states.get(c["id"]), now)]
    due.sort(key=lambda card: states[card].due)
    covered = allowance_cards(cards, approved_notes, settings)
    eligible = [c["id"] for c in covered if _is_new(states.get(c["id"]))]
    day = _local_date(now)
    introduced_today = sum(
        1
        for c in covered
        if (s := states.get(c["id"])) is not None and s.first_seen is not None and _local_date(s.first_seen) == day
    )
    allowance = new_allowance(
        len(eligible) + introduced_today, day, settings.exam_date, settings.new_cards_done_days_before_exam
    )
    return due, eligible[: max(0, allowance - introduced_today)]


def continue_queue(
    cards: list[dict], states: dict[str, CardState], approved_notes: set[str], settings: Settings, now: datetime
) -> list[str]:
    """Card ids for Continue: due cards, most overdue first, then today's
    new cards from approved notes at the chosen level, in catalogue order."""
    due, new = _queue_parts(cards, states, approved_notes, settings, now)
    return due + new


def practice_queue(card_ids: list[str], states: dict[str, CardState], now: datetime) -> list[str]:
    """Every non-suspended card given: due ones, most overdue first; then new
    ones in the given order; then the rest by due date."""
    due = sorted((c for c in card_ids if _is_due(states.get(c), now)), key=lambda c: states[c].due)
    new = [c for c in card_ids if _is_new(states.get(c))]
    rest = [
        c
        for c in card_ids
        if (s := states.get(c)) is not None and not s.suspended and not s.is_new and not _is_due(s, now)
    ]
    rest.sort(key=lambda c: states[c].due)
    return due + new + rest


@dataclass
class Today:
    due: int
    new: int
    done: int

    @property
    def target(self) -> int:
        return self.due + self.new + self.done


def today(
    cards: list[dict], states: dict[str, CardState], approved_notes: set[str], settings: Settings, now: datetime
) -> Today:
    """Today's counts: what Continue holds, and the answers already given."""
    due, new = _queue_parts(cards, states, approved_notes, settings, now)
    day = _local_date(now)
    done = sum(
        1
        for c in cards
        if (s := states.get(c["id"])) is not None
        for when in s.answered_at
        if _local_date(when) == day
    )
    return Today(due=len(due), new=len(new), done=done)
