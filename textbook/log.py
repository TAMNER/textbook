"""`log.md`: the append-only record of what the tooling did to the vault.

One entry per operation, newest last, with a grep-able header line:

    ## 2026-09-10T20:14:07+00:00 compile L3-SM-01

followed by a short body. Nothing edits or reorders the file; a wrong entry
is corrected by a later entry, not by rewriting history.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from textbook.locking import append_line

LOG_PATH = Path("log.md")

HEADER = "# Log\n\nAppend-only. One `## <timestamp> <operation> <subject>` entry per run; grep the headers.\n"


def append_log(root: Path, operation: str, subject: str, lines: list[str], *, now: datetime | None = None) -> Path:
    path = root / LOG_PATH
    stamp = (now or datetime.now(timezone.utc)).replace(microsecond=0).isoformat()
    entry = f"\n## {stamp} {operation} {subject}\n\n" + "".join(f"- {line}\n" for line in lines)
    if not path.is_file():
        path.write_text(HEADER, encoding="utf-8")
    # Under the lock: a fan-out runs a worker per unit and every one of them
    # logs its run here. Held for the length of one small append.
    append_line(path, entry)
    return path
