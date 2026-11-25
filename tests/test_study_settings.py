"""Settings: `_meta/study.json`."""

from __future__ import annotations

import json
from datetime import date

import pytest
from pydantic import ValidationError

from textbook.study.settings import SETTINGS_PATH, Settings, read_settings, write_settings


def test_defaults_with_no_file(tmp_path):
    settings = read_settings(tmp_path)
    assert settings.level == 3
    assert settings.exam_date is None
    assert settings.new_cards_done_days_before_exam == 21
    assert settings.minutes_per_mark == 2.0
    assert settings.theme == "auto"


def test_round_trip(tmp_path):
    written = Settings(exam_date=date(2027, 2, 15), theme="dark")
    write_settings(tmp_path, written)
    assert json.loads((tmp_path / SETTINGS_PATH).read_text(encoding="utf-8"))["exam_date"] == "2027-02-15"
    assert read_settings(tmp_path) == written
    assert read_settings(tmp_path).exam_date == date(2027, 2, 15)


def test_an_unknown_theme_on_disk_falls_back_and_keeps_the_rest(tmp_path):
    path = tmp_path / SETTINGS_PATH
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"theme": "pink", "seconds_per_card": 75}), encoding="utf-8")
    settings = read_settings(tmp_path)
    assert settings.theme == "auto" and settings.seconds_per_card == 75


# -- review fixes: every number has a sane range ----------------------------------


@pytest.mark.parametrize("field,value", [
    ("minutes_per_mark", 1e308),
    ("minutes_per_mark", float("inf")),
    ("minutes_per_mark", float("nan")),
    ("minutes_per_mark", 0),
    ("minutes_per_mark", 61),
    ("seconds_per_card", 0),
    ("seconds_per_card", 3601),
    ("new_cards_done_days_before_exam", -1),
    ("new_cards_done_days_before_exam", 3651),
])
def test_an_out_of_range_number_is_refused(field, value):
    with pytest.raises(ValidationError):
        Settings(**{field: value})


def test_the_largest_values_in_range_are_kept():
    settings = Settings(minutes_per_mark=60, seconds_per_card=3600, new_cards_done_days_before_exam=3650)
    assert (settings.minutes_per_mark, settings.seconds_per_card, settings.new_cards_done_days_before_exam) == (
        60, 3600, 3650)


def test_a_file_with_an_enormous_minutes_per_mark_reads_as_the_default(tmp_path):
    # The form once saved this; refusing it would stop the app starting.
    path = tmp_path / SETTINGS_PATH
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"level": 1, "minutes_per_mark": 1e308,
                                "new_cards_done_days_before_exam": 5000}), encoding="utf-8")
    settings = read_settings(tmp_path)
    assert (settings.level, settings.minutes_per_mark, settings.new_cards_done_days_before_exam) == (1, 2.0, 21)


def test_a_vault_never_set_up_opens_at_its_own_first_level(tmp_path):
    from textbook.study.settings import read_settings

    assert read_settings(tmp_path).level == 3          # no taxonomy: the old default
    (tmp_path / "_meta").mkdir()
    (tmp_path / "_meta" / "taxonomy.json").write_text('{"levels": [{"number": 1}, {"number": 2}]}', encoding="utf-8")
    assert read_settings(tmp_path).level == 1
    (tmp_path / "_meta" / "study.json").write_text('{"level": 2}', encoding="utf-8")
    assert read_settings(tmp_path).level == 2          # a chosen level stands
