"""The study app's settings, `_meta/study.json`.

Kept in the vault rather than in the browser so they travel with the review
log through git: the exam date sets the daily target, and a target that
differed between machines would make the log mean different things.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Literal

import json

from pydantic import BaseModel, Field, ValidationError

SETTINGS_PATH = Path("_meta") / "study.json"

#: The ranges every number must lie in. Past them a value is a typing slip,
#: and an unbounded one reaches the review log as a number JSON cannot hold.
MAX_MINUTES_PER_MARK = 60
MAX_SECONDS_PER_CARD = 3600
MAX_DAYS_BEFORE_EXAM = 3650


class Settings(BaseModel):
    level: int = 3
    exam_date: date | None = None
    new_cards_done_days_before_exam: int = Field(21, ge=0, le=MAX_DAYS_BEFORE_EXAM)
    minutes_per_mark: float = Field(2.0, gt=0, le=MAX_MINUTES_PER_MARK, allow_inf_nan=False)
    #: The time an ordinary card should take, shown against the time it did.
    seconds_per_card: int = Field(90, ge=1, le=MAX_SECONDS_PER_CARD)
    theme: Literal["auto", "light", "dark"] = "auto"
    #: Which notes Continue introduces new cards from: only those the owner
    #: has marked reviewed (read first, then practise), or every note at the
    #: level (practise first, read a note when a card shows a gap).
    new_cards_from: Literal["reviewed", "all"] = "all"


def _first_level(root: Path) -> int | None:
    """The level the vault's taxonomy lists first, which is the one that was
    loaded first; none without a taxonomy."""
    try:
        levels = json.loads((root / "_meta" / "taxonomy.json").read_text(encoding="utf-8"))["levels"]
        return int(levels[0]["number"])
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return None


def read_settings(root: Path) -> Settings:
    """The settings on disk; the defaults when there is no file."""
    path = root / SETTINGS_PATH
    stored = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    if not isinstance(stored, dict):
        stored = {}
    if "level" not in stored:
        # A vault that has never had its level chosen opens at its own first
        # level, not at a number its taxonomy may not hold.
        first = _first_level(root)
        if first is not None:
            stored["level"] = first
    try:
        return Settings.model_validate(stored)
    except ValidationError as error:
        # A value the file should not hold (an older form saved numbers with
        # no upper bound) falls back to its default. Refusing it would stop
        # the app starting, and with it the Settings page that corrects it.
        for bad in {e["loc"][0] for e in error.errors() if e["loc"]}:
            stored.pop(bad, None)
        try:
            return Settings.model_validate(stored)
        except ValidationError:
            return Settings()


def write_settings(root: Path, settings: Settings) -> None:
    path = root / SETTINGS_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(settings.model_dump_json(indent=2) + "\n", encoding="utf-8")
