"""Practice: sessions over the card queue, reveal, grading and essay marking.

A session is a queue of card ids held in memory (`StudyState.sessions`);
every answer given in one goes through `StudyState.record` into the review
log under the session's id, and the summary is read back from the log, so
an undone answer drops out of it the same way it drops out of scheduling.

Time is measured here, on the server, never sent by the page: a card's
seconds run from when its front was shown to when it was revealed (or, for
an essay, submitted). Time spent choosing a grade is not time on the
question. A grade that arrives without a reveal is refused, because there
is no honest number of seconds to log for it.

Every id in a URL (node, session) is looked up in the state's own
dictionaries; an unknown one is a 404.

An essay is marked by the owner, or by the tutor with the owner as the
final judge. The submitted answer is held beside the session (keyed by its
id, for the card and position it answers), so asking the tutor sends the
text that was submitted rather than whatever a later form carries, and the
confirm logs that same text. The tutor's ticks arrive pre-set and the owner
may change any of them; the log records the ticks as confirmed, with marker
"ai" when the tutor's marks were shown for this answer and "self" otherwise.
A tutor that fails, stops on budget or replies with nothing readable is an
ordinary outcome: the self-marking form comes back with a plain message.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import anyio
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from textbook.notes import NoteError, parse_note
from textbook.study import catalogue
from textbook.study import tutor as tutor_module
from textbook.study.catalogue import CatalogueError, Node
from textbook.study.marking import MarkingError, PointMark, build_marking_prompt, marking_instructions, parse_marking
from textbook.study.render import render_cloze, render_markdown, render_note
from textbook.study.reviewlog import ANSWERS, effective_events, essay_grade
from textbook.study.schedule import continue_queue, interval_preview, practice_queue, today
from textbook.study.state import Session, StudyState
from textbook.study.web import page, templates

router = APIRouter()

GRADES = {1: "Again", 2: "Hard", 3: "Good", 4: "Easy"}
#: The class a session square takes for each grade given.
SQUARE_CLASSES = {1: "again", 2: "hard", 3: "good", 4: "easy"}
#: The note section the split view opens at.
OPEN_AT_SECTION = "key points"

HINT_FRONT = "Space to reveal"
HINT_GRADES = "1 Again · 2 Hard · 3 Good · 4 Easy"
HINT_UNDO = "Z undo"
HINT_CONTROLS = "S suspend · F flag"
HINT_ESSAY = "Write your answer, then submit; the clock may run past zero"
HINT_MARKING = "Tick the points your answer earned, then confirm"
HINT_CHOOSE = "M mark it myself · T ask the tutor to mark it"
HINT_TUTOR_MARKED = "The tutor's ticks are a proposal: change any of them, then confirm"
#: Marking it oneself, with an answer the tutor could still be asked to mark.
HINT_SELF_ASK = "Tick the points your answer earned, then confirm · T ask the tutor to mark it"

#: What the owner is told when the tutor's marking cannot be used.
MARKING_UNREADABLE = "The tutor's marking could not be read, so mark it yourself below, or ask again."
MARKING_FAILED = "The tutor could not mark this just now, so mark it yourself below, or ask again."
MARKING_TOO_SLOW = "The tutor took too long to mark this, so mark it yourself below, or ask again."
MARKING_BUDGET = "Marking this ran past the budget for one message, so mark it yourself below, or ask again."
MARKING_EMPTY = "There is nothing for the tutor to mark: no answer was written, so it scores zero."
#: The summary's title for a session lost to a restart: the log keeps no scope.
PAST_SESSION = "An earlier session"
#: The route's own limit on one marking, a little past the tutor's own.
DEFAULT_MARKING_TIMEOUT = tutor_module.DEFAULT_TIMEOUT_SECONDS + 15


def _now() -> datetime:
    """The server's clock; tests replace it."""
    return datetime.now(timezone.utc)


# -- lookups --------------------------------------------------------------------


