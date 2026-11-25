"""Home and settings: the exam countdown, today's target and the coverage table.

Home is the page opened at the start of every sitting, so it must render
whatever state the vault is in: no exam date, a date already past, a level
the taxonomy no longer holds, a deck emptied by one malformed card. Each of
those is said on the page in words, never a 500, because a page that will
not open cannot tell the owner what to fix.

Every number here is derived from the state's tree, cards and review log;
nothing is counted twice or kept anywhere else. Settings are the one thing
this router writes, through `StudyState.save_settings`, and only after the
whole form has validated.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import ValidationError

from textbook.study import catalogue, schedule
from textbook.study.catalogue import CatalogueError, Node
from textbook.study.reviewlog import ANSWERS, effective_events
from textbook.study.routes_practice import duration_words
from textbook.study.settings import MAX_DAYS_BEFORE_EXAM, MAX_MINUTES_PER_MARK, MAX_SECONDS_PER_CARD, Settings
from textbook.study.web import page, templates

router = APIRouter()


# -- coverage rows ------------------------------------------------------------


@dataclass
class Row:
    """One line of the coverage table, ready for the template."""

    id: str
    kind: str
    title: str
    depth: int
    ancestors: str
    expandable: bool
    notes_reviewed: int
    notes_total: int
    cards_seen: int
    cards_total: int
    accuracy: int | None
    fill: float | None
    #: Mean seconds per standing answer under the row; None with no answers.
    avg_secs: float | None
    read_href: str
    practice_href: str


def _read_href(state, node: Node) -> str:
    """Where Read goes: the node's own page when it has a note, else its
    place in the Library."""
    # An outcome always has a page: without a note it says there is nothing yet.
    if node.kind == "outcome" or (node.kind == "unit" and state.note(node.id) is not None):
        return f"/note/{node.id}"
    # The whole level is the Library itself: its top, not an anchor.
    if node.kind == "level":
        return "/library"
    return f"/library#{node.id}"


def _avg_secs_under(state, node: Node) -> float | None:
    """Mean seconds per answer over the cards under `node`, from the replayed
    states, so an undone answer and a deleted card count for nothing."""
    answers = 0
    secs = 0.0
    for card_id in catalogue.cards_under(node):
        card = state.states.get(card_id)
        if card is not None and card.answers:
            answers += card.answers
            secs += card.total_secs
    return secs / answers if answers else None


def _row(state, node: Node, answered: dict, depth: int, ancestors: list[str]) -> Row:
    cov = catalogue.coverage(node, answered)
    touched = cov.answers > 0
    accuracy = cov.accuracy
    return Row(
        id=node.id,
        kind=node.kind,
        title=node.title,
        depth=depth,
        ancestors=" ".join(ancestors),
        expandable=node.kind in ("topic", "unit") and bool(node.children),
        notes_reviewed=cov.notes_reviewed,
        notes_total=cov.notes_total,
        cards_seen=cov.cards_seen,
        cards_total=cov.cards_total,
        accuracy=None if accuracy is None else round(accuracy * 100),
        fill=(cov.cards_seen / cov.cards_total) if touched and cov.cards_total else None,
        avg_secs=_avg_secs_under(state, node) if touched else None,
        read_href=_read_href(state, node),
        practice_href=f"/practice/{node.id}",
    )


def _ancestry(tree: Node, node_id: str) -> list[str] | None:
    """The ids from the root down to (not including) `node_id`."""
    if tree.id == node_id:
        return []
    for child in tree.children:
        below = _ancestry(child, node_id)
        if below is not None:
            return [tree.id, *below]
    return None


# -- the numbers on Home ------------------------------------------------------


def _local_today(now: datetime) -> date:
    return now.astimezone().date()


def _countdown(exam_date: date | None, today: date) -> dict:
    if exam_date is None:
        return {"state": "unset"}
    days = (exam_date - today).days
    if days < 0:
        return {"state": "past", "date": exam_date, "days": -days}
    return {"state": "ahead", "date": exam_date, "days": days}


def _recent_answers(events, now: datetime, days: int) -> list:
    since = now - timedelta(days=days)
    return [e for e in effective_events(events) if e.event in ANSWERS and e.ts >= since]


#: No answer is counted as taking longer than a day. The log refuses a time
#: that is not finite, but a huge finite one would still overflow a sum.
_MAX_ANSWER_SECS = 86400.0


def _logged_secs(value) -> float:
    return min(float(value), _MAX_ANSWER_SECS)


def _average_secs(events, now: datetime, days: int) -> float | None:
    """Mean seconds per answer over the last `days` days, undone answers out."""
    secs = [_logged_secs(e.data["secs"]) for e in _recent_answers(events, now, days)]
    return sum(secs) / len(secs) if secs else None


def _pace(events, now: datetime, days: int, seconds_per_card: int) -> dict | None:
    """The last `days` days' mean time per answer against the mean target.

    An ordinary card's target is the seconds-per-card setting; an essay's is
    the time it was allowed, as logged with it. Comparing the two means keeps
    a week with one long essay from reading as a slow week of cards.
    """
    answers = _recent_answers(events, now, days)
    if not answers:
        return None
    secs = sum(_logged_secs(e.data["secs"]) for e in answers) / len(answers)
    targets = [
        _logged_secs(e.data.get("allowed_secs") or seconds_per_card) if e.event == "essay"
        else _logged_secs(seconds_per_card)
        for e in answers
    ]
    target = sum(targets) / len(targets)
    gap = round(secs) - round(target)
    return {"secs": secs, "target": target, "gap": abs(gap), "over": gap > 0,
            "target_words": duration_words(target), "gap_words": duration_words(abs(gap))}


def _target_why(cards: list[dict], states: dict, approved: set[str], settings: Settings, now: datetime) -> dict:
    """The numbers behind today's new-card allowance, for the line under Today.

    The sentence calls its total "approved cards left", so it counts only
    those: approved cards at the chosen level not yet introduced and not
    suspended, plus the approved ones first answered today (today's share of
    the spread still includes them). A draft card practised today is not an
    approved card and is left out, and the daily figure is the same
    `schedule.new_allowance` applied to that total.
    """
    day = _local_today(now)
    # The same cards `schedule` spreads, so this line and Continue agree.
    approved_cards = schedule.allowance_cards(cards, approved, settings)
    eligible = 0
    suspended_new = 0
    introduced_today = 0
    for card in approved_cards:
        s = states.get(card["id"])
        if s is None or s.is_new:
            if s is not None and s.suspended:
                suspended_new += 1
            else:
                eligible += 1
        elif s.first_seen is not None and s.first_seen.astimezone().date() == day:
            introduced_today += 1
    left = eligible + introduced_today
    allowance = schedule.new_allowance(left, day, settings.exam_date, settings.new_cards_done_days_before_exam)
    days = None
    if settings.exam_date is not None:
        days = (settings.exam_date - day).days - settings.new_cards_done_days_before_exam
    if not approved_cards:
        kind = "none_approved"
    elif eligible == 0 and suspended_new:
        kind = "rest_suspended"
    elif eligible == 0:
        kind = "all_introduced"
    elif days is None:
        kind = "no_date"
    elif days <= 0:
        kind = "finish_reached"
    else:
        kind = "spread"
    return {
        "kind": kind,
        "left": left,
        "suspended": suspended_new,
        "allowance": allowance,
        "days": days,
        "default": schedule.DEFAULT_NEW_PER_DAY,
        # Whether the reviewed-note gate is on: the sentence names it only then.
        "gated": settings.new_cards_from != "all",
        "buffer": settings.new_cards_done_days_before_exam,
    }


#: The window "this week's pace" is measured over, in local calendar days.
PACE_DAYS = 7


@dataclass
class Projection:
    """Cards seen so far, this week's rate of new ones, and where that rate
    lands by the cutoff for new cards: the exam date less the days new cards
    are to be done before it, the same date the daily target spreads them up
    to. `kind` names the sentence Home says about it."""

    kind: str
    total: int
    seen: int
    #: Cards first seen in the last `PACE_DAYS` local days, today included.
    week_new: int
    per_day: float
    today: date
    exam_date: date | None
    #: Days to the exam date.
    days_left: int | None
    #: The days new cards are to be done before the exam, and the date that
    #: makes: the verdict measures against it. None with no exam date or one
    #: already past.
    buffer_days: int
    cutoff: date | None
    days_to_cutoff: int | None
    #: Cards seen by the cutoff at this week's rate, capped at `total`; None
    #: with no exam date, one already past, or a cutoff already come.
    projected: int | None
    share: float | None
    #: Whole per cent, rounded down so a level not quite covered never reads 100%.
    percent: int | None
    seen_percent: int
    needed_per_day: int | None
    spare_days: int | None
    #: (local date, cards seen by the end of it) from the first answer to today.
    series: list[tuple[date, int]]


def _ceil_div(a: int, b: int) -> int:
    return -(-a // b)


def seen_projection(events, cards: list[dict], level: int, exam_date: date | None, now: datetime,
                    buffer_days: int = 0) -> Projection:
    """How many of `level`'s cards have been seen, and how many will have been
    by the cutoff, `buffer_days` before `exam_date`, if new cards keep coming
    at this week's rate.

    Only standing answers count (an undone one never happened), and only to
    cards that exist at this level now: an answer to another level's card,
    or to a card since deleted, moves nothing. A card is seen on the local
    day of its first standing answer. The week is the last `PACE_DAYS` local
    days with today, and a day with no new card counts as zero.
    """
    ids = {c["id"] for c in cards if c.get("id") and c.get("level") is not None and c.get("level") == level}
    total = len(ids)
    today = _local_today(now)
    first: dict[str, date] = {}
    for event in sorted(effective_events(events), key=lambda e: e.ts):
        if event.event in ANSWERS and event.card in ids and event.card not in first:
            first[event.card] = event.ts.astimezone().date()
    seen = len(first)
    week_start = today - timedelta(days=PACE_DAYS - 1)
    week_new = sum(1 for day in first.values() if week_start <= day <= today)
    per_day = week_new / PACE_DAYS

    series: list[tuple[date, int]] = []
    if first:
        by_day: dict[date, int] = {}
        for day in first.values():
            by_day[day] = by_day.get(day, 0) + 1
        day, running = min(by_day), 0
        while day <= today:
            running += by_day.get(day, 0)
            series.append((day, running))
            day += timedelta(days=1)

    days_left = None if exam_date is None else (exam_date - today).days
    cutoff: date | None = None
    to_cutoff: int | None = None
    if days_left is not None and days_left >= 0:
        to_cutoff = days_left - buffer_days
        cutoff = today + timedelta(days=to_cutoff)
    remaining = total - seen
    projected: int | None = None
    needed = None
    spare = None
    if to_cutoff is not None and to_cutoff >= 0:
        # Integer arithmetic: seen + week_new/7 * days, floored, never past the total.
        projected = min(total, seen + (week_new * to_cutoff) // PACE_DAYS)
    if to_cutoff is not None and to_cutoff > 0 and remaining > 0:
        needed = _ceil_div(remaining, to_cutoff)

    # A past exam date is said before anything else about the cards: the
    # owner needs to know the date wants changing even with every card seen.
    if total == 0:
        kind, projected = "no_cards", 0
    elif days_left is not None and days_left < 0:
        kind = "past"
    elif remaining == 0:
        kind, projected = "all_seen", total
        spare = to_cutoff if to_cutoff is not None and to_cutoff > 0 else None
    elif days_left is None:
        kind = "no_date"
    elif days_left == 0:
        kind = "exam_today"
    elif to_cutoff is not None and to_cutoff <= 0:
        kind, projected = "cutoff_reached", None
    elif week_new == 0:
        kind = "idle"
    elif week_new * to_cutoff >= remaining * PACE_DAYS:
        kind = "enough"
        spare = to_cutoff - _ceil_div(remaining * PACE_DAYS, week_new)
    else:
        kind = "short"

    return Projection(
        kind=kind, total=total, seen=seen, week_new=week_new, per_day=per_day, today=today,
        exam_date=exam_date, days_left=days_left, buffer_days=buffer_days, cutoff=cutoff,
        days_to_cutoff=to_cutoff, projected=projected,
        share=(projected / total if total else 0.0) if projected is not None else None,
        percent=(projected * 100 // total if total else 0) if projected is not None else None,
        seen_percent=seen * 100 // total if total else 0,
        needed_per_day=needed, spare_days=spare, series=series,
    )


# The chart's frame, in SVG user units; it scales to the box it is put in.
_CW, _CH = 240.0, 96.0
_PAD_L, _PAD_R, _PAD_T, _PAD_B = 4.0, 4.0, 14.0, 16.0


def _pace_chart(p: Projection) -> dict | None:
    """Coordinates for the small chart beside the verdict: cards seen from
    the first answer to today (solid), this week's rate carried on to the
    cutoff for new cards (dashed), and a rule at the level's total. Numbers only: the
    template draws them. None when there is no line to draw."""
    if p.total == 0 or not p.series:
        return None
    start = p.series[0][0]
    ahead = p.cutoff is not None and p.days_to_cutoff is not None and p.days_to_cutoff > 0 and p.projected is not None
    end = p.cutoff if ahead else p.today
    span = max((end - start).days, 1)

    def x(day: date) -> float:
        return round(_PAD_L + (day - start).days / span * (_CW - _PAD_L - _PAD_R), 1)

    def y(count: float) -> float:
        return round(_PAD_T + (1 - count / p.total) * (_CH - _PAD_T - _PAD_B), 1)

    points = " ".join(f"{x(day)},{y(n)}" for day, n in p.series)
    chart = {
        "w": _CW, "h": _CH,
        "seen": points,
        "now": (x(p.today), y(p.seen)),
        "total_y": y(p.total),
        "left": _PAD_L, "right": _CW - _PAD_R, "base_y": _CH - _PAD_B,
        "start": start, "end": end,
        "projected": None,
    }
    if ahead and p.kind != "all_seen":
        # The rate carried on reaches the total before the cutoff when the pace
        # is enough: the dashed line stops there, on the total's rule, so its
        # slope stays this week's rate.
        stop, at = end, p.projected
        if p.kind == "enough":
            days = _ceil_div((p.total - p.seen) * PACE_DAYS, p.week_new)
            stop, at = min(end, p.today + timedelta(days=days)), p.total
        chart["projected"] = (x(p.today), y(p.seen), x(stop), y(at))
    return chart


def _level_title(levels: list[tuple[int, str]], number: int) -> str | None:
    return next((title for n, title in levels if n == number), None)


# -- routes -------------------------------------------------------------------


@router.get("/", response_class=HTMLResponse)
def home(request: Request) -> HTMLResponse:
    state = request.app.state.study
    settings = state.settings
    now = datetime.now(timezone.utc)
    levels = state.common.get("levels") or []
    context: dict = {
        "nav": "home",
        "level_number": settings.level,
        "level_title": _level_title(levels, settings.level),
        "card_problems": state.card_problems,
        "countdown": _countdown(settings.exam_date, _local_today(now)),
        "avg7": _average_secs(state.events, now, 7),
        "avg30": _average_secs(state.events, now, 30),
        "duration_words": duration_words,
        "pace7": _pace(state.events, now, 7, settings.seconds_per_card),
        "pace30": _pace(state.events, now, 30, settings.seconds_per_card),
        "seconds_per_card": settings.seconds_per_card,
        "tree_error": None,
        "target": None,
        "projection": None,
        "pace_chart": None,
        "rows": [],
    }
    try:
        tree = state.tree()
    except CatalogueError as e:
        context["tree_error"] = str(e)
        return page(request, "home.html", **context)

    approved = state.approved()
    today = schedule.today(state.cards, state.states, approved, settings, now)
    context["target"] = {
        "done": today.done,
        "target": today.target,
        "due": today.due,
        "new": today.new,
        "fill": (today.done / today.target) if today.target else 0.0,
        "why": _target_why(state.cards, state.states, approved, settings, now),
    }
    projection = seen_projection(state.events, state.cards, settings.level, settings.exam_date, now,
                                 settings.new_cards_done_days_before_exam)
    context["projection"] = projection
    context["pace_chart"] = _pace_chart(projection)
    answered = state.answered()
    rows = [_row(state, tree, answered, 0, [])]
    rows[0].expandable = False
    rows += [_row(state, topic, answered, 1, [tree.id]) for topic in tree.children]
    context["rows"] = rows
    context["level_title"] = context["level_title"] or tree.title
    return page(request, "home.html", **context)


@router.get("/coverage/{node_id}", response_class=HTMLResponse)
def coverage_rows(request: Request, node_id: str) -> HTMLResponse:
    state = request.app.state.study
    try:
        tree = state.tree()
    except CatalogueError:
        raise HTTPException(status_code=404) from None
    node = catalogue.find(tree, node_id)
    if node is None or node.kind == "level":
        raise HTTPException(status_code=404)
    ancestors = [*(_ancestry(tree, node_id) or []), node.id]
    answered = state.answered()
    rows = [_row(state, child, answered, len(ancestors), ancestors) for child in node.children]
    return templates.TemplateResponse(request, "_coverage_rows.html",
                                      {"request": request, "rows": rows, "duration_words": duration_words})


# -- settings -----------------------------------------------------------------

_FIELDS = ("exam_date", "level", "minutes_per_mark", "new_cards_done_days_before_exam", "seconds_per_card", "theme",
           "new_cards_from")

#: A card meant to take more than an hour is a typing slip.
_MAX_SECONDS_PER_CARD = MAX_SECONDS_PER_CARD


def _settings_page(request: Request, values: dict, error: str | None = None, saved: bool = False,
                   status: int = 200) -> HTMLResponse:
    response = page(request, "settings.html", nav="settings", values=values, error=error, saved=saved)
    response.status_code = status
    return response


def _values_of(settings: Settings) -> dict:
    return {
        "exam_date": settings.exam_date.isoformat() if settings.exam_date else "",
        "level": str(settings.level),
        "minutes_per_mark": f"{settings.minutes_per_mark:g}",
        "new_cards_done_days_before_exam": str(settings.new_cards_done_days_before_exam),
        "seconds_per_card": str(settings.seconds_per_card),
        "theme": settings.theme,
        "new_cards_from": settings.new_cards_from,
    }


def _parse_settings(form: dict, levels: list[tuple[int, str]]) -> Settings:
    """The form as `Settings`, or a `ValueError` saying which field is wrong."""
    raw_date = form["exam_date"].strip()
    try:
        exam_date = date.fromisoformat(raw_date) if raw_date else None
    except ValueError:
        raise ValueError(f"The exam date {raw_date!r} is not a date; use the form 2027-02-15.") from None
    try:
        level = int(form["level"])
    except ValueError:
        raise ValueError(f"The level {form['level']!r} is not a number.") from None
    if level not in {n for n, _ in levels}:
        raise ValueError(f"There is no level {level} in the taxonomy.")
    try:
        minutes = float(form["minutes_per_mark"])
    except ValueError:
        raise ValueError(f"Minutes per mark must be a number, not {form['minutes_per_mark']!r}.") from None
    # NaN fails both comparisons, and infinity the second.
    if not 0 < minutes <= MAX_MINUTES_PER_MARK:
        raise ValueError(f"Minutes per mark must be more than 0 and at most {MAX_MINUTES_PER_MARK}.")
    raw_days = form["new_cards_done_days_before_exam"].strip()
    if not (raw_days.isascii() and raw_days.lstrip("-").isdecimal()):
        raise ValueError(
            f"Days before the exam must be a whole number, not {form['new_cards_done_days_before_exam']!r}."
        )
    if raw_days.startswith("-"):
        raise ValueError("Days before the exam cannot be negative.")
    # As for seconds per card: too many digits never reach int().
    digits = raw_days.lstrip("0")
    if len(digits) > len(str(MAX_DAYS_BEFORE_EXAM)) or int(digits or "0") > MAX_DAYS_BEFORE_EXAM:
        raise ValueError(f"Days before the exam must be between 0 and {MAX_DAYS_BEFORE_EXAM}.")
    buffer_days = int(digits or "0")
    raw_secs = form["seconds_per_card"].strip()
    # ASCII digits only, as for the level switch: int() reads other scripts' digits.
    if not (raw_secs.isascii() and raw_secs.isdecimal()):
        raise ValueError(f"Seconds per card must be a whole number, not {form['seconds_per_card']!r}.")
    # A string of digits too long for any value in range never reaches int(),
    # whose own error past 4300 digits would otherwise be shown to the owner.
    digits = raw_secs.lstrip("0")
    if len(digits) > len(str(_MAX_SECONDS_PER_CARD)):
        raise ValueError(f"Seconds per card must be between 1 and {_MAX_SECONDS_PER_CARD}.")
    seconds = int(digits or "0")
    if not 0 < seconds <= _MAX_SECONDS_PER_CARD:
        raise ValueError(f"Seconds per card must be between 1 and {_MAX_SECONDS_PER_CARD}.")
    if form["new_cards_from"] not in ("reviewed", "all"):
        raise ValueError(f"New cards come from reviewed notes or from all notes, not {form['new_cards_from']!r}.")
    try:
        return Settings(
            level=level, exam_date=exam_date, minutes_per_mark=minutes,
            new_cards_done_days_before_exam=buffer_days, seconds_per_card=seconds, theme=form["theme"],
            new_cards_from=form["new_cards_from"],
        )
    except ValidationError:
        raise ValueError(f"The theme must be auto, light or dark, not {form['theme']!r}.") from None


@router.get("/settings", response_class=HTMLResponse)
def settings_form(request: Request, saved: int = 0) -> HTMLResponse:
    return _settings_page(request, _values_of(request.app.state.study.settings), saved=bool(saved))


@router.post("/settings", response_class=HTMLResponse)
async def settings_save(request: Request):
    state = request.app.state.study
    received = await request.form()
    form = {name: str(received.get(name, "")) for name in _FIELDS}
    # A form from before the field existed (a tab left open) keeps the current
    # value rather than failing; a field sent blank is still an error.
    if "seconds_per_card" not in received:
        form["seconds_per_card"] = str(state.settings.seconds_per_card)
    if "new_cards_from" not in received:
        form["new_cards_from"] = state.settings.new_cards_from
    try:
        settings = _parse_settings(form, state.common.get("levels") or [])
    except ValueError as e:
        return _settings_page(request, form, error=str(e), status=400)
    state.save_settings(settings)
    return RedirectResponse("/settings?saved=1", status_code=303)


@router.post("/level/{number}")
def switch_level(request: Request, number: str) -> RedirectResponse:
    state = request.app.state.study
    known = {n for n, _ in state.common.get("levels") or []}
    # ASCII digits only: str.isdigit() admits superscripts int() rejects, and
    # int() itself reads Arabic-Indic and full-width digits as numbers.
    if not (number.isascii() and number.isdecimal()) or int(number) not in known:
        raise HTTPException(status_code=404)
    state.save_settings(state.settings.model_copy(update={"level": int(number)}))
    return RedirectResponse(_back(request), status_code=303)


def _back(request: Request) -> str:
    """The page the switch was pressed on, if it is one of ours; else Home."""
    referer = request.headers.get("referer")
    if not referer:
        return "/"
    parts = urlsplit(referer)
    if parts.netloc and parts.netloc != request.url.netloc:
        return "/"
    path = parts.path or "/"
    if not path.startswith("/") or path.startswith("//") or "\\" in path:
        return "/"
    return path + (f"?{parts.query}" if parts.query else "")
