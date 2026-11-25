"""Home and settings: the countdown, today's target, the coverage table, the form.

Home is the page opened every morning, so it must render whatever the state
of the vault: no exam date, a date already past, a deck emptied by one bad
card. The coverage table counts from the same tree the practice queues use,
so the tests drive it through logged reviews, never through hand-set counts.
"""

from __future__ import annotations

import json
import re
import shutil
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from textbook.study.app import create_app
from textbook.study.settings import SETTINGS_PATH, Settings, read_settings, write_settings

FIXTURE = Path(__file__).parent / "fixtures" / "vault"


def _add_second_topic_and_level(root: Path) -> None:
    """A second topic with nothing in it, and a second level, in the copy only."""
    path = root / "_meta" / "taxonomy.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["levels"].append({"number": 1, "title": "Day skipper", "year": 2027})
    data["topics"].append({"code": "SEA", "level": 3, "title": "Seamanship"})
    data["units"].append({
        "id": "L3-SEA-01", "level": 3, "number": 1, "outcomes": ["L3-SEA-01a"],
        "pathway": "coastal", "title": "Anchoring", "topic": "SEA",
    })
    data["outcomes"].append({"id": "L3-SEA-01a", "statement": "Choose an anchorage for the night.", "unit": "L3-SEA-01"})
    data["topics"].append({"code": "BAS", "level": 1, "title": "Basics"})
    data["units"].append({
        "id": "L1-BAS-01", "level": 1, "number": 1, "outcomes": ["L1-BAS-01a"],
        "title": "Knots", "topic": "BAS",
    })
    data["outcomes"].append({"id": "L1-BAS-01a", "statement": "Tie a bowline.", "unit": "L1-BAS-01"})
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


@pytest.fixture
def vault(tmp_path):
    root = tmp_path / "vault"
    shutil.copytree(FIXTURE, root)
    _add_second_topic_and_level(root)
    return root


def _client(root: Path) -> TestClient:
    return TestClient(create_app(root))


@pytest.fixture
def client(vault):
    return _client(vault)


def _local_today() -> date:
    return datetime.now(timezone.utc).astimezone().date()


def _row(html: str, row_id: str) -> str:
    match = re.search(r'<tr[^>]*data-node="' + re.escape(row_id) + r'".*?</tr>', html, re.S)
    assert match, f"no coverage row for {row_id}"
    return match.group(0)


# -- Home ---------------------------------------------------------------------


