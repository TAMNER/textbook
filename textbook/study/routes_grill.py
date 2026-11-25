"""Grill: explain one outcome aloud, be marked against its note, answer one follow-up.

`GET /grill` says which outcome is next and why. `GET /grill/{outcome}`
opens an attempt on it: the statement, a recorder, a box, and nothing from
the note. `POST /grill/transcribe` turns a recording into text for the box.
`POST /grill/attempt/{id}/mark` puts the explanation to the marker and shows
each key point with its verdict, and the follow-up question;
`POST /grill/attempt/{id}/followup` marks the weakest point again in the
light of the answer to it.

The key points never reach the page before the marking does: the page for
an attempt is built from the outcome's statement alone.

Each marking that succeeds is logged at once (`grill`, see `reviewlog`), the
follow-up as a second line for the same explanation, so an attempt left at
the follow-up is still on record. A marker that fails, runs out of time or
replies with something unreadable logs nothing, and the page keeps what was
said so it can be sent again.

Attempts are held in memory, a bounded number of them, as conversations are.
The marker is the tutor in the app state and the transcriber is beside it,
so tests hand in fakes.
"""

from __future__ import annotations

import threading
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime, timezone

import anyio
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse

from textbook.study import catalogue, grill
from textbook.study import transcribe as transcribe_module
from textbook.study import tutor as tutor_module
from textbook.study.render import render_markdown
from textbook.study.state import StudyState
from textbook.study.web import page, templates
from textbook.write import split_frontmatter

router = APIRouter()

#: The longest explanation accepted, in characters: ten minutes of fast speech.
MAX_ANSWER = 12000
#: Attempts kept in memory; the oldest goes first.
MAX_ATTEMPTS = 32
#: The most seconds one explanation is logged as taking; past it the page
#: was left open, and a day in the log would swamp every average.
MAX_SECS = 3600.0
#: How many outcomes the index lists after the next one.
LISTED = 8
DEFAULT_TIMEOUT = tutor_module.DEFAULT_TIMEOUT_SECONDS + 15

FAILED = "The explanation could not be marked just now. Nothing was recorded; send it again in a moment."
TOO_SLOW = "The marker took too long. Nothing was recorded; send it again."
UNREADABLE = "The marker's reply could not be read. Nothing was recorded; send it again."


@dataclass
class Attempt:
    id: str
    outcome: str
    statement: str
    points: list[str]
    started: datetime
    answer: str = ""
    verdicts: list[grill.PointVerdict] = field(default_factory=list)
    question: str | None = None
    #: The key point the follow-up is aimed at.
    target: int | None = None
    followed_up: bool = False
    #: A marking is under way; a second request is refused so one
    #: explanation is never paid for twice.
    marking: bool = False


class Attempts:
    def __init__(self) -> None:
        self._items: OrderedDict[str, Attempt] = OrderedDict()
        self._lock = threading.Lock()

    def start(self, outcome: str, statement: str, points: list[str], now: datetime) -> Attempt:
        attempt = Attempt(uuid.uuid4().hex[:12], outcome, statement, points, now)
        with self._lock:
            self._items[attempt.id] = attempt
            while len(self._items) > MAX_ATTEMPTS:
                self._items.popitem(last=False)
        return attempt

    def find(self, attempt_id: str) -> Attempt | None:
        with self._lock:
            return self._items.get(attempt_id)

    def claim(self, attempt: Attempt) -> bool:
        """Mark the attempt as being marked; False when it already is."""
        with self._lock:
            if attempt.marking:
                return False
            attempt.marking = True
            return True

    def release(self, attempt: Attempt) -> None:
        with self._lock:
            attempt.marking = False


def _attempts(request: Request) -> Attempts:
    store = getattr(request.app.state, "grill_attempts", None)
    if store is None:
        store = request.app.state.grill_attempts = Attempts()
    return store


def _study(request: Request) -> StudyState:
    return request.app.state.study


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _tutor(request: Request) -> tutor_module.Tutor:
    found = getattr(request.app.state, "tutor", None)
    if found is None:
        found = request.app.state.tutor = tutor_module.AgentTutor()
    return found


def _transcriber(request: Request) -> transcribe_module.Transcriber:
    found = getattr(request.app.state, "transcriber", None)
    if found is None:
        found = request.app.state.transcriber = transcribe_module.WhisperTranscriber()
    return found


# -- what can be asked --------------------------------------------------------------


def _outcomes(study: StudyState) -> list[catalogue.Node]:
    try:
        return catalogue.outcomes_under(study.tree())
    except catalogue.CatalogueError:
        return []


