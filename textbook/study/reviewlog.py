"""The review log, `_meta/reviews.jsonl`: the one file of study state.

Scheduling state is never stored; it is rebuilt from this log at start-up.
So the log is append-only and every line is validated before it is written,
because a bad line would poison every replay after it. One line per event,
written in a single call, so a crash can cut off at most the last line --
and a cut-off last line is ignored on read rather than refusing to start.
A malformed line anywhere else is damage, and is reported by its number.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

REVIEWS_PATH = Path("_meta") / "reviews.jsonl"
EVENTS = ("review", "essay", "undo", "suspend", "unsuspend", "flag", "unflag", "grill")
ANSWERS = ("review", "essay")
MARKERS = ("self", "ai")


class ReviewLogError(ValueError):
    pass


@dataclass(frozen=True)
class Event:
    ts: datetime
    card: str
    event: str
    data: dict


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _check_non_negative(event: str, data: dict, key: str) -> None:
    # Infinity and NaN are refused: JSON cannot hold them, and every sum and
    # rounding of the times on Home would break on them.
    if not _is_number(data[key]) or not math.isfinite(data[key]) or data[key] < 0:
        raise ReviewLogError(f"{event}: {key} must be a finite number of at least 0, got {data[key]!r}")


def _check_session(event: str, data: dict) -> None:
    if not isinstance(data["session"], str) or not data["session"]:
        raise ReviewLogError(f"{event}: session must be a non-empty string, got {data['session']!r}")


_REQUIRED = {
    "review": ("grade", "secs", "session"),
    "essay": ("points", "marks", "max", "secs", "allowed_secs", "session", "marker", "answer"),
    # An explanation of one outcome, marked against its note's key points.
    # `card` holds the outcome id; `points` one verdict per key point (0
    # missed, 1 partial, 2 hit); `followup` whether this line is the same
    # explanation marked again after the follow-up question.
    "grill": ("points", "passed", "secs", "answer", "followup"),
}


def _validate(card: object, event: object, data: dict) -> None:
    """Raise `ReviewLogError` unless this is an event the log may hold."""
    if not isinstance(card, str) or not card:
        raise ReviewLogError(f"card must be a non-empty string, got {card!r}")
    if event not in EVENTS:
        raise ReviewLogError(f"unknown event {event!r} for card {card}; expected one of {', '.join(EVENTS)}")
    required = _REQUIRED.get(event, ())
    missing = [key for key in required if key not in data]
    if missing:
        raise ReviewLogError(f"{event} for card {card} needs {', '.join(missing)}")
    extra = sorted(set(data) - set(required))
    if extra:
        raise ReviewLogError(f"{event} for card {card} does not take {', '.join(extra)}")
    if event == "review":
        if not _is_int(data["grade"]) or not 1 <= data["grade"] <= 4:
            raise ReviewLogError(f"review for card {card}: grade must be 1-4, got {data['grade']!r}")
        _check_non_negative(event, data, "secs")
        _check_session(event, data)
    elif event == "essay":
        points = data["points"]
        if not isinstance(points, list) or not all(_is_int(p) and p >= 0 for p in points):
            raise ReviewLogError(f"essay for card {card}: points must be a list of whole numbers, got {points!r}")
        if not _is_int(data["max"]) or data["max"] < 1:
            raise ReviewLogError(f"essay for card {card}: max must be a positive whole number, got {data['max']!r}")
        if not _is_int(data["marks"]) or not 0 <= data["marks"] <= data["max"]:
            raise ReviewLogError(f"essay for card {card}: marks must be a whole number from 0 to {data['max']}, got {data['marks']!r}")
        _check_non_negative(event, data, "secs")
        _check_non_negative(event, data, "allowed_secs")
        _check_session(event, data)
        if data["marker"] not in MARKERS:
            raise ReviewLogError(f"essay for card {card}: marker must be self or ai, got {data['marker']!r}")
        if not isinstance(data["answer"], str):
            raise ReviewLogError(f"essay for card {card}: answer must be text, got {data['answer']!r}")
    elif event == "grill":
        points = data["points"]
        if not isinstance(points, list) or not points or not all(_is_int(p) and 0 <= p <= 2 for p in points):
            raise ReviewLogError(f"grill for {card}: points must be a list of 0, 1 or 2, got {points!r}")
        for key in ("passed", "followup"):
            if not isinstance(data[key], bool):
                raise ReviewLogError(f"grill for {card}: {key} must be true or false, got {data[key]!r}")
        _check_non_negative(event, data, "secs")
        if not isinstance(data["answer"], str):
            raise ReviewLogError(f"grill for {card}: answer must be text, got {data['answer']!r}")


def _format_ts(when: datetime) -> str:
    if when.tzinfo is None:
        raise ReviewLogError(f"time {when.isoformat()} has no time zone")
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _drop_cut_off_tail(path: Path) -> None:
    """Cut a log back to its last whole line before anything is appended.

    A crash mid-write leaves a last line with no newline. `read_events`
    ignores it, but appending after it would glue the next answer onto the
    fragment: that answer would be lost, and the line after it would turn the
    fragment into a malformed line in the middle of the file, which refuses
    to load. The fragment carries nothing, so it goes.
    """
    if not path.is_file():
        return
    data = path.read_bytes()
    if not data or data.endswith(b"\n"):
        return
    with path.open("r+b") as f:
        f.truncate(data.rfind(b"\n") + 1)


def append_event(root: Path, card: str, event: str, *, now: datetime | None = None, **data) -> Event:
    """Validate one event, then append it to the log as one line."""
    _validate(card, event, data)
    ts = _format_ts(now if now is not None else datetime.now(timezone.utc))
    line = json.dumps(
        {"ts": ts, "card": card, "event": event, **data}, sort_keys=True, ensure_ascii=False, allow_nan=False
    )
    path = root / REVIEWS_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    _drop_cut_off_tail(path)
    with path.open("a", encoding="utf-8", newline="\n") as f:
        f.write(line + "\n")
    return Event(ts=_parse_ts(ts), card=card, event=event, data=dict(data))


def _parse_ts(text: object) -> datetime:
    if not isinstance(text, str):
        raise ReviewLogError(f"ts must be a string, got {text!r}")
    try:
        when = datetime.fromisoformat(text)
    except ValueError:
        raise ReviewLogError(f"ts {text!r} is not an ISO 8601 time") from None
    if when.tzinfo is None:
        raise ReviewLogError(f"ts {text!r} has no time zone")
    return when.astimezone(timezone.utc)


def _parse_line(raw: bytes) -> Event:
    try:
        obj = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise ReviewLogError(f"not a JSON object: {e}") from None
    if not isinstance(obj, dict):
        raise ReviewLogError("not a JSON object")
    for key in ("ts", "card", "event"):
        if key not in obj:
            raise ReviewLogError(f"missing {key}")
    ts = _parse_ts(obj.pop("ts"))
    card = obj.pop("card")
    event = obj.pop("event")
    # Before the settings were bounded, an essay could be logged with an
    # allowance of Infinity. The essay itself is sound, so the line is kept
    # with no allowance recorded (0), which Home reads as "use the per-card
    # target". Any other number that is not finite is damage, as ever.
    if event == "essay" and _is_number(obj.get("allowed_secs")) and not math.isfinite(obj["allowed_secs"]):
        obj["allowed_secs"] = 0
    _validate(card, event, obj)
    return Event(ts=ts, card=card, event=event, data=obj)


def read_events(root: Path) -> list[Event]:
    """Every event in the log, in file order. No log is an empty one."""
    path = root / REVIEWS_PATH
    if not path.is_file():
        return []
    lines = path.read_bytes().split(b"\n")
    if lines and lines[-1] == b"":
        lines.pop()
    events: list[Event] = []
    for number, raw in enumerate(lines, start=1):
        try:
            events.append(_parse_line(raw.rstrip(b"\r")))
        except ReviewLogError as e:
            if number == len(lines):
                break  # cut off by a crash mid-write
            raise ReviewLogError(f"{REVIEWS_PATH.as_posix()} line {number}: {e}") from None
    return events


def effective_events(events: list[Event]) -> list[Event]:
    """The events with each `undo` applied: it removes the most recent earlier
    answer (`review` or `essay`) for the same card that is still standing.
    The `undo` lines themselves are dropped."""
    kept: list[Event] = []
    for event in events:
        if event.event != "undo":
            kept.append(event)
            continue
        for i in range(len(kept) - 1, -1, -1):
            if kept[i].card == event.card and kept[i].event in ANSWERS:
                del kept[i]
                break
    return kept


def essay_grade(marks: int, max_marks: int) -> int:
    """An essay result as a scheduling grade, by its share of the marks:
    under 40% Again, under 60% Hard, under 85% Good, otherwise Easy."""
    if max_marks < 1:
        raise ReviewLogError(f"an essay's maximum marks must be positive, got {max_marks}")
    share = marks / max_marks
    if share < 0.40:
        return 1
    if share < 0.60:
        return 2
    if share < 0.85:
        return 3
    return 4