def _state(request: Request) -> StudyState:
    return request.app.state.study


def _session(request: Request, sid: str) -> Session:
    session = _state(request).sessions.get(sid)
    if session is None:
        raise HTTPException(status_code=404)
    return session


def _view(request: Request) -> str:
    return "split" if request.query_params.get("view") == "split" else "single"


def _suffix(view: str) -> str:
    return "?view=split" if view == "split" else ""


def _session_url(session: Session, view: str = "single") -> str:
    if session.finished:
        return f"/practice/session/{session.id}/summary"
    return f"/practice/session/{session.id}{_suffix(view)}"


def _redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url, status_code=303)


def _find_node(state: StudyState, node_id: str) -> Node | None:
    """The tree node with this id in any level, the current level first."""
    current = state.settings.level
    numbers = [current] + [n for n, _ in state.common.get("levels", []) if n != current]
    for number in numbers:
        try:
            tree = state.tree(number)
        except CatalogueError:
            continue
        hit = catalogue.find(tree, node_id)
        if hit is not None:
            return hit
    return None


def _note_stem(card: dict) -> str:
    """The filename stem of the note a card is written in."""
    return card["note"].rsplit("/", 1)[-1].removesuffix(".md")


def _drop_missing(state: StudyState, session: Session) -> None:
    """Cards deleted from their notes since the session began are skipped."""
    while not session.finished and session.current not in state.by_id:
        session.queue.pop(session.position)


def _started(request: Request, session: Session) -> datetime:
    """When the session began, for the top bar's clock."""
    store = getattr(request.app.state, "practice_started", None)
    if store is None:
        store = request.app.state.practice_started = {}
    return store.setdefault(session.id, session.shown_at or _now())


def _live(state: StudyState, session: Session) -> dict:
    """The current card, refusing a finished session."""
    _drop_missing(state, session)
    if session.finished:
        raise HTTPException(status_code=409, detail="the session is finished")
    return state.by_id[session.current]


# -- rendering helpers ------------------------------------------------------------


def _faces(state: StudyState, card: dict) -> tuple[str, str]:
    """A card's question and answer as HTML. A cloze card's question has its
    deletions blanked; its answer is the same text with them shown."""
    resolve = state.resolve
    if card.get("type") == "cloze":
        question = render_cloze(card["front"], reveal=False, resolve=resolve)
        answer = render_cloze(card["front"], reveal=True, resolve=resolve)
        if card.get("back"):
            answer += render_markdown(card["back"], resolve=resolve)
        return question, answer
    return (render_markdown(card["front"], resolve=resolve),
            render_markdown(card.get("back") or "", resolve=resolve))


def _secs_value(secs: float) -> int | float:
    """Seconds as the page and the log carry them: whole when they are."""
    return int(secs) if float(secs).is_integer() else round(secs, 1)


def _allowed_secs(state: StudyState, card: dict) -> int | float:
    return _secs_value((card.get("marks") or 0) * state.settings.minutes_per_mark * 60)


def _countdown_secs(state: StudyState, session: Session, card: dict) -> int | float:
    """What is left of an essay's allowance by the server's clock, counted
    from when its front was first shown; below zero once it has run over.
    A reload starts the page's countdown here, not at the full allowance."""
    shown = session.shown_at or _now()
    gone = max(0.0, (_now() - shown).total_seconds())
    return _secs_value(round(_allowed_secs(state, card) - gone, 1))


def interval_words(gap: timedelta) -> str:
    """A next interval as the owner reads it on a grade button: minutes under
    an hour, hours under a day, days under a month, then months."""
    secs = max(0.0, gap.total_seconds())
    minutes = round(secs / 60)
    if minutes < 60:
        return f"{max(1, minutes)} min"
    hours = round(secs / 3600)
    if hours < 24:
        return f"{hours} hour{'s' if hours != 1 else ''}"
    days = round(secs / 86400)
    if days < 31:
        return f"{days} day{'s' if days != 1 else ''}"
    months = max(1, round(days / 30.44))
    return f"{months} month{'s' if months != 1 else ''}"


