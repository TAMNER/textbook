"""What the running app knows, held in memory and rebuilt from the vault.

The pure modules each answer one question: the catalogue what there is to
study, the review log what has been answered, the scheduler what is due. A
page needs all three at once, and reading two thousand notes per request
would make every click slow. This module reads them once at start-up, keeps
the results, and is the one place a router asks.

Nothing here is a second source of truth. Every value is derived from the
notes, the taxonomy, the settings file or the review log, and `reload`
throws it all away and derives it again; `record` is the only way an answer
is written, and it appends to the log before it touches memory.
"""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from textbook.cardlist import compile_cards
from textbook.layout import TYPED_DIRS
from textbook.study import catalogue
from textbook.study.catalogue import Node
from textbook.study.render import backlinks as compute_backlinks
from textbook.study.reviewlog import Event, append_event, read_events
from textbook.study.schedule import CardState, replay
from textbook.study.settings import Settings, read_settings, write_settings

#: The note types a page can be opened for, and a wikilink can land on. A
#: query (a filed answer) has a page but no place in the tree or coverage,
#: which come from the taxonomy, not from this list.
PAGE_TYPES = ("outcome", "concept", "unit", "query")


@dataclass(frozen=True)
class NoteRef:
    """One note the app can open: where it is and what else it answers to."""

    stem: str
    kind: str
    path: Path
    aliases: tuple[str, ...] = ()


@dataclass
class Session:
    """One sitting: the cards queued for it and how far through them we are.

    Sessions live in memory only. The answers given in one are in the review
    log under its id, which is what the summary is built from; losing a
    session to a restart loses the queue, never an answer.
    """

    id: str
    queue: list[str]
    scope: str
    position: int = 0
    shown_at: datetime | None = None
    revealed_at: datetime | None = None
    answers: list[dict] = field(default_factory=list)
    requeued: set[str] = field(default_factory=set)

    @property
    def current(self) -> str | None:
        return self.queue[self.position] if self.position < len(self.queue) else None

    @property
    def finished(self) -> bool:
        return self.position >= len(self.queue)


def _aliases_of(meta: dict) -> tuple[str, ...]:
    raw = meta.get("aliases") or []
    return tuple(str(a) for a in raw) if isinstance(raw, list) else ()


def _read_meta(path: Path) -> dict:
    """A note's frontmatter as a mapping, or nothing if it will not read."""
    import frontmatter

    try:
        return dict(frontmatter.loads(path.read_text(encoding="utf-8")).metadata)
    except Exception:  # a note that will not parse is lint's to report, not ours
        return {}


