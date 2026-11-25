"""The review log: `_meta/reviews.jsonl`, append-only, one event per line."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from textbook.study.reviewlog import (
    REVIEWS_PATH,
    ReviewLogError,
    append_event,
    effective_events,
    essay_grade,
    read_events,
)

NOW = datetime(2026, 11, 17, 9, 30, 15, 123456, tzinfo=timezone.utc)


def review(root, card, grade, now, session="s1"):
    return append_event(root, card, "review", now=now, grade=grade, secs=12.5, session=session)


def test_append_then_read_round_trips(tmp_path):
    review(tmp_path, "a-01", 3, NOW)
    append_event(
        tmp_path, "b-01", "essay", now=NOW + timedelta(minutes=1),
        points=[0, 1], marks=4, max=4, secs=400, allowed_secs=480,
        session="s1", marker="self", answer="Le courant — the stream moves the water.",
    )
    append_event(tmp_path, "a-01", "flag", now=NOW + timedelta(minutes=2))

    lines = (tmp_path / REVIEWS_PATH).read_text(encoding="utf-8").split("\n")
    assert lines[-1] == ""
    assert lines[0].startswith('{"card": "a-01", "event": "review", "grade": 3')
    assert '"ts": "2026-11-17T09:30:15Z"' in lines[0]
    assert "—" in lines[1]

    events = read_events(tmp_path)
    assert [(e.card, e.event) for e in events] == [("a-01", "review"), ("b-01", "essay"), ("a-01", "flag")]
    assert events[0].ts == datetime(2026, 11, 17, 9, 30, 15, tzinfo=timezone.utc)
    assert events[0].data == {"grade": 3, "secs": 12.5, "session": "s1"}
    assert events[1].data["answer"] == "Le courant — the stream moves the water."
    assert events[2].data == {}


def test_append_refuses_a_bad_grade_and_writes_nothing(tmp_path):
    with pytest.raises(ReviewLogError, match="grade"):
        review(tmp_path, "a-01", 5, NOW)
    assert not (tmp_path / REVIEWS_PATH).exists()

    review(tmp_path, "a-01", 3, NOW)
    before = (tmp_path / REVIEWS_PATH).read_bytes()
    with pytest.raises(ReviewLogError):
        review(tmp_path, "a-01", 5, NOW)
    with pytest.raises(ReviewLogError):
        append_event(tmp_path, "a-01", "shrug", now=NOW)
    with pytest.raises(ReviewLogError):
        append_event(tmp_path, "a-01", "essay", now=NOW, points=[0], marks=1, max=2,
                     secs=1, allowed_secs=2, session="s", marker="robot", answer="x")
    assert (tmp_path / REVIEWS_PATH).read_bytes() == before


def test_cut_off_last_line_is_ignored(tmp_path):
    review(tmp_path, "a-01", 3, NOW)
    review(tmp_path, "a-02", 1, NOW)
    with (tmp_path / REVIEWS_PATH).open("a", encoding="utf-8", newline="") as f:
        f.write('{"ts": "2026-')
    assert len(read_events(tmp_path)) == 2


def test_malformed_middle_line_names_its_number(tmp_path):
    review(tmp_path, "a-01", 3, NOW)
    with (tmp_path / REVIEWS_PATH).open("a", encoding="utf-8", newline="") as f:
        f.write("not json\n")
    review(tmp_path, "a-02", 3, NOW)
    with pytest.raises(ReviewLogError, match="line 2"):
        read_events(tmp_path)


def test_read_with_no_file_is_empty(tmp_path):
    assert read_events(tmp_path) == []


def test_undo_cancels_the_latest_answer_for_that_card_only(tmp_path):
    review(tmp_path, "a", 1, NOW)
    review(tmp_path, "b", 2, NOW + timedelta(seconds=1))
    review(tmp_path, "a", 3, NOW + timedelta(seconds=2))
    append_event(tmp_path, "a", "undo", now=NOW + timedelta(seconds=3))
    kept = effective_events(read_events(tmp_path))
    assert [(e.card, e.data["grade"]) for e in kept] == [("a", 1), ("b", 2)]

    # a second undo reaches the next answer back, not the one already undone
    append_event(tmp_path, "a", "undo", now=NOW + timedelta(seconds=4))
    kept = effective_events(read_events(tmp_path))
    assert [(e.card, e.data["grade"]) for e in kept] == [("b", 2)]


def test_essay_grade_thresholds():
    assert essay_grade(3, 10) == 1
    assert essay_grade(4, 10) == 2
    assert essay_grade(6, 10) == 3
    assert essay_grade(8, 10) == 3
    assert essay_grade(9, 10) == 4
    assert essay_grade(0, 4) == 1


# -- review fixes: no number the JSON cannot hold -----------------------------------


def _essay(root, **override):
    data = dict(points=[0], marks=1, max=2, secs=10, allowed_secs=240, session="s", marker="self", answer="x")
    data.update(override)
    return append_event(root, "e-01", "essay", now=NOW, **data)


@pytest.mark.parametrize("field,value", [
    ("allowed_secs", float("inf")), ("allowed_secs", float("nan")), ("secs", float("inf")), ("secs", float("nan")),
])
def test_append_refuses_a_number_that_is_not_finite(tmp_path, field, value):
    with pytest.raises(ReviewLogError, match=field):
        _essay(tmp_path, **{field: value})
    with pytest.raises(ReviewLogError, match="secs"):
        append_event(tmp_path, "a-01", "review", now=NOW, grade=3, secs=float("inf"), session="s")
    assert not (tmp_path / REVIEWS_PATH).exists()


def test_a_logged_infinite_allowance_reads_as_none_recorded(tmp_path):
    """A log written before the bound holds `"allowed_secs": Infinity`. The
    essay itself is sound, so the line is kept, with no allowance recorded."""
    _essay(tmp_path)
    path = tmp_path / REVIEWS_PATH
    good = path.read_text(encoding="utf-8")
    path.write_text(good.replace('"allowed_secs": 240', '"allowed_secs": Infinity') + good, encoding="utf-8")
    events = read_events(tmp_path)
    assert [e.data["allowed_secs"] for e in events] == [0, 240]


def test_a_logged_infinite_time_taken_is_damage(tmp_path):
    review(tmp_path, "a-01", 3, NOW)
    path = tmp_path / REVIEWS_PATH
    good = path.read_text(encoding="utf-8")
    path.write_text(good.replace('"secs": 12.5', '"secs": Infinity') + good, encoding="utf-8")
    with pytest.raises(ReviewLogError, match="line 1"):
        read_events(tmp_path)