def test_home_without_an_exam_date_prompts_for_one(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "Coastal skipper" in response.text
    assert "Set the exam date" in response.text
    assert 'href="/practice/continue"' in response.text


def test_home_counts_days_to_the_exam(vault):
    write_settings(vault, Settings(exam_date=_local_today() + timedelta(days=30)))
    response = _client(vault).get("/")
    assert response.status_code == 200
    assert "30 days" in response.text


def test_home_with_a_past_exam_date_still_renders(vault):
    write_settings(vault, Settings(exam_date=_local_today() - timedelta(days=3)))
    response = _client(vault).get("/")
    assert response.status_code == 200
    assert "has passed" in response.text


def test_home_shows_todays_target(client):
    response = client.get("/")
    assert "Today" in response.text
    assert re.search(r'class="progress"[^>]*style="--fill:', response.text)


def test_coverage_counts_a_card_seen_twice_once_with_its_accuracy(client):
    state = client.app.state.study
    card = next(c["id"] for c in state.cards if c["outcome"] == "L3-NAV-01a")
    state.record(card, "review", grade=3, secs=12, session="t")
    state.record(card, "review", grade=1, secs=20, session="t")
    html = client.get("/").text
    row = _row(html, "L3-NAV")
    total = len([c for c in state.cards if (c.get("outcome") or "").startswith("L3-NAV")])
    assert re.search(r">\s*1 / " + str(total) + r"\s*<", row)
    assert "50%" in row
    assert "--fill:" in row
    assert "16 s" in html  # (12 + 20) / 2, over the last 7 days


def test_an_untouched_topic_reads_not_started_with_an_empty_recall(client):
    row = _row(client.get("/").text, "L3-SEA")
    cells = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
    assert "Not started" in cells[2]
    assert "—" not in row
    assert cells[3].strip() == ""
    assert "%" not in row
    assert "--fill" not in row


def test_an_untouched_outcome_in_an_expanded_unit_reads_not_started(client):
    row = _row(client.get("/coverage/L3-NAV-01").text, "L3-NAV-01c")
    assert "Not started" in row


def test_home_has_an_all_row_and_read_and_practice_links(client):
    html = client.get("/").text
    all_row = _row(html, "L3")
    assert 'href="/practice/L3"' in all_row
    row = _row(html, "L3-NAV")
    assert 'href="/practice/L3-NAV"' in row
    assert "Read" in row


def test_coverage_expands_a_topic_to_units_and_a_unit_to_outcomes(client):
    topic = client.get("/coverage/L3-NAV")
    assert topic.status_code == 200
    assert 'data-node="L3-NAV-01"' in topic.text
    assert "<html" not in topic.text
    unit = client.get("/coverage/L3-NAV-01")
    assert unit.status_code == 200
    for oid in ("L3-NAV-01a", "L3-NAV-01b", "L3-NAV-01c"):
        assert f'data-node="{oid}"' in unit.text
    assert 'href="/note/L3-NAV-01a"' in unit.text


def test_coverage_of_an_unknown_node_is_404(client):
    assert client.get("/coverage/L3-NOPE").status_code == 404
    assert client.get("/coverage/..%2F_meta").status_code == 404


def test_home_lists_card_problems_in_a_banner(vault):
    note = vault / "outcomes" / "L3-NAV-01b.md"
    text = note.read_text(encoding="utf-8")
    text = text.replace("\r\n", "\n").replace("## Cards\n", "## Cards\n\n```card\ntype: riddle\nQ: x\nA: y\n```\n", 1)
    assert "type: riddle" in text
    note.write_text(text, encoding="utf-8")
    response = _client(vault).get("/")
    assert response.status_code == 200
    assert 'class="message error problems"' in response.text
    assert "L3-NAV-01b" in response.text


def test_home_survives_a_level_with_no_tree(vault):
    write_settings(vault, Settings(level=2))
    response = _client(vault).get("/")
    assert response.status_code == 200
    assert "not in the taxonomy" in response.text


# -- Settings -----------------------------------------------------------------


def test_settings_form_renders(client):
    response = client.get("/settings")
    assert response.status_code == 200
    for name in ("exam_date", "level", "minutes_per_mark", "new_cards_done_days_before_exam", "theme"):
        assert f'name="{name}"' in response.text


def test_posting_settings_persists_them(client, vault):
    response = client.post(
        "/settings",
        data={
            "exam_date": "2027-02-15", "level": "1", "minutes_per_mark": "1.5",
            "new_cards_done_days_before_exam": "14", "theme": "dark",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    saved = read_settings(vault)
    assert saved.exam_date == date(2027, 2, 15)
    assert saved.level == 1
    assert saved.minutes_per_mark == 1.5
    assert saved.new_cards_done_days_before_exam == 14
    assert saved.theme == "dark"
    assert 'data-theme="dark"' in client.get("/settings").text


def test_a_blank_exam_date_clears_it(client, vault):
    write_settings(vault, Settings(exam_date=date(2027, 2, 15)))
    client.app.state.study.reload()
    client.post("/settings", data={
        "exam_date": "", "level": "3", "minutes_per_mark": "2",
        "new_cards_done_days_before_exam": "21", "theme": "auto",
    })
    assert read_settings(vault).exam_date is None


@pytest.mark.parametrize("field,value", [
    ("exam_date", "2027-02-30"),
    ("exam_date", "next spring"),
    ("level", "7"),
    ("minutes_per_mark", "0"),
    ("minutes_per_mark", "lots"),
    ("new_cards_done_days_before_exam", "-1"),
    ("theme", "pink"),
])
def test_a_bad_value_saves_nothing_and_says_why(client, vault, field, value):
    form = {
        "exam_date": "2027-02-15", "level": "3", "minutes_per_mark": "2",
        "new_cards_done_days_before_exam": "21", "theme": "auto",
    }
    form[field] = value
    response = client.post("/settings", data=form, follow_redirects=False)
    assert response.status_code == 400
    assert 'class="message error"' in response.text
    assert not (vault / SETTINGS_PATH).exists()
    assert client.app.state.study.settings == Settings()


# -- the level switch ---------------------------------------------------------


def test_switching_level_saves_and_goes_back(client, vault):
    response = client.post("/level/1", headers={"referer": "http://testserver/library?x=1"}, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/library?x=1"
    assert read_settings(vault).level == 1
    html = client.get("/").text
    assert "Day skipper" in html
    assert 'data-node="L1-BAS"' in html


def test_switching_level_never_redirects_off_site(client):
    response = client.post("/level/1", headers={"referer": "http://evil.example//x"}, follow_redirects=False)
    assert response.headers["location"] == "/"


def test_switching_to_a_level_not_in_the_taxonomy_is_404(client, vault):
    assert client.post("/level/7", follow_redirects=False).status_code == 404
    assert client.post("/level/x", follow_redirects=False).status_code in (404, 422)
    assert not (vault / SETTINGS_PATH).exists()


@pytest.mark.parametrize("number", ["%C2%B3", "%D9%A3", "%EF%BC%93", "", "+3", "-1", "3%00", "9" * 500])
def test_switching_to_a_hostile_level_is_404_never_500(vault, number):
    """Superscript three passes str.isdigit() but int() rejects it; Arabic-Indic
    and full-width three pass int() and would switch to level 3. All are 404."""
    client = TestClient(create_app(vault), raise_server_exceptions=False)
    response = client.post(f"/level/{number}", follow_redirects=False)
    assert response.status_code in (404, 405)
    assert not (vault / SETTINGS_PATH).exists()


# -- where Read lands ---------------------------------------------------------


def test_read_on_the_all_row_opens_the_library_without_a_dead_anchor(client):
    assert 'href="/library"' in _row(client.get("/").text, "L3")


def test_read_on_a_topic_row_lands_on_that_topic_in_the_library(client):
    row = _row(client.get("/").text, "L3-NAV")
    href = re.search(r'href="(/library#[^"]+)"', row).group(1)
    path, anchor = href.split("#", 1)
    assert f'id="{anchor}"' in client.get(path).text


# -- round two: full width, a target that explains itself, pace -----------------


def _why(html: str) -> str:
    match = re.search(r'<p class="sub target-why"[^>]*>(.*?)</p>', html, re.S)
    assert match, "no explanation under Today"
    return " ".join(match.group(1).split())


def _approved_card(state) -> str:
    return next(c["id"] for c in state.cards if c["outcome"] == "L3-NAV-01b")


def test_home_overrides_the_reading_width(client):
    html = client.get("/").text
    assert re.search(r"\.stage\s*>\s*\.sheet\s*\{[^}]*max-width:\s*none", html)
    assert re.search(r"grid-template-areas:\s*\"sheet\"", html)


def test_row_titles_do_not_wrap_and_long_statements_are_cut_with_an_ellipsis(client):
    html = client.get("/").text
    assert re.search(r"\.coverage \.row-title\s*\{[^}]*white-space:\s*nowrap", html)
    outcome_rule = re.search(r'tr\[data-kind="outcome"\] \.row-title\s*\{([^}]*)\}', html)
    assert outcome_rule and "text-overflow: ellipsis" in outcome_rule.group(1)
    assert "overflow: hidden" in outcome_rule.group(1)


def test_outcome_rows_carry_the_full_statement_in_a_title(client):
    html = client.get("/coverage/L3-NAV-01").text
    statement = "Explain why a tidal stream changes a passage plan more than a headwind does."
    assert f'title="{statement}"' in _row(html, "L3-NAV-01a")


def test_the_target_explains_itself_with_an_exam_date(vault):
    # 30 days to the exam, new cards done 21 before: 9 days; one approved card.
    write_settings(vault, Settings(new_cards_from="reviewed", exam_date=_local_today() + timedelta(days=30)))
    why = _why(_client(vault).get("/").text)
    assert "1 new a day" in why
    assert "1 approved card left over 9 days" in why
    assert "reviewed" in why


def test_the_target_without_an_exam_date_names_the_default_and_settings(client):
    why = _why(client.get("/").text)
    assert "20 new a day" in why
    assert "default" in why
    assert 'href="/settings"' in why


def test_the_target_when_the_finish_date_has_come_offers_them_all(vault):
    write_settings(vault, Settings(new_cards_from="reviewed", exam_date=_local_today() + timedelta(days=10)))
    why = _why(_client(vault).get("/").text)
    assert "all 1 approved card" in why.lower()


def test_the_target_says_when_every_approved_card_is_introduced(client):
    client.app.state.study.save_settings(Settings(new_cards_from="reviewed"))  # the gate on
    state = client.app.state.study
    state.record(_approved_card(state), "review", grade=3, secs=30, session="t")
    why = _why(client.get("/").text)
    assert "Every approved card has been introduced" in why
    assert "reviewed" in why


def test_the_target_says_when_no_card_is_approved(vault):
    write_settings(vault, Settings(new_cards_from="reviewed"))  # the gate on
    note = vault / "outcomes" / "L3-NAV-01b.md"
    note.write_text(note.read_text(encoding="utf-8").replace("status: reviewed", "status: draft", 1), encoding="utf-8")
    why = _why(_client(vault).get("/").text)
    assert "No cards are approved yet" in why


def test_seconds_per_answer_reads_as_under_the_target(client):
    state = client.app.state.study
    card = next(c["id"] for c in state.cards if c["outcome"] == "L3-NAV-01a")
    state.record(card, "review", grade=3, secs=12, session="t")
    state.record(card, "review", grade=3, secs=20, session="t")
    html = client.get("/").text
    pace = re.search(r'<div class="stat pace[^"]*".*?</div>', html, re.S).group(0)
    assert "target 1 min 30 s" in pace.lower()
    assert "1 min 14 s under" in pace
    assert "pace over" not in pace


def test_seconds_per_answer_reads_as_over_the_target(vault):
    write_settings(vault, Settings(seconds_per_card=10))
    client = _client(vault)
    state = client.app.state.study
    card = next(c["id"] for c in state.cards if c["outcome"] == "L3-NAV-01a")
    state.record(card, "review", grade=3, secs=16, session="t")
    html = client.get("/").text
    pace = re.search(r'<div class="stat pace[^"]*".*?</div>', html, re.S).group(0)
    assert "6 s over" in pace
    assert "pace over" in pace


def test_a_row_with_answers_shows_its_average_seconds(client):
    state = client.app.state.study
    card = next(c["id"] for c in state.cards if c["outcome"] == "L3-NAV-01a")
    state.record(card, "review", grade=3, secs=12, session="t")
    state.record(card, "review", grade=1, secs=20, session="t")
    row = _row(client.get("/").text, "L3-NAV")
    assert re.search(r'class="row-secs"[^>]*>\s*16 s\s*<', row)
    assert "--fill:" in row
    assert "row-secs" not in _row(client.get("/").text, "L3-SEA")


def test_settings_form_has_seconds_per_card(client):
    assert 'name="seconds_per_card"' in client.get("/settings").text
    assert 'value="90"' in client.get("/settings").text


def test_posting_seconds_per_card_saves_it(client, vault):
    response = client.post("/settings", data={
        "exam_date": "", "level": "3", "minutes_per_mark": "2",
        "new_cards_done_days_before_exam": "21", "seconds_per_card": "45", "theme": "auto",
    }, follow_redirects=False)
    assert response.status_code == 303
    assert read_settings(vault).seconds_per_card == 45


def test_a_form_without_seconds_per_card_keeps_the_current_value(client, vault):
    write_settings(vault, Settings(seconds_per_card=60))
    client.app.state.study.reload()
    client.post("/settings", data={
        "exam_date": "", "level": "3", "minutes_per_mark": "2",
        "new_cards_done_days_before_exam": "21", "theme": "auto",
    })
    assert read_settings(vault).seconds_per_card == 60


def _draft_card(state) -> str:
    return next(c["id"] for c in state.cards if c["outcome"] == "L3-NAV-01a")


def test_a_draft_card_answered_today_is_not_counted_as_an_approved_card_left(client):
    """Only one card is approved; practising a draft one must not make it two."""
    client.app.state.study.save_settings(Settings(new_cards_from="reviewed"))  # the gate on
    state = client.app.state.study
    state.record(_draft_card(state), "review", grade=3, secs=30, session="t",
                 now=datetime.now(timezone.utc) - timedelta(hours=1))
    why = _why(client.get("/").text)
    assert "1 approved card left" in why
    assert "2 approved cards" not in why


def test_a_draft_card_answered_today_is_not_counted_in_the_spread_either(vault):
    write_settings(vault, Settings(new_cards_from="reviewed", exam_date=_local_today() + timedelta(days=30)))
    client = _client(vault)
    state = client.app.state.study
    for card in [c["id"] for c in state.cards if c["outcome"] == "L3-NAV-01a"]:
        state.record(card, "review", grade=3, secs=30, session="t",
                     now=datetime.now(timezone.utc) - timedelta(hours=1))
    why = _why(client.get("/").text)
    assert "1 new a day: 1 approved card left over 9 days" in why


def test_a_suspended_approved_card_never_answered_is_not_called_introduced(client):
    client.app.state.study.save_settings(Settings(new_cards_from="reviewed"))  # the gate on
    state = client.app.state.study
    state.record(_approved_card(state), "suspend")
    why = _why(client.get("/").text)
    assert "introduced" not in why
    assert "suspended" in why


def test_an_enormous_seconds_per_card_gets_the_range_message(client, vault):
    response = client.post("/settings", data={
        "exam_date": "", "level": "3", "minutes_per_mark": "2",
        "new_cards_done_days_before_exam": "21", "seconds_per_card": "9" * 5000, "theme": "auto",
    }, follow_redirects=False)
    assert response.status_code == 400
    assert "Seconds per card must be between 1 and 3600" in response.text
    assert "set_int_max_str_digits" not in response.text
    assert not (vault / SETTINGS_PATH).exists()


@pytest.mark.parametrize("value", ["0", "-5", "1.5", "lots", "", "9" * 40])
def test_a_bad_seconds_per_card_saves_nothing_and_says_why(client, vault, value):
    response = client.post("/settings", data={
        "exam_date": "", "level": "3", "minutes_per_mark": "2",
        "new_cards_done_days_before_exam": "21", "seconds_per_card": value, "theme": "auto",
    }, follow_redirects=False)
    assert response.status_code == 400
    assert 'class="message error"' in response.text
    assert "Seconds per card" in response.text
    assert not (vault / SETTINGS_PATH).exists()
    assert f'value="{value}"' in response.text


# -- round three: a verdict on the pace -----------------------------------------

from textbook.study.reviewlog import Event  # noqa: E402
from textbook.study.routes_home import seen_projection  # noqa: E402

#: Noon UTC, so the local date is the same calendar day in nearly every zone.
NOW = datetime(2026, 11, 17, 12, 0, tzinfo=timezone.utc)
TODAY = NOW.astimezone().date()


def _cards(n: int, level: int = 3, prefix: str = "c") -> list[dict]:
    return [{"id": f"{prefix}{i}", "level": level} for i in range(n)]


def _answer(card: str, days_ago: float) -> Event:
    return Event(ts=NOW - timedelta(days=days_ago), card=card, event="review",
                 data={"grade": 3, "secs": 10, "session": "t"})


def _undo(card: str, days_ago: float) -> Event:
    return Event(ts=NOW - timedelta(days=days_ago), card=card, event="undo", data={})


def test_projection_with_no_log():
    p = seen_projection([], _cards(10), 3, TODAY + timedelta(days=20), NOW)
    assert p.seen == 0
    assert p.total == 10
    assert p.per_day == 0
    assert p.projected == 0
    assert p.share == 0
    assert p.kind == "idle"
    assert p.needed_per_day == 1  # 10 cards over 20 days, rounded up
    assert p.series == []


def test_projection_counts_cards_first_seen_over_the_last_seven_local_days():
    events = [_answer("c0", 0), _answer("c1", 1), _answer("c2", 6), _answer("c3", 9),
              _answer("c0", 0.1)]  # a second answer to c0 is not a new card
    p = seen_projection(events, _cards(100), 3, TODAY + timedelta(days=10), NOW)
    assert p.seen == 4
    assert p.per_day == pytest.approx(3 / 7)
    assert p.projected == 4 + int(3 / 7 * 10)
    assert p.kind == "short"
    assert p.needed_per_day == 10  # 96 left over 10 days, rounded up


def test_a_card_first_seen_eight_days_ago_is_not_this_weeks():
    p = seen_projection([_answer("c0", 7)], _cards(10), 3, TODAY + timedelta(days=10), NOW)
    assert p.seen == 1
    assert p.per_day == 0


def test_projection_with_one_answer_today():
    p = seen_projection([_answer("c0", 0)], _cards(2), 3, TODAY + timedelta(days=30), NOW)
    assert p.seen == 1
    assert p.per_day == pytest.approx(1 / 7)
    # One more card at 1/7 a day takes 7 days: 23 to spare.
    assert p.projected == 2
    assert p.share == 1.0
    assert p.kind == "enough"
    assert p.spare_days == 23


def test_projection_is_capped_at_the_total():
    events = [_answer(f"c{i}", 0) for i in range(5)]
    p = seen_projection(events, _cards(6), 3, TODAY + timedelta(days=100), NOW)
    assert p.projected == 6
    assert p.share == 1.0


def test_projection_with_every_card_seen():
    events = [_answer(f"c{i}", 20) for i in range(3)]
    p = seen_projection(events, _cards(3), 3, TODAY + timedelta(days=5), NOW)
    assert p.seen == 3
    assert p.kind == "all_seen"
    assert p.projected == 3
    assert p.share == 1.0


def test_projection_for_a_level_with_no_cards():
    p = seen_projection([_answer("c0", 0)], _cards(3, level=1), 3, TODAY + timedelta(days=5), NOW)
    assert p.total == 0
    assert p.seen == 0
    assert p.share == 0
    assert p.kind == "no_cards"


def test_projection_with_the_exam_tomorrow():
    p = seen_projection([_answer("c0", 0)], _cards(10), 3, TODAY + timedelta(days=1), NOW)
    assert p.days_left == 1
    assert p.kind == "short"
    assert p.needed_per_day == 9


def test_projection_ignores_undone_answers():
    events = [_answer("c0", 1), _answer("c1", 1), _undo("c1", 0.99)]
    p = seen_projection(events, _cards(10), 3, TODAY + timedelta(days=5), NOW)
    assert p.seen == 1
    assert p.per_day == pytest.approx(1 / 7)


def test_projection_ignores_cards_from_another_level_and_deleted_cards():
    cards = _cards(4) + _cards(4, level=1, prefix="other")
    events = [_answer("other0", 0), _answer("other1", 0), _answer("c0", 0), _answer("gone", 0)]
    p = seen_projection(events, cards, 3, TODAY + timedelta(days=5), NOW)
    assert p.total == 4
    assert p.seen == 1
    assert p.per_day == pytest.approx(1 / 7)


def test_projection_without_an_exam_date():
    p = seen_projection([_answer("c0", 0)], _cards(10), 3, None, NOW)
    assert p.kind == "no_date"
    assert p.projected is None


def test_projection_after_the_exam():
    p = seen_projection([_answer("c0", 0)], _cards(10), 3, TODAY - timedelta(days=2), NOW)
    assert p.kind == "past"


def test_projection_series_runs_from_the_first_answer_to_today():
    events = [_answer("c0", 3), _answer("c1", 3), _answer("c2", 1)]
    p = seen_projection(events, _cards(10), 3, TODAY + timedelta(days=5), NOW)
    assert p.series[0] == (TODAY - timedelta(days=3), 2)
    assert p.series[-1] == (TODAY, 3)
    assert len(p.series) == 4


def test_the_dashed_line_stops_where_the_rate_reaches_the_total():
    from textbook.study.routes_home import _pace_chart
    p = seen_projection([_answer("c0", 0)], _cards(2), 3, TODAY + timedelta(days=28), NOW)
    chart = _pace_chart(p)
    x1, _, x2, y2 = chart["projected"]
    assert y2 == chart["total_y"]
    # 7 of the 28 days to the exam: a quarter of the way across.
    assert x2 - x1 == pytest.approx((chart["right"] - chart["left"]) / 4, abs=0.2)


def _verdict(html: str) -> str:
    match = re.search(r'<p class="pace-verdict"[^>]*>(.*?)</p>', html, re.S)
    assert match, "no pace verdict under Coverage"
    return " ".join(re.sub(r"<[^>]+>", "", match.group(1)).split())


def _level_cards(state) -> list[str]:
    return [c["id"] for c in state.cards if c["level"] == 3]


def _record(state, cards: list[str], when: datetime) -> None:
    for card in cards:
        state.record(card, "review", grade=3, secs=10, session="t", now=when)


def test_home_says_the_pace_is_not_enough(vault):
    exam = _local_today() + timedelta(days=2)
    write_settings(vault, Settings(exam_date=exam, new_cards_done_days_before_exam=0))
    client = _client(vault)
    state = client.app.state.study
    _record(state, _level_cards(state)[:1], datetime.now(timezone.utc) - timedelta(minutes=5))
    verdict = _verdict(client.get("/").text)
    assert (f"At this week's pace you will have seen 1 of 4 cards (25%) by {exam.day} {exam.strftime('%B')}"
            in verdict.replace("&#39;", "'"))
    assert "to see them all you need about 2 new cards a day" in verdict


def test_home_says_the_pace_is_enough(vault):
    write_settings(vault, Settings(exam_date=_local_today() + timedelta(days=60), new_cards_done_days_before_exam=0))
    client = _client(vault)
    state = client.app.state.study
    _record(state, _level_cards(state)[:2], datetime.now(timezone.utc) - timedelta(minutes=5))
    verdict = _verdict(client.get("/").text)
    assert "you will have seen 4 of 4 cards (100%)" in verdict
    # Two cards left at 2/7 a day take 7 days: 53 to spare.
    assert "that covers every card with 53 days to spare" in verdict


def test_home_asks_for_an_exam_date_in_the_verdict(client):
    html = client.get("/").text
    assert "exam date" in _verdict(html)
    assert re.search(r'<p class="pace-verdict"[^>]*>.*?href="/settings"', html, re.S)


def test_home_says_plainly_when_nothing_was_seen_this_week(vault):
    write_settings(vault, Settings(exam_date=_local_today() + timedelta(days=4), new_cards_done_days_before_exam=0))
    verdict = _verdict(_client(vault).get("/").text)
    assert "no new cards in the last 7 days" in verdict
    assert "about 1 new card a day" in verdict


def test_home_verdict_after_the_exam(vault):
    write_settings(vault, Settings(exam_date=_local_today() - timedelta(days=1)))
    verdict = _verdict(_client(vault).get("/").text)
    assert "exam date has passed" in verdict


def test_home_verdict_for_a_level_with_no_cards(client):
    client.post("/level/1", follow_redirects=False)
    html = client.get("/").text
    assert "no cards" in _verdict(html).lower()
    assert 'class="pace-chart"' not in html


def test_home_draws_the_pace_with_a_text_alternative(vault):
    write_settings(vault, Settings(exam_date=_local_today() + timedelta(days=30)))
    client = _client(vault)
    state = client.app.state.study
    ids = _level_cards(state)
    _record(state, ids[:1], datetime.now(timezone.utc) - timedelta(days=3))
    _record(state, ids[1:2], datetime.now(timezone.utc) - timedelta(minutes=5))
    html = client.get("/").text
    svg = re.search(r'<svg[^>]*class="pace-chart".*?</svg>', html, re.S)
    assert svg, "no pace chart"
    svg = svg.group(0)
    assert 'role="img"' in svg
    assert re.search(r"<title[^>]*>[^<]*2 of 4 cards[^<]*</title>", svg)
    assert re.search(r'<polyline[^>]*class="seen"', svg)
    assert re.search(r'<line[^>]*class="projected"', svg)
    assert re.search(r'<line[^>]*class="total"', svg)
    assert "currentColor" in svg
    assert not re.search(r"#[0-9a-fA-F]{3,6}\b", svg)  # no fixed colours


def test_no_pace_chart_with_nothing_to_draw(client):
    assert 'class="pace-chart"' not in client.get("/").text


# -- review fixes: the pace block ------------------------------------------------


def _home_style(html: str) -> str:
    match = re.search(r"<style>(.*?)</style>", html, re.S)
    assert match, "no style block on Home"
    return match.group(1)


def test_the_verdicts_layout_rule_does_not_reach_the_seconds_tile(client):
    html = client.get("/").text
    tile = re.search(r'<div class="(stat pace[^"]*)">', html)
    assert tile, "no seconds-per-answer tile"
    # `.stat` is the rule every tile shares; no other bare-class rule may name
    # a class the tile carries, or it styles the tile by accident.
    tile_classes = set(tile.group(1).split()) - {"stat"}
    for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", _home_style(html)):
        for part in selector.split(","):
            bare = re.fullmatch(r"\s*\.([\w-]+)\s*", part)
            assert not (bare and bare.group(1) in tile_classes), (
                f"the rule {part.strip()} {{{body.strip()}}} also styles the seconds tile")


def test_a_chart_start_more_than_a_year_ago_carries_its_year(vault):
    write_settings(vault, Settings(exam_date=_local_today() + timedelta(days=90)))
    client = _client(vault)
    state = client.app.state.study
    ids = _level_cards(state)
    long_ago = datetime.now(timezone.utc) - timedelta(days=400)
    _record(state, ids[:1], long_ago)
    _record(state, ids[1:2], datetime.now(timezone.utc) - timedelta(minutes=5))
    html = client.get("/").text
    start = long_ago.astimezone().date()
    svg = re.search(r'<svg[^>]*class="pace-chart".*?</svg>', html, re.S).group(0)
    title = re.search(r"<title[^>]*>([^<]*)</title>", svg).group(1)
    assert f"counted from {start.day} {start.strftime('%B')} {start.year}" in title
    labels = re.findall(r'<text class="label"[^>]*>([^<]*)</text>', svg)
    assert f"{start.day} {start.strftime('%B')} {start.year}" in labels


def test_a_near_date_in_the_chart_still_reads_without_its_year(vault):
    exam = _local_today() + timedelta(days=30)
    write_settings(vault, Settings(exam_date=exam, new_cards_done_days_before_exam=0))
    client = _client(vault)
    state = client.app.state.study
    _record(state, _level_cards(state)[:1], datetime.now(timezone.utc) - timedelta(minutes=5))
    verdict = _verdict(client.get("/").text)
    assert f"by {exam.day} {exam.strftime('%B')};" in verdict


def test_the_verdict_says_the_exam_date_has_passed_even_with_every_card_seen(vault):
    write_settings(vault, Settings(exam_date=_local_today() - timedelta(days=1)))
    client = _client(vault)
    state = client.app.state.study
    _record(state, _level_cards(state), datetime.now(timezone.utc) - timedelta(days=3))
    html = client.get("/").text
    verdict = _verdict(html)
    assert "exam date has passed" in verdict
    assert re.search(r'<p class="pace-verdict"[^>]*>.*?href="/settings"', html, re.S)


def test_projection_after_the_exam_with_every_card_seen_is_past():
    events = [_answer(f"c{i}", 20) for i in range(3)]
    p = seen_projection(events, _cards(3), 3, TODAY - timedelta(days=2), NOW)
    assert p.kind == "past"
    assert p.seen == 3


# -- review fixes: Today agrees with Continue, bounds, the cutoff ----------------------


def _today_sub(html: str) -> str:
    match = re.search(r'<p class="sub">(\d+ due · \d+ new)</p>', html)
    assert match, "no due/new line under Today"
    return match.group(1)


def test_a_draft_card_practised_today_leaves_the_approved_one_on_offer(vault):
    """Today's "N new" and Continue must agree with the line explaining them."""
    write_settings(vault, Settings(new_cards_from="reviewed", exam_date=_local_today() + timedelta(days=30)))
    client = _client(vault)
    state = client.app.state.study
    state.record(_draft_card(state), "review", grade=3, secs=30, session="t",
                 now=datetime.now(timezone.utc) - timedelta(hours=1))
    html = client.get("/").text
    assert "1 new a day: 1 approved card left" in _why(html)
    assert _today_sub(html).endswith("1 new")
    from textbook.study.schedule import continue_queue
    queue = continue_queue(state.cards, state.states, state.approved(), state.settings, datetime.now(timezone.utc))
    assert _approved_card(state) in queue


@pytest.mark.parametrize("field,value,message", [
    ("minutes_per_mark", "1e308", "Minutes per mark must be"),
    ("minutes_per_mark", "61", "Minutes per mark must be"),
    ("minutes_per_mark", "inf", "Minutes per mark must be"),
    ("minutes_per_mark", "nan", "Minutes per mark must be"),
    ("new_cards_done_days_before_exam", "3651", "Days before the exam must be"),
    ("new_cards_done_days_before_exam", "9" * 5000, "Days before the exam must be"),
])
def test_an_out_of_range_setting_saves_nothing_and_says_the_range(client, vault, field, value, message):
    form = {
        "exam_date": "2027-02-15", "level": "3", "minutes_per_mark": "2",
        "new_cards_done_days_before_exam": "21", "seconds_per_card": "90", "theme": "auto",
    }
    form[field] = value
    response = client.post("/settings", data=form, follow_redirects=False)
    assert response.status_code == 400
    assert message in response.text
    assert "set_int_max_str_digits" not in response.text
    assert not (vault / SETTINGS_PATH).exists()


def test_home_survives_a_log_written_with_an_infinite_allowance(vault):
    log = vault / "_meta" / "reviews.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    ts = (datetime.now(timezone.utc) - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    line = {"ts": ts, "card": "x-essay", "event": "essay", "points": [1], "marks": 1, "max": 2, "secs": 30,
            "session": "s", "marker": "self", "answer": "a"}
    text = json.dumps(line)[:-1] + ', "allowed_secs": Infinity}\n'
    log.write_text(text * 2, encoding="utf-8")
    response = TestClient(create_app(vault), raise_server_exceptions=False).get("/")
    assert response.status_code == 200


def test_pace_survives_enormous_logged_times():
    from textbook.study.routes_home import _average_secs, _pace
    events = [Event(ts=NOW - timedelta(hours=1), card=f"e{i}", event="essay",
                    data={"points": [0], "marks": 0, "max": 1, "secs": 1e308, "allowed_secs": 1e308,
                          "session": "s", "marker": "self", "answer": ""}) for i in range(3)]
    pace = _pace(events, NOW, 7, 90)
    assert pace is not None and pace["gap"] == 0
    assert _average_secs(events, NOW, 7) is not None


def test_projection_measures_against_the_cutoff_for_new_cards():
    # 30 days to the exam, new cards done 21 before it: 9 days to the cutoff.
    p = seen_projection([_answer("c0", 0)], _cards(4), 3, TODAY + timedelta(days=30), NOW, buffer_days=21)
    assert p.cutoff == TODAY + timedelta(days=9)
    assert p.days_to_cutoff == 9
    assert p.projected == 1 + (1 * 9) // 7
    assert p.kind == "short"  # 3 left at 1/7 a day take 21 days, past the cutoff
    assert p.needed_per_day == 1
    plain = seen_projection([_answer("c0", 0)], _cards(4), 3, TODAY + timedelta(days=30), NOW)
    assert plain.kind == "enough" and plain.cutoff == TODAY + timedelta(days=30)


def test_projection_once_the_cutoff_has_come():
    p = seen_projection([_answer("c0", 0)], _cards(4), 3, TODAY + timedelta(days=10), NOW, buffer_days=21)
    assert p.kind == "cutoff_reached"
    assert p.days_to_cutoff == -11
    assert p.needed_per_day is None
    # the exam date passing is still said first
    past = seen_projection([_answer("c0", 0)], _cards(4), 3, TODAY - timedelta(days=1), NOW, buffer_days=21)
    assert past.kind == "past"


def test_home_verdict_says_the_plan_misses_the_cutoff(vault):
    exam = _local_today() + timedelta(days=30)
    cutoff = exam - timedelta(days=21)
    write_settings(vault, Settings(exam_date=exam))
    client = _client(vault)
    state = client.app.state.study
    _record(state, _level_cards(state)[:1], datetime.now(timezone.utc) - timedelta(minutes=5))
    html = client.get("/").text
    verdict = _verdict(html)
    assert (f"by {cutoff.day} {cutoff.strftime('%B')}, your cutoff for new cards, 21 days before the exam;"
            in verdict)
    assert "to see them all you need about 1 new card a day" in verdict
    assert "covers every card" not in verdict
    svg = re.search(r'<svg[^>]*class="pace-chart".*?</svg>', html, re.S).group(0)
    labels = re.findall(r'<text class="label"[^>]*>([^<]*)</text>', svg)
    assert f"{cutoff.day} {cutoff.strftime('%B')}" in labels


def test_home_verdict_counts_spare_days_to_the_cutoff(vault):
    write_settings(vault, Settings(exam_date=_local_today() + timedelta(days=60)))
    client = _client(vault)
    state = client.app.state.study
    _record(state, _level_cards(state)[:2], datetime.now(timezone.utc) - timedelta(minutes=5))
    verdict = _verdict(client.get("/").text)
    # 39 days to the cutoff; two cards left at 2/7 a day take 7: 32 to spare.
    assert "that covers every card with 32 days to spare" in verdict


def test_home_verdict_once_the_cutoff_has_passed(vault):
    exam = _local_today() + timedelta(days=10)
    cutoff = exam - timedelta(days=21)
    write_settings(vault, Settings(exam_date=exam))
    client = _client(vault)
    state = client.app.state.study
    _record(state, _level_cards(state)[:1], datetime.now(timezone.utc) - timedelta(minutes=5))
    html = client.get("/").text
    verdict = _verdict(html)
    assert f"Your cutoff for new cards was {cutoff.day} {cutoff.strftime('%B')}, 21 days before the exam" in verdict
    assert "1 of 4 cards" in verdict
    assert "covers every card" not in verdict
    assert re.search(r'<p class="pace-verdict"[^>]*>.*?href="/settings"', html, re.S)


def test_home_reads_long_times_in_minutes_as_the_session_summary_does(client):
    state = client.app.state.study
    card = next(c["id"] for c in state.cards if c["outcome"] == "L3-NAV-01a")
    state.record(card, "review", grade=3, secs=400, session="t")
    html = client.get("/").text
    pace = re.search(r'<div class="stat pace[^"]*".*?</div>', html, re.S).group(0)
    assert "6 min 40 s" in pace
    assert "400 s" not in pace
    assert "5 min 10 s over" in pace


def test_home_verdict_with_no_new_cards_this_week_names_the_cutoff(vault):
    exam = _local_today() + timedelta(days=30)
    cutoff = exam - timedelta(days=21)
    write_settings(vault, Settings(exam_date=exam))
    verdict = _verdict(_client(vault).get("/").text)
    assert (f"To see all 4 cards by {cutoff.day} {cutoff.strftime('%B')}, your cutoff for new cards, "
            f"21 days before the exam, you need about 1 new card a day.") in verdict


# -- cards first: new cards from every note, not only the reviewed ones --------


def test_cards_first_brings_in_new_cards_from_notes_not_yet_reviewed(vault):
    """With new cards drawn from all notes, a draft note's cards are on offer
    in Continue and counted in the line under Today."""
    from textbook.study.schedule import continue_queue
    write_settings(vault, Settings(exam_date=_local_today() + timedelta(days=30), new_cards_from="all"))
    client = _client(vault)
    state = client.app.state.study
    level = [c["id"] for c in state.cards if c.get("level") == 3]
    assert _draft_card(state) in level
    eligible = state.approved()
    assert {c["note"] for c in state.cards if c.get("level") == 3} <= eligible
    why = _why(client.get("/").text)
    assert f"{len(level)} cards left over 9 days" in why
    assert "approved" not in why and "reviewed" not in why
    # Offered all at once when no days are left to spread them over.
    write_settings(vault, Settings(exam_date=_local_today() + timedelta(days=5), new_cards_from="all"))
    client = _client(vault)
    state = client.app.state.study
    queue = continue_queue(state.cards, state.states, state.approved(), state.settings, datetime.now(timezone.utc))
    assert set(level) <= set(queue)


def test_new_cards_come_from_every_note_unless_the_gate_is_set(vault):
    assert Settings().new_cards_from == "all"
    state = _client(vault).app.state.study
    assert _draft_card(state) in {c["id"] for c in state.cards if c["note"] in state.approved()}
    write_settings(vault, Settings(new_cards_from="reviewed"))
    state = _client(vault).app.state.study
    assert _draft_card(state) not in {c["id"] for c in state.cards if c["note"] in state.approved()}


def test_settings_saves_where_new_cards_come_from(client):
    form = {"exam_date": "", "level": "3", "minutes_per_mark": "2", "new_cards_done_days_before_exam": "21",
            "seconds_per_card": "90", "theme": "auto", "new_cards_from": "all"}
    assert client.post("/settings", data=form, follow_redirects=False).status_code == 303
    assert client.app.state.study.settings.new_cards_from == "all"
    assert 'value="all" selected' in client.get("/settings").text
    # A form from before the field existed keeps the current choice.
    del form["new_cards_from"]
    assert client.post("/settings", data=form, follow_redirects=False).status_code == 303
    assert client.app.state.study.settings.new_cards_from == "all"
    form["new_cards_from"] = "sometimes"
    assert client.post("/settings", data=form, follow_redirects=False).status_code == 400