def _key(study: StudyState, outcome: str) -> list[str]:
    """The outcome note's key points, read from the path the state holds."""
    ref = study.notes.get(outcome)
    if ref is None or ref.kind != "outcome":
        return []
    try:
        _, body = split_frontmatter(ref.path.read_text(encoding="utf-8"))
    except OSError:
        return []
    return grill.key_points(body)


def _queue(study: StudyState, now: datetime) -> list[catalogue.Node]:
    nodes = {o.id: o for o in _outcomes(study)}
    order = grill.queue([(o.id, o.card_ids) for o in nodes.values()], study.answered(), study.events, now)
    return [nodes[o] for o in order if _key(study, o)]


def _why(study: StudyState, node: catalogue.Node, stood: dict) -> str:
    standing = stood.get(node.id)
    if standing is None:
        answers = sum(study.answered().get(c, (0, 0))[0] for c in node.card_ids)
        correct = sum(study.answered().get(c, (0, 0))[1] for c in node.card_ids)
        return f"not grilled yet · cards {round(100 * correct / answers)}% right" if answers else "not grilled yet"
    when = standing.when.astimezone().strftime("%-d %b")
    return f"{'passed' if standing.passed else 'not passed'} on {when}"


# -- pages --------------------------------------------------------------------------


@router.get("/grill", response_class=HTMLResponse)
def grill_index(request: Request) -> HTMLResponse:
    study = _study(request)
    now = _now()
    queue = _queue(study, now)
    stood = grill.standings(study.events)
    rows = [{"id": o.id, "title": o.title, "why": _why(study, o, stood)} for o in queue[: LISTED + 1]]
    done_today = sum(1 for e in study.events if e.event == "grill" and not e.data["followup"]
                     and e.ts.astimezone().date() == now.astimezone().date())
    return page(request, "grill_index.html", nav="grill", next=rows[0] if rows else None, rows=rows[1:],
                waiting=max(0, len(queue) - 1 - LISTED), done_today=done_today,
                target_minutes=grill.TARGET_SECS // 60, counted=grill.COUNTED)


@router.get("/grill/{outcome_id}", response_class=HTMLResponse)
def grill_start(request: Request, outcome_id: str) -> HTMLResponse:
    study = _study(request)
    node = next((o for o in _outcomes(study) if o.id == outcome_id), None)
    if node is None:
        raise HTTPException(status_code=404)
    points = _key(study, node.id)
    if not points:
        return page(request, "grill.html", nav="grill", outcome=node, attempt=None, target="", max_answer=MAX_ANSWER)
    attempt = _attempts(request).start(node.id, node.title, points, _now())
    return page(request, "grill.html", nav="grill", outcome=node, attempt=attempt,
                target=f"{grill.TARGET_SECS // 60} minutes", counted=grill.counted(len(points)),
                max_answer=MAX_ANSWER)


@router.post("/grill/transcribe")
async def grill_transcribe(request: Request) -> JSONResponse:
    form = await request.form()
    upload = form.get("audio")
    if upload is None or not hasattr(upload, "read"):
        raise HTTPException(status_code=400, detail="No recording was sent.")
    audio = await upload.read()
    if not audio:
        raise HTTPException(status_code=400, detail="The recording was empty.")
    if len(audio) > transcribe_module.MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="That recording is too long.")
    transcriber = _transcriber(request)
    try:
        text = await anyio.to_thread.run_sync(transcriber.transcribe, audio)
    except transcribe_module.TranscribeError as error:
        return JSONResponse({"error": str(error)}, status_code=200)
    except Exception:
        return JSONResponse({"error": "That recording could not be turned into text. Try again, or type."})
    return JSONResponse({"text": text})


# -- marking ------------------------------------------------------------------------


async def _marked(request: Request, attempt: Attempt, prompt: str, said: list[str]) -> grill.Grilling | str:
    """The marker's checked reply, or the words to show when there is none."""
    study = _study(request)
    tutor_request = tutor_module.TutorRequest(root=study.root, system=grill.grill_instructions(), prompt=prompt)
    timeout = float(getattr(request.app.state, "tutor_timeout", DEFAULT_TIMEOUT))
    try:
        with anyio.fail_after(timeout):
            reply = await anyio.to_thread.run_sync(_tutor(request).reply, tutor_request, abandon_on_cancel=True)
        return grill.parse_grilling(reply.text or "", len(attempt.points), said)
    except TimeoutError:
        return TOO_SLOW
    except grill.GrillError:
        return UNREADABLE
    except tutor_module.TutorError as error:
        return TOO_SLOW if "too long" in str(error).casefold() else FAILED
    except Exception:
        return FAILED


