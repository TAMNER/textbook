"""A small file lock, for the two files every worker appends to.

The vault is built by many processes at once and almost nothing is shared:
notes, trees, chunks and tags are all named after the unit or the document
that owns them. Two files are not. `raw/manifest.jsonl` takes a line per
ingest and `log.md` takes an entry per run, and both are append-only records
that a torn line would corrupt — the manifest because `read_manifest` parses
every line, the log because it is the audit trail and nothing rewrites it.

A single small append is very likely atomic on both platforms, but "very
likely" is not what an audit trail is for, so the appends take a lock. It is
the crudest kind that works everywhere: a lock file created with O_EXCL,
spun on, and stolen when it is older than the timeout so that a killed
worker cannot wedge the build. Held for microseconds, so it never becomes
the bottleneck the whole fan-out was arranged to avoid.
"""

from __future__ import annotations

import errno
import os
import time
from contextlib import contextmanager
from pathlib import Path

#: How long to wait for a holder before treating its lock as abandoned. Long
#: enough that no honest append comes near it, short enough that a killed
#: worker costs one pause and not a hung build.
STALE_AFTER_S = 30.0


@contextmanager
def file_lock(path: Path, *, stale_after_s: float = STALE_AFTER_S, poll_s: float = 0.01):
    """Hold a lock beside `path` for the duration of the block."""
    lock = path.with_name(path.name + ".lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    handle = None
    waited = 0.0
    while handle is None:
        try:
            handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except OSError as exc:
            if exc.errno != errno.EEXIST:
                raise
            if _is_stale(lock, stale_after_s):
                _steal(lock)
                continue
            time.sleep(poll_s)
            waited += poll_s
            if waited > stale_after_s * 2:  # the holder is neither finishing nor ageing
                _steal(lock)
    try:
        os.write(handle, str(os.getpid()).encode("ascii"))
        yield
    finally:
        os.close(handle)
        try:
            lock.unlink()
        except FileNotFoundError:
            pass  # stolen by a waiter that judged this hold abandoned


def _is_stale(lock: Path, stale_after_s: float) -> bool:
    try:
        return (time.time() - lock.stat().st_mtime) > stale_after_s
    except FileNotFoundError:
        return False


def _steal(lock: Path) -> None:
    try:
        lock.unlink()
    except FileNotFoundError:
        pass


def append_line(path: Path, text: str) -> None:
    """Append to a shared record under the lock. `text` carries its own
    newline; nothing here reformats what it is given."""
    with file_lock(path):
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(text)
