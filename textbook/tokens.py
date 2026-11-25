"""Token counting for chunk bounds.

A chunk bound only has to be honoured consistently, not exactly: the same
counter that bounds a chunk at ingest is the one lint checks it with. The
tokeniser is looked up once; if none is available the count is a
deterministic estimate, which errs long and so keeps chunks short.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache

Counter = Callable[[str], int]


def estimate(text: str) -> int:
    """Roughly four characters per token for English prose, rounded up."""
    return -(-len(text) // 4)


@lru_cache(maxsize=1)
def default_counter() -> Counter:
    try:
        import tiktoken

        encoding = tiktoken.get_encoding("cl100k_base")
    except Exception:  # no tokeniser, or its data is unreachable: estimate
        return estimate
    return lambda text: len(encoding.encode(text, disallowed_special=()))