def duration_words(secs: float) -> str:
    """Seconds as a short reading: "45 s", "1 min 30 s", "8 min"."""
    whole = int(round(secs))
    if whole < 60:
        return f"{whole} s"
    minutes, rest = divmod(whole, 60)
    return f"{minutes} min {rest} s" if rest else f"{minutes} min"


def _over(taken: float, target: float) -> bool:
    """Whether a time ran over its target, judged on the whole seconds both
    are shown in, so a time that reads the same as the target is never over."""
    return int(round(taken)) > int(round(target))


def _target_secs(state: StudyState, card: dict) -> float:
    """The time a card should take: marks x minutes per mark for an essay,
    the per-card setting for anything else."""
    if card.get("type") == "essay":
        return float(_allowed_secs(state, card))
    return float(state.settings.seconds_per_card)


def _timing(taken: float, target: float) -> dict:
    """Time taken against the target, laid out for the bar: the scale runs to
    1.5 x the target or the time taken, whichever is larger."""
    scale = max(1.5 * target, taken) or 1.0
    return {
        "taken": duration_words(taken),
        "target": duration_words(target),
        "fill": f"{min(1.0, taken / scale):.3f}",
        "tick": f"{min(1.0, target / scale):.3f}",
        "over": _over(taken, target),
    }


def _undoable(state: StudyState, session: Session) -> bool:
    """Whether this session's last answer can be undone. An `undo` in the log
    names only a card, and cancels that card's most recent standing answer;
    so it is allowed only while that answer is this session's own. Once
    another session has answered the same card since, undoing here would
    cancel the other session's answer instead, and is refused."""
    if not session.answers:
        return False
    card = session.answers[-1]["card"]
    for event in reversed(effective_events(state.events)):
        if event.card == card and event.event in ANSWERS:
            return event.data.get("session") == session.id
    return False


def _hint_revealed(can_undo: bool) -> str:
    """The keys open once an answer is shown; Z only when there is something to undo."""
    parts = [HINT_GRADES, HINT_UNDO, HINT_CONTROLS] if can_undo else [HINT_GRADES, HINT_CONTROLS]
    return " · ".join(parts)


#: How many squares the top bar shows. A session over a whole topic queues
#: well over a hundred cards, and that many squares wrap into rows that
#: spill out of the bar; past this number a window around the current card
#: is shown, with the count beside it saying where in the whole it is.
SQUARES_SHOWN = 30