class StudyState:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.sessions: dict[str, Session] = {}
        self.common: dict = {}
        self._lock = threading.RLock()
        self.reload()

    # -- loading --------------------------------------------------------------

    def reload(self) -> None:
        """Read the vault again: settings, notes, cards, then the log."""
        with self._lock:
            self.settings: Settings = read_settings(self.root)
            report = compile_cards(self.root, write=False)
            self.cards: list[dict] = list(report.cards)
            #: Why the card list is empty when it should not be: one malformed
            #: card fails the whole compile, and a page must be able to say so.
            self.card_problems: list[str] = [f"{p.path}: {p.message}" for p in report.problems]
            self.by_id: dict[str, dict] = {card["id"]: card for card in self.cards if card.get("id")}
            self.notes: dict[str, NoteRef] = {}
            self._by_alias: dict[str, str] = {}
            for kind in PAGE_TYPES:
                base = self.root / TYPED_DIRS[kind]
                if not base.is_dir():
                    continue
                for path in sorted(base.glob("*.md")):
                    ref = NoteRef(path.stem, kind, path, _aliases_of(_read_meta(path)))
                    self.notes[path.stem] = ref
            for ref in self.notes.values():
                for alias in ref.aliases:
                    self._by_alias.setdefault(alias.casefold(), ref.stem)
            self._by_fold = {stem.casefold(): stem for stem in self.notes}
            self._trees: dict[int, Node] = {}
            self._backlinks: dict[str, list[str]] | None = None
            self.replay_log()
            self._fill_common()

    def replay_log(self) -> None:
        with self._lock:
            self.events: list[Event] = read_events(self.root)
            self.states: dict[str, CardState] = replay(self.events, known=set(self.by_id))

    def _fill_common(self) -> None:
        """The context every page gets. Updated in place: the app holds this
        same dict, so a changed setting shows on the next request."""
        self.common.clear()
        self.common.update(
            settings=self.settings,
            labels=catalogue.labels(self.root),
            levels=catalogue.levels(self.root),
            theme=self.settings.theme,
        )

    # -- what there is --------------------------------------------------------

    def tree(self, level: int | None = None) -> Node:
        """The catalogue for one level (the current one by default). Raises
        `catalogue.CatalogueError` when the level is not in the taxonomy."""
        level = self.settings.level if level is None else level
        with self._lock:
            if level not in self._trees:
                self._trees[level] = catalogue.build_tree(self.root, level, self.cards)
            return self._trees[level]

    def approved(self, level: int | None = None) -> set[str]:
        return catalogue.approved_notes(self.tree(level), self.settings.new_cards_from)

    def answered(self) -> dict[str, tuple[int, int]]:
        """Card id → (answers, correct), the shape `catalogue.coverage` takes."""
        return {cid: (s.answers, s.correct) for cid, s in self.states.items() if s.answers}

    def note(self, target: str) -> NoteRef | None:
        """The note a stem or alias names; exact stem first, then alias, then
        either ignoring case. Never touches the filesystem with `target`."""
        if target in self.notes:
            return self.notes[target]
        folded = target.casefold()
        stem = self._by_alias.get(folded) or self._by_fold.get(folded)
        return self.notes.get(stem) if stem else None

    def resolve(self, target: str) -> str | None:
        """A wikilink target → the page that shows it, or None for no note."""
        ref = self.note(target.split("#", 1)[0].strip())
        return f"/note/{ref.stem}" if ref else None

    @property
    def backlinks(self) -> dict[str, list[str]]:
        """Stem → the notes linking to it. Slow over a whole vault, so it is
        worked out on first use and kept until the next reload."""
        with self._lock:
            if self._backlinks is None:
                self._backlinks = self._with_routes(compute_backlinks(self.root))
            return self._backlinks

    def _with_routes(self, links: dict[str, list[str]]) -> dict[str, list[str]]:
        """A filed answer names the outcomes and concepts it was routed
        through in frontmatter, not in its body; it links to each of them."""
        merged = {stem: set(sources) for stem, sources in links.items()}
        for ref in self.notes.values():
            if ref.kind != "query":
                continue
            meta = _read_meta(ref.path)
            for key in ("outcomes", "concepts"):
                value = meta.get(key) or []
                for target in value if isinstance(value, list) else []:
                    name = str(target).strip().removeprefix("[[").removesuffix("]]")
                    found = self.note(name.split("|", 1)[0].split("#", 1)[0].strip())
                    if found is not None and found.stem != ref.stem:
                        merged.setdefault(found.stem, set()).add(ref.stem)
        return {stem: sorted(sources) for stem, sources in sorted(merged.items())}

    # -- what changes ---------------------------------------------------------

    def record(self, card: str, event: str, *, now: datetime | None = None, **data) -> Event:
        """Append one line to the review log, then bring memory up to date."""
        with self._lock:
            written = append_event(self.root, card, event, now=now, **data)
            self.replay_log()
            return written

    def save_settings(self, settings: Settings) -> None:
        with self._lock:
            write_settings(self.root, settings)
            self.settings = settings
            self._fill_common()

    def new_session(self, queue: list[str], scope: str, *, now: datetime | None = None) -> Session:
        session = Session(
            id=uuid.uuid4().hex[:12],
            queue=list(queue),
            scope=scope,
            shown_at=now or datetime.now(timezone.utc),
        )
        self.sessions[session.id] = session
        return session