def _fragment(request: Request, attempt: Attempt, *, message: str | None = None) -> HTMLResponse:
    study = _study(request)
    levels = [v.verdict for v in attempt.verdicts]
    rows = [{
        "point_html": render_markdown(attempt.points[v.index], resolve=study.resolve),
        "verdict": v.name, "evidence": v.evidence, "comment": v.comment,
        "target": v.index == attempt.target,
    } for v in attempt.verdicts]
    counts = {name: sum(1 for v in attempt.verdicts if v.name == name) for name in grill.VERDICTS}
    return templates.TemplateResponse(request, "_grill_marked.html", {
        "request": request, "attempt": attempt, "rows": rows, "counts": counts, "message": message,
        "passed": grill.passed(levels) if levels else None,
        "percent": round(100 * grill.share(levels)) if levels else None,
        "counted": grill.counted(len(levels)), "total": len(levels),
        "ask": attempt.question if attempt.verdicts and not attempt.followed_up else None,
        "gaps": any(v.verdict != grill.HIT for v in attempt.verdicts),
        "back_days": (grill.PASSED_GAP_DAYS if levels and grill.passed(levels) else grill.FAILED_GAP_DAYS),
        "max_answer": MAX_ANSWER,
    })


def _record(request: Request, attempt: Attempt, answer: str, *, followup: bool) -> None:
    levels = [v.verdict for v in attempt.verdicts]
    secs = min(MAX_SECS, max(0.0, (_now() - attempt.started).total_seconds()))
    _study(request).record(attempt.outcome, "grill", points=levels, passed=grill.passed(levels),
                           secs=round(secs, 1), answer=answer, followup=followup)


def _text(form, name: str) -> str:
    text = str(form.get(name) or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="Say or type your explanation first.")
    if len(text) > MAX_ANSWER:
        raise HTTPException(status_code=413, detail=f"An explanation may be at most {MAX_ANSWER} characters.")
    return text


def _attempt(request: Request, attempt_id: str) -> Attempt:
    attempt = _attempts(request).find(attempt_id)
    if attempt is None:
        raise HTTPException(status_code=404)
    return attempt


@router.post("/grill/attempt/{attempt_id}/mark", response_class=HTMLResponse)
async def grill_mark(request: Request, attempt_id: str) -> HTMLResponse:
    attempt = _attempt(request, attempt_id)
    answer = _text(await request.form(), "answer")
    if attempt.verdicts:  # marked already (a double send): show it again, mark nothing
        return _fragment(request, attempt)
    store = _attempts(request)
    if not store.claim(attempt):
        raise HTTPException(status_code=409, detail="This explanation is being marked.")
    try:
        result = await _marked(request, attempt, grill.build_grill_prompt(attempt.statement, attempt.points, answer),
                               [answer])
        if isinstance(result, str):
            return _fragment(request, attempt, message=result)
        attempt.answer = answer
        attempt.verdicts = result.points
        attempt.target = grill.weakest([v.verdict for v in result.points])
        attempt.question = result.follow_up
        _record(request, attempt, answer, followup=False)
        return _fragment(request, attempt)
    finally:
        store.release(attempt)


@router.post("/grill/attempt/{attempt_id}/followup", response_class=HTMLResponse)
async def grill_followup(request: Request, attempt_id: str) -> HTMLResponse:
    attempt = _attempt(request, attempt_id)
    reply = _text(await request.form(), "answer")
    if not attempt.verdicts or not attempt.question:
        raise HTTPException(status_code=409, detail="There is no follow-up to answer.")
    if attempt.followed_up:
        return _fragment(request, attempt)
    store = _attempts(request)
    if not store.claim(attempt):
        raise HTTPException(status_code=409, detail="This answer is being marked.")
    try:
        # With every point a hit the question goes beneath the outcome: there
        # is no point to mark again, and the answer is kept with the record.
        if attempt.target is not None:
            prompt = grill.build_grill_prompt(attempt.statement, attempt.points, attempt.answer,
                                              follow_up=(attempt.target, attempt.question, reply))
            result = await _marked(request, attempt, prompt, [attempt.answer, reply])
            if isinstance(result, str):
                return _fragment(request, attempt, message=result)
            again = result.points[attempt.target]
            if again.comment != grill.OMITTED:
                attempt.verdicts = [again if v.index == attempt.target else v for v in attempt.verdicts]
        attempt.followed_up = True
        _record(request, attempt, f"{attempt.answer}\n\n[Follow-up: {attempt.question}]\n\n{reply}", followup=True)
        return _fragment(request, attempt)
    finally:
        store.release(attempt)