def _square_window(squares: list[str], position: int) -> tuple[int, int]:
    """The slice of `squares` to draw: all of a short session, else
    `SQUARES_SHOWN` of them with the current card a third of the way along,
    so more of what is to come shows than of what is done."""
    total = len(squares)
    if total <= SQUARES_SHOWN:
        return 0, total
    start = max(0, min(position - SQUARES_SHOWN // 3, total - SQUARES_SHOWN))
    return start, start + SQUARES_SHOWN


def _squares(session: Session) -> list[str]:
    """One class per queued card: the grade given (an essay's mapped grade),
    "current" for the card on the sheet, nothing for those still to come."""
    graded = {a["position"]: a for a in session.answers}
    classes = []
    for i in range(len(session.queue)):
        if i in graded:
            classes.append(SQUARE_CLASSES[graded[i]["grade"]])
        elif i == session.position:
            classes.append("current")
        else:
            classes.append("")
    return classes


def _card_context(request: Request, session: Session, view: str) -> dict:
    state = _state(request)
    card = state.by_id[session.current]
    question, answer = _faces(state, card)
    card_state = state.states.get(card["id"])
    can_undo = _undoable(state, session)
    timing = intervals = None
    if session.revealed_at is not None:
        timing = _timing(_seconds(session), _target_secs(state, card))
        if card.get("type") != "essay":
            preview = interval_preview(state.events, card["id"], _now())
            intervals = {grade: interval_words(gap) for grade, gap in preview.items()}
    return {
        "session": session,
        "card": card,
        "question": question,
        "answer": answer,
        "suffix": _suffix(view),
        "outcome": card.get("outcome"),
        "note_stem": _note_stem(card),
        "flagged": bool(card_state and card_state.flagged),
        "can_undo": can_undo,
        "allowed_secs": _allowed_secs(state, card),
        "countdown_secs": _countdown_secs(state, session, card),
        "grades": GRADES,
        "timing": timing,
        "intervals": intervals,
        "hint_front": HINT_FRONT,
        "hint_revealed": _hint_revealed(can_undo),
        "hint_essay": HINT_ESSAY,
        "hint_marking": HINT_MARKING,
    }


def _fragment(request: Request, template: str, **context) -> HTMLResponse:
    return templates.TemplateResponse(request, template, {"request": request, **context})


def _open_at(sections) -> str | None:
    """The slug of the section the split view's note opens at: Key points,
    or none (the top) when the note has no such section."""
    for section in sections:
        if (section.title or "").strip().casefold() == OPEN_AT_SECTION:
            return section.slug
    return None


def _left_pane(state: StudyState, card: dict) -> dict | None:
    """The card's own note, rendered for the split view's left pane."""
    ref = state.notes.get(_note_stem(card))
    if ref is None:
        return None
    try:
        note = parse_note(ref.path.read_text(encoding="utf-8"))
    except (OSError, NoteError):
        return None
    rendered = render_note(note, resolve=state.resolve)
    title = getattr(note.meta, "statement", None) or getattr(note.meta, "title", None) or ref.stem
    return {"stem": ref.stem, "title": title, "sections": rendered.sections,
            "open_at": _open_at(rendered.sections)}


def _scope_title(state: StudyState, scope: str) -> str:
    if scope == "continue":
        return "Continue"
    node = _find_node(state, scope)
    return f"{scope} · {node.title}" if node is not None else scope


# -- starting ---------------------------------------------------------------------


@router.get("/practice")
def practice_index(request: Request) -> HTMLResponse:
    state = _state(request)
    answered = state.answered()
    try:
        tree = state.tree()
    except CatalogueError as e:
        tree, problem = None, str(e)
    else:
        problem = None
    rows = []
    counts = None
    if tree is not None:
        for topic in tree.children:
            units = []
            for unit in topic.children:
                outcomes = [(o, catalogue.coverage(o, answered)) for o in unit.children]
                units.append((unit, catalogue.coverage(unit, answered), outcomes))
            rows.append((topic, catalogue.coverage(topic, answered), units))
        counts = today(state.cards, state.states, state.approved(), state.settings, _now())
    return page(request, "practice_index.html", nav="practice", tree=tree, rows=rows,
                problem=problem, counts=counts, card_problems=state.card_problems)


def _start(request: Request, queue: list[str], scope: str) -> Response:
    state = _state(request)
    if not queue:
        return page(request, "summary.html", nav="practice", nothing_due=True,
                    scope=scope, scope_title=_scope_title(state, scope), session=None)
    session = state.new_session(queue, scope, now=_now())
    _started(request, session)
    return _redirect(_session_url(session, _view(request)))


@router.get("/practice/continue")
def practice_continue(request: Request) -> Response:
    state = _state(request)
    try:
        approved = state.approved()
    except CatalogueError:
        approved = set()
    queue = continue_queue(state.cards, state.states, approved, state.settings, _now())
    return _start(request, queue, "continue")


# -- one card ---------------------------------------------------------------------


@router.get("/practice/session/{sid}")
def session_page(request: Request, sid: str) -> Response:
    state = _state(request)
    session = _session(request, sid)
    _drop_missing(state, session)
    if session.finished:
        return _redirect(_session_url(session))
    view = _view(request)
    context = _card_context(request, session, view)
    card = context["card"]
    revealed = session.revealed_at is not None
    if card.get("type") == "essay" and revealed:
        # A reload shows the stage the essay is at: the marking choice for a
        # submitted answer, or the tutor's ticks as they were shown, without
        # asking the tutor again.
        held = _submitted(request, session)
        if held is not None and held.marks is not None:
            context.update(_marked_context(request, session, held.answer, mode="tutor", marks=held.marks))
        else:
            context.update(_marked_context(request, session, held.answer if held else "", mode="choose"))
    return page(
        request, "practice.html", nav="practice", view=view,
        revealed=revealed,
        squares=_squares(session),
        square_window=_square_window(session.queue, session.position),
        started=_started(request, session).isoformat(),
        scope_title=_scope_title(state, session.scope),
        left=_left_pane(state, card) if view == "split" else None,
        **context,
    )


@router.post("/practice/session/{sid}/reveal")
def reveal(request: Request, sid: str) -> HTMLResponse:
    state = _state(request)
    session = _session(request, sid)
    card = _live(state, session)
    if card.get("type") == "essay":
        raise HTTPException(status_code=409, detail="an essay is revealed by submitting it")
    if session.revealed_at is None:
        session.revealed_at = _now()
    context = _card_context(request, session, _view(request))
    return _fragment(request, "_card.html", revealed=True, fragment=True, **context)


def _advance(session: Session) -> None:
    session.position += 1
    session.shown_at = _now()
    session.revealed_at = None


def _seconds(session: Session) -> float:
    return round(max(0.0, (session.revealed_at - session.shown_at).total_seconds()), 1)


@router.post("/practice/session/{sid}/grade")
async def grade(request: Request, sid: str) -> Response:
    state = _state(request)
    session = _session(request, sid)
    form = await request.form()
    try:
        value = int(str(form.get("grade", "")))
    except ValueError:
        raise HTTPException(status_code=400, detail="grade must be 1, 2, 3 or 4") from None
    if value not in GRADES:
        raise HTTPException(status_code=400, detail="grade must be 1, 2, 3 or 4")
    card = _live(state, session)["id"]
    if state.by_id[card].get("type") == "essay":
        raise HTTPException(status_code=409, detail="an essay is marked, not graded")
    if session.revealed_at is None:
        raise HTTPException(status_code=409, detail="reveal the answer before grading it")
    secs = _seconds(session)
    state.record(card, "review", now=_now(), grade=value, secs=secs, session=session.id)
    requeue = value == 1 and card not in session.requeued
    if requeue:
        session.queue.append(card)
        session.requeued.add(card)
    session.answers.append({"card": card, "position": session.position, "grade": value,
                            "secs": secs, "requeued": requeue})
    _advance(session)
    return _redirect(_session_url(session, _view(request)))


@router.post("/practice/session/{sid}/undo")
def undo(request: Request, sid: str) -> Response:
    state = _state(request)
    session = _session(request, sid)
    if not session.answers:
        raise HTTPException(status_code=409, detail="nothing in this session to undo")
    if not _undoable(state, session):
        raise HTTPException(status_code=409, detail="that card has been answered since, in another session")
    last = session.answers.pop()
    state.record(last["card"], "undo", now=_now())
    if last["requeued"] and session.queue and session.queue[-1] == last["card"]:
        session.queue.pop()
        session.requeued.discard(last["card"])
    session.position = last["position"]
    session.shown_at = _now()
    session.revealed_at = None
    return _redirect(_session_url(session, _view(request)))


@router.post("/practice/session/{sid}/suspend")
def suspend(request: Request, sid: str) -> Response:
    state = _state(request)
    session = _session(request, sid)
    card = _live(state, session)["id"]
    state.record(card, "suspend", now=_now())
    session.queue = [c for i, c in enumerate(session.queue) if i < session.position or c != card]
    session.shown_at = _now()
    session.revealed_at = None
    return _redirect(_session_url(session, _view(request)))


@router.post("/practice/session/{sid}/flag")
def flag(request: Request, sid: str) -> Response:
    state = _state(request)
    session = _session(request, sid)
    card = _live(state, session)["id"]
    current = state.states.get(card)
    state.record(card, "unflag" if current is not None and current.flagged else "flag", now=_now())
    return _redirect(_session_url(session, _view(request)))


# -- essays -----------------------------------------------------------------------


def _essay_card(state: StudyState, session: Session) -> dict:
    card = _live(state, session)
    if card.get("type") != "essay":
        raise HTTPException(status_code=409, detail="the current card is not an essay")
    return card


@dataclass
class Submitted:
    """An essay answer as submitted, for one card at one place in a session,
    and whether the tutor's marks have been shown for it."""

    card: str
    position: int
    answer: str
    tutor_marked: bool = False
    #: The tutor's marks as shown for this answer, so a reload shows them again.
    marks: list[PointMark] | None = None
    #: The tutor is marking this answer now; a second request is refused
    #: so one answer is never paid for twice.
    marking: bool = False


def _submissions(request: Request) -> dict[str, Submitted]:
    store = getattr(request.app.state, "essay_submissions", None)
    if store is None:
        store = request.app.state.essay_submissions = {}
    return store


def _submitted(request: Request, session: Session) -> Submitted | None:
    """The answer submitted for the card now on the sheet, if there is one."""
    held = _submissions(request).get(session.id)
    if (held is None or session.revealed_at is None or held.card != session.current
            or held.position != session.position):
        return None
    return held


def _tutor(request: Request) -> tutor_module.Tutor:
    found = getattr(request.app.state, "tutor", None)
    if found is None:
        found = request.app.state.tutor = tutor_module.AgentTutor()
    return found


async def _ask_tutor(request: Request, tutor_request: tutor_module.TutorRequest) -> tutor_module.TutorReply:
    """Run the tutor in a worker thread so the server keeps answering, and
    give up on it after the route's timeout; an abandoned thread finishes on
    its own and is ignored."""
    tutor = _tutor(request)
    timeout = float(getattr(request.app.state, "tutor_timeout", DEFAULT_MARKING_TIMEOUT))
    with anyio.fail_after(timeout):
        return await anyio.to_thread.run_sync(tutor.reply, tutor_request, abandon_on_cancel=True)


def _tutor_failure(error: tutor_module.TutorError) -> str:
    """A tutor error in words that fit marking. The tutor's own messages are
    written for the chat ("ask something narrower"), which an essay answer
    cannot be, so they are never shown as they are."""
    words = str(error).casefold()
    if "budget" in words:
        return MARKING_BUDGET
    if "too long" in words:
        return MARKING_TOO_SLOW
    return MARKING_FAILED


def _marked_context(request: Request, session: Session, typed: str, *, mode: str,
                    marks: list[PointMark] | None = None, message: str | None = None) -> dict:
    """What _essay_marked.html needs beside the card's own context. `mode` is
    "choose" (just submitted: mark it myself, or ask the tutor), "self" (the
    rubric to tick) or "tutor" (the rubric pre-ticked by the tutor, with its
    quotes and comments)."""
    state = _state(request)
    rubric = state.by_id[session.current].get("rubric") or []
    rows = []
    for i, point in enumerate(rubric):
        mark = marks[i] if marks is not None and i < len(marks) else None
        rows.append({
            "index": i,
            "point": point.get("point"),
            "marks": point.get("marks"),
            "ticked": bool(mark and mark.awarded),
            "evidence": mark.evidence if mark and mark.awarded else None,
            "comment_html": render_markdown(mark.comment, resolve=state.resolve) if mark and mark.comment else None,
        })
    can_ask = bool(typed.strip())
    self_hint = HINT_SELF_ASK if can_ask else HINT_MARKING
    hint = {"choose": HINT_CHOOSE, "tutor": HINT_TUTOR_MARKED}.get(mode, self_hint)
    return {
        "essay_marked": True, "typed": typed, "mode": mode, "rows": rows,
        "total": sum(int(r["marks"] or 0) for r in rows if r["ticked"]), "message": message,
        "essay_hint": hint, "self_hint": self_hint, "can_ask": can_ask,
    }


def _marked_fragment(request: Request, session: Session, typed: str, *, mode: str,
                     marks: list[PointMark] | None = None, message: str | None = None) -> HTMLResponse:
    """The submitted essay, as the fragment that replaces the card."""
    context = _card_context(request, session, _view(request))
    context.update(_marked_context(request, session, typed, mode=mode, marks=marks, message=message))
    return _fragment(request, "_essay_marked.html", fragment=True, **context)


@router.post("/practice/session/{sid}/essay/submit")
async def essay_submit(request: Request, sid: str) -> HTMLResponse:
    state = _state(request)
    session = _session(request, sid)
    form = await request.form()
    card = _essay_card(state, session)
    if session.revealed_at is None:
        session.revealed_at = _now()
    typed = str(form.get("answer") or "")
    _submissions(request)[session.id] = Submitted(card["id"], session.position, typed)
    return _marked_fragment(request, session, typed, mode="choose")


@router.post("/practice/session/{sid}/essay/mark")
async def essay_mark(request: Request, sid: str) -> HTMLResponse:
    state = _state(request)
    session = _session(request, sid)
    card = _essay_card(state, session)
    held = _submitted(request, session)
    if held is None:
        raise HTTPException(status_code=409, detail="submit the essay before asking for it to be marked")
    rubric = card.get("rubric") or []
    if not held.answer.strip():
        return _marked_fragment(request, session, held.answer, mode="self", message=MARKING_EMPTY)
    if held.marking:
        raise HTTPException(status_code=409, detail="the tutor is already marking this answer")
    if held.marks is not None:
        return _marked_fragment(request, session, held.answer, mode="tutor", marks=held.marks)
    tutor_request = tutor_module.TutorRequest(
        root=state.root,
        system=marking_instructions(),
        prompt=build_marking_prompt(str(card.get("front") or ""), rubric, str(card.get("back") or ""), held.answer),
    )
    held.marking = True
    try:
        try:
            reply = await _ask_tutor(request, tutor_request)
        finally:
            held.marking = False
        marks = parse_marking(reply.text or "", rubric, held.answer)
    except MarkingError:
        failure = MARKING_UNREADABLE
    except tutor_module.TutorError as error:
        failure = _tutor_failure(error)
    except TimeoutError:
        failure = MARKING_TOO_SLOW
    except Exception:  # whatever went wrong, the owner's answer is not lost to an error page
        failure = MARKING_FAILED
    else:
        # The session may have moved on while the tutor was thinking; marks
        # for an answer no longer on the sheet are not shown against it.
        if _submitted(request, session) is not held:
            raise HTTPException(status_code=409, detail="the session moved on while the essay was being marked")
        held.tutor_marked = True
        held.marks = marks
        return _marked_fragment(request, session, held.answer, mode="tutor", marks=marks)
    return _marked_fragment(request, session, held.answer, mode="self", message=failure)


@router.post("/practice/session/{sid}/essay/confirm")
async def essay_confirm(request: Request, sid: str) -> Response:
    state = _state(request)
    session = _session(request, sid)
    form = await request.form()
    card = _essay_card(state, session)
    if session.revealed_at is None:
        raise HTTPException(status_code=409, detail="submit the essay before marking it")
    held = _submitted(request, session)
    rubric = card.get("rubric") or []
    points: set[int] = set()
    for raw in form.getlist("points"):
        try:
            index = int(str(raw))
        except ValueError:
            raise HTTPException(status_code=400, detail=f"rubric point {raw!r} is not a number") from None
        if not 0 <= index < len(rubric):
            raise HTTPException(status_code=400, detail=f"rubric point {index} is not on this card")
        points.add(index)
    ticked = sorted(points)
    marks = sum(rubric[i]["marks"] for i in ticked)
    maximum = int(card["marks"])
    secs = _seconds(session)
    state.record(
        card["id"], "essay", now=_now(), points=ticked, marks=marks, max=maximum, secs=secs,
        allowed_secs=_allowed_secs(state, card), session=session.id,
        marker="ai" if held is not None and held.tutor_marked else "self",
        answer=held.answer if held is not None else str(form.get("answer") or ""),
    )
    _submissions(request).pop(session.id, None)
    session.answers.append({"card": card["id"], "position": session.position,
                            "grade": essay_grade(marks, maximum), "secs": secs, "requeued": False})
    _advance(session)
    return _redirect(_session_url(session, _view(request)))


# -- the end ----------------------------------------------------------------------


@router.get("/practice/session/{sid}/summary")
def summary(request: Request, sid: str) -> HTMLResponse:
    """Built from the log, so a session lost to a restart still has its
    summary; one neither in memory nor in the log is a 404."""
    state = _state(request)
    session = state.sessions.get(sid)
    answers = [
        e for e in effective_events(state.events)
        if e.event in ANSWERS and e.data.get("session") == sid
    ]
    if session is None and not answers:
        raise HTTPException(status_code=404)
    scope = session.scope if session is not None else None
    done = len(answers)
    correct = sum(
        1 for e in answers
        if (essay_grade(e.data["marks"], e.data["max"]) if e.event == "essay" else e.data["grade"]) >= 2
    )
    essays = [e for e in answers if e.event == "essay"]
    targets = [
        float(e.data["allowed_secs"]) if e.event == "essay" else float(state.settings.seconds_per_card)
        for e in answers
    ]
    over = sum(1 for e, target in zip(answers, targets) if _over(float(e.data["secs"]), target))
    touched: list[tuple[str, str | None]] = []
    for e in answers:
        card = state.by_id.get(e.card)
        if card is None:
            continue
        stem = card.get("outcome") or card.get("concept") or _note_stem(card)
        if all(stem != seen for seen, _ in touched):
            touched.append((stem, f"/note/{stem}" if stem in state.notes else None))
    return page(
        request, "summary.html", nav="practice", nothing_due=False, session=session,
        scope=scope, scope_title=_scope_title(state, scope) if scope is not None else PAST_SESSION,
        done=done,
        accuracy=round(100 * correct / done) if done else None,
        average=sum(float(e.data["secs"]) for e in answers) / done if done else None,
        average_words=duration_words(sum(float(e.data["secs"]) for e in answers) / done) if done else None,
        target=duration_words(sum(targets) / done) if done else None,
        over=over,
        essays=len(essays),
        essay_marks=sum(e.data["marks"] for e in essays),
        essay_max=sum(e.data["max"] for e in essays),
        touched=touched,
        remaining=max(0, len(session.queue) - session.position) if session is not None else 0,
    )


@router.get("/practice/{node_id}")
def practice_node(request: Request, node_id: str) -> Response:
    state = _state(request)
    node = _find_node(state, node_id)
    if node is None:
        # A concept note is in no level's tree, so its cards are reached by
        # the note itself. The stem is only ever looked up, never joined to a path.
        ref = state.notes.get(node_id)
        if ref is None or ref.kind != "concept":
            raise HTTPException(status_code=404)
        rel = ref.path.relative_to(state.root).as_posix()
        own = [card["id"] for card in state.cards if card.get("note") == rel and card.get("id")]
        queue = [c for c in practice_queue(own, state.states, _now()) if c in state.by_id]
        return _start(request, queue, ref.stem)
    queue = [c for c in practice_queue(catalogue.cards_under(node), state.states, _now()) if c in state.by_id]
    return _start(request, queue, node.id)
