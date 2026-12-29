"""Chat: the tutor panel beside a note or a card.

Three routes. `GET /chat/panel` draws the empty panel for whatever is open;
`POST /chat/ask` takes one message, asks the tutor, and returns the owner's
message and the tutor's reply as a fragment the page appends to the thread;
`POST /chat/file` files one of those replies into the vault as a query note
(see `filing`), once, and returns a fragment saying where it went or why it
could not go.

What is open arrives as a card id or a note stem and is looked up in the
state's own dictionaries; anything unknown is a 404, and nothing from the
request reaches a filesystem path. The tutor is taken from the app state so
tests can hand in a fake; the real one is made on first use.

Conversations are held in memory only, a bounded number of them and a
bounded number of exchanges in each. A conversation belongs to the card or
note it began on: a message about anything else starts a new one, so a new
card never inherits the last card's thread. Only completed exchanges are
kept: a failed reply is shown, not remembered.

Each completed exchange is numbered within its conversation. Only a reply
the owner could stand behind is offered for filing: a successful one, not a
hint given before the reveal, and not one beside a unit hub or a filed
answer, which no filing can be routed from. The number of one that is not offered,
like a conversation that is not known, is a 404.

Failure is ordinary. A tutor that raises, refuses on budget or runs out of
time produces a plain message in the thread with status 200, the owner's
message shown above it, and an `X-Chat-Failed` header so the page knows to
keep what was typed in the box.
"""

from __future__ import annotations

import asyncio
import json
import re
import threading
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from urllib.parse import quote as url_quote

import anyio
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, StreamingResponse

from textbook.study import tutor as tutor_module
from textbook.study.filing import FilingError, file_answer
from textbook.study.render import render_markdown
from textbook.study.state import StudyState
from textbook.study.tutor import CardContext, Context, NoteContext, Turn, TutorError, TutorRequest, card_texts
from textbook.study.web import templates
from textbook.write import split_frontmatter, wikilinks_in

router = APIRouter()

#: The longest message the owner may send, in characters. Longer is refused
#: (413) rather than cut: a cut question is a different question.
MAX_MESSAGE = 4000
#: The longest quote attached from the page. Longer is cut: the start of a
#: selection still says what it is about.
MAX_QUOTE = 1500
#: Completed exchanges kept per conversation; older ones drop off the front.
MAX_TURNS = 8
#: Conversations kept in memory; the least recently used goes first.
MAX_CONVERSATIONS = 32
#: Exchanges per conversation that can still be filed; older ones drop off.
MAX_FILABLE = 2 * MAX_TURNS
#: The most outcomes a filed answer from a concept note is routed through.
MAX_FILED_OUTCOMES = 5
#: The longest phrase the tutor may point at on the page.
MAX_HIGHLIGHT = 120
#: The route's own limit, a little past the tutor's, so the tutor's own
#: timeout message wins when both would fire.
DEFAULT_ROUTE_TIMEOUT = tutor_module.DEFAULT_TIMEOUT_SECONDS + 15

STARTERS_CARD = ("I don't understand this question", "Walk me through it step by step")
STARTERS_NOTE = ("Test me on this", "What should I be able to explain here?")

_HIGHLIGHT = re.compile(r"\[\[\s*highlight\s*:\s*(.*?)\s*\]\]", re.IGNORECASE | re.DOTALL)


# -- conversations ----------------------------------------------------------------


@dataclass
class Exchange:
    """One completed exchange, kept so its reply can be filed."""

    message: str
    reply: str
    #: Whether the reply carries the "File this answer" control.
    filable: bool
    #: What a successful filing returned; a second request gets it again.
    filed: dict | None = None


@dataclass
class Conversation:
    id: str
    #: ("card", id) or ("note", stem): what the conversation is about.
    about: tuple[str, str]
    turns: list[Turn] = field(default_factory=list)
    exchanges: OrderedDict[int, Exchange] = field(default_factory=OrderedDict)
    next_index: int = 0


class Conversations:
    """The conversations in memory, bounded, safe across worker threads."""

    def __init__(self) -> None:
        self._items: OrderedDict[str, Conversation] = OrderedDict()
        self._lock = threading.Lock()
        #: Held for the whole of one filing, so a double click files once.
        self.filing_lock = threading.Lock()

    def find(self, conversation_id: str) -> Conversation | None:
        with self._lock:
            return self._items.get(conversation_id)

    def get_or_start(self, conversation_id: str, about: tuple[str, str]) -> Conversation:
        """The conversation named, if it exists and is about the same thing;
        otherwise a new one."""
        with self._lock:
            found = self._items.get(conversation_id)
            if found is not None and found.about == about:
                self._items.move_to_end(found.id)
                return found
            started = Conversation(id=uuid.uuid4().hex[:16], about=about)
            self._items[started.id] = started
            while len(self._items) > MAX_CONVERSATIONS:
                self._items.popitem(last=False)
            return started

    def history(self, conversation: Conversation) -> list[Turn]:
        with self._lock:
            return list(conversation.turns)

    def add_exchange(self, conversation: Conversation, message: str, reply: str, *, filable: bool = False) -> int:
        """Keep one completed exchange; returns its number in the conversation."""
        with self._lock:
            conversation.turns += [Turn("owner", message), Turn("tutor", reply)]
            del conversation.turns[: max(0, len(conversation.turns) - 2 * MAX_TURNS)]
            index = conversation.next_index
            conversation.next_index += 1
            conversation.exchanges[index] = Exchange(message, reply, filable)
            while len(conversation.exchanges) > MAX_FILABLE:
                conversation.exchanges.popitem(last=False)
            return index


def _conversations(request: Request) -> Conversations:
    state = request.app.state
    store = getattr(state, "chat_conversations", None)
    if store is None:
        store = state.chat_conversations = Conversations()
    return store


def _tutor(request: Request) -> tutor_module.Tutor:
    state = request.app.state
    found = getattr(state, "tutor", None)
    if found is None:
        found = state.tutor = tutor_module.AgentTutor()
    return found


# -- what is open -----------------------------------------------------------------


@dataclass(frozen=True)
class Open:
    """What the panel is for, looked up: the tutor's context, and what the
    form carries back."""

    context: Context
    about: tuple[str, str]
    card: str | None
    note: str | None


def _study(request: Request) -> StudyState:
    return request.app.state.study


def _lookup(request: Request, card: str, note: str, revealed: bool) -> Open:
    study = _study(request)
    if card:
        found = study.by_id.get(card)
        if found is None:
            raise HTTPException(status_code=404)
        question, answer = card_texts(found)
        note_path = str(found.get("note") or "")
        context = CardContext(
            id=found["id"], card_type=str(found.get("type") or "basic"),
            question=question, answer=answer, revealed=revealed,
            note=Path(note_path).stem, path=note_path,
        )
        return Open(context, ("card", found["id"]), found["id"], None)
    if note:
        ref = study.note(note)
        if ref is None:
            raise HTTPException(status_code=404)
        path = ref.path.relative_to(study.root).as_posix()
        return Open(NoteContext(stem=ref.stem, kind=ref.kind, path=path), ("note", ref.stem), None, ref.stem)
    raise HTTPException(status_code=404)


def _outcome_label(request: Request) -> str:
    labels = (getattr(request.app.state, "common", None) or {}).get("labels")
    return getattr(labels, "outcome", None) or "outcome"


# -- the reply --------------------------------------------------------------------


def split_highlight(text: str) -> tuple[str, str | None]:
    """The reply without its highlight markers, and the first marker's phrase."""
    phrases = [m.strip() for m in _HIGHLIGHT.findall(text)]
    cleaned = _HIGHLIGHT.sub("", text).strip()
    phrase = next((p for p in phrases if p), None)
    if phrase is not None and len(phrase) > MAX_HIGHLIGHT:
        phrase = None
    return cleaned, phrase


def _safe_highlight(phrase: str | None, context: Context) -> str | None:
    """Before the reveal a highlight may point at the question, never at the
    answer: a phrase found in the answer but not in the question is dropped."""
    if phrase is None or not isinstance(context, CardContext) or context.revealed:
        return phrase
    folded = phrase.casefold()
    if folded in context.answer.casefold() and folded not in context.question.casefold():
        return None
    return phrase


async def _ask(request: Request, tutor: tutor_module.Tutor, tutor_request: TutorRequest) -> tutor_module.TutorReply:
    """Run the tutor in a worker thread, so the server keeps answering other
    pages, and give up on it after the route's timeout. A thread cannot be
    killed; one that is given up on finishes on its own and is ignored."""
    timeout = float(getattr(request.app.state, "tutor_timeout", DEFAULT_ROUTE_TIMEOUT))
    with anyio.fail_after(timeout):
        return await anyio.to_thread.run_sync(tutor.reply, tutor_request, abandon_on_cancel=True)


# -- routes -----------------------------------------------------------------------


def _flag(value: object) -> bool:
    return str(value or "").strip() in ("1", "true", "on", "yes")


@router.get("/chat/panel", response_class=HTMLResponse)
def chat_panel(request: Request, card: str = "", note: str = "", revealed: str = "0") -> HTMLResponse:
    shown = _flag(revealed)
    opened = _lookup(request, card, note, shown)
    starters = STARTERS_CARD if opened.card else STARTERS_NOTE
    return templates.TemplateResponse(request, "_chat.html", {
        "request": request, "card": opened.card, "note": opened.note, "revealed": shown,
        "starters": starters, "max_message": MAX_MESSAGE, "max_quote": MAX_QUOTE,
        "hinting": isinstance(opened.context, CardContext) and not shown,
    })


def _note_text(study: StudyState, context: Context) -> str:
    """The body of the note that is open (or that the open card is written
    in), read from the path the state holds for it, never from the request."""
    stem = context.note if isinstance(context, CardContext) else context.stem
    ref = study.notes.get(stem)
    if ref is None:
        return ""
    try:
        _, body = split_frontmatter(ref.path.read_text(encoding="utf-8"))
    except OSError:
        return ""
    return body


@dataclass
class _Asked:
    """One message, checked and ready to put to the tutor."""

    opened: Open
    message: str
    quote: str
    mode: str
    #: Who answers, a key of `tutor.VOICES`; the Socratic one while a hint is all that may be given.
    voice: str
    conversation: Conversation
    prompt: str
    system: str


async def _asked(request: Request) -> _Asked:
    form = await request.form()
    revealed = _flag(form.get("revealed"))
    opened = _lookup(request, str(form.get("card") or "").strip(), str(form.get("note") or "").strip(), revealed)
    message = str(form.get("message") or "").strip()
    if not message:
        raise HTTPException(status_code=400, detail="Write a message first.")
    if len(message) > MAX_MESSAGE:
        raise HTTPException(status_code=413, detail=f"A message may be at most {MAX_MESSAGE} characters.")
    quote = str(form.get("quote") or "").strip()[:MAX_QUOTE]
    mode = str(form.get("mode") or "lead").strip()
    if mode not in tutor_module.MODES:
        mode = "lead"
    voice = str(form.get("voice") or "").strip()
    hinting = isinstance(opened.context, CardContext) and not revealed
    if voice not in tutor_module.VOICES or hinting:
        voice = "socratic"

    store = _conversations(request)
    conversation = store.get_or_start(str(form.get("conversation") or ""), opened.about)
    study = _study(request)
    return _Asked(
        opened=opened, message=message, quote=quote, mode=mode, voice=voice, conversation=conversation,
        system=tutor_module.build_system(study.root, outcome_label=_outcome_label(request), voice=voice),
        prompt=tutor_module.build_prompt(opened.context, store.history(conversation), message, quote,
                                         mode=mode, voice=voice, note_text=_note_text(study, opened.context)),
    )


async def _answer(request: Request, asked: _Asked, on_text=None) -> HTMLResponse:
    """Put the message to the tutor and render the exchange, whatever happens."""
    study = _study(request)
    store = _conversations(request)
    opened = asked.opened
    voice = tutor_module.VOICES[asked.voice]
    tutor_request = TutorRequest(root=study.root, system=asked.system, prompt=asked.prompt, on_text=on_text,
                                 model=voice.model, effort=voice.effort, budget_usd=voice.budget_usd)

    failure: str | None = None
    reply_html = ""
    highlight: str | None = None
    try:
        reply = await _ask(request, _tutor(request), tutor_request)
        text, highlight = split_highlight(reply.text or "")
        if not text:
            raise TutorError("The tutor returned an empty reply. Try again.")
    except TutorError as error:
        failure = str(error) or "The tutor could not answer. Try again."
    except TimeoutError:
        failure = "The tutor took too long to answer. Try again, or ask something narrower."
    except Exception:  # whatever went wrong, the owner's message is not lost to an error page
        failure = "The tutor could not answer just now. Try again in a moment."
    file_index: int | None = None
    if failure is None:
        # Only an answer is filed: not a hint before the reveal, not a
        # leading question, and not a reply beside a note no filing could
        # be routed from. The professor always answers.
        hinting = isinstance(opened.context, CardContext) and not opened.context.revealed
        answered = asked.mode == "tell" or asked.voice == "professor"
        filable = not hinting and answered and _routable(study, opened.about)
        index = store.add_exchange(asked.conversation, asked.message, text, filable=filable)
        file_index = index if filable else None
        reply_html = render_markdown(text, resolve=study.resolve)
        highlight = _safe_highlight(highlight, opened.context)

    response = templates.TemplateResponse(request, "_chat_message.html", {
        "request": request, "message": asked.message, "quote": asked.quote, "reply_html": reply_html,
        "highlight": highlight, "failure": failure, "conversation": asked.conversation.id,
        "file_index": file_index,
    })
    if failure is not None:
        response.headers["X-Chat-Failed"] = "1"
    return response


@router.post("/chat/ask", response_class=HTMLResponse)
async def chat_ask(request: Request) -> HTMLResponse:
    return await _answer(request, await _asked(request))


@router.post("/chat/stream")
async def chat_stream(request: Request) -> StreamingResponse:
    """The same exchange as `/chat/ask`, shown arriving. One JSON object a
    line: `{"text": "..."}` for each piece of the reply as it is written,
    `{"reset": true}` when what came so far was not the reply after all, and
    last `{"html": "...", "failed": bool}`, the finished fragment `/chat/ask`
    would have returned, which replaces whatever the page showed meanwhile.

    The pieces are a courtesy: the fragment is the reply. A tutor that
    cannot stream sends none and the page waits for the fragment."""
    asked = await _asked(request)  # a bad message is refused before the stream opens
    loop = asyncio.get_running_loop()
    pieces: asyncio.Queue = asyncio.Queue()

    def on_text(piece: str | None) -> None:  # called from the tutor's worker thread
        loop.call_soon_threadsafe(pieces.put_nowait, {"reset": True} if piece is None else {"text": piece})

    async def finish() -> None:
        try:
            response = await _answer(request, asked, on_text)
            last = {"html": bytes(response.body).decode("utf-8"),
                    "failed": response.headers.get("X-Chat-Failed") == "1"}
        except Exception:  # the stream must end with a fragment or the page waits for ever
            last = {"html": "", "failed": True}
        await pieces.put(last)

    async def lines():
        task = asyncio.create_task(finish())
        try:
            while True:
                item = await pieces.get()
                yield json.dumps(item) + "\n"
                if "html" in item:
                    return
        finally:
            task.cancel()

    return StreamingResponse(lines(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


# -- filing an answer ---------------------------------------------------------------


def _outcome_stems(study: StudyState, targets) -> list[str]:
    """The outcome notes among some wikilink targets, by the state's own lookup."""
    found: list[str] = []
    for target in targets:
        ref = study.note(str(target).split("#", 1)[0].strip())
        if ref is not None and ref.kind == "outcome" and ref.stem not in found:
            found.append(ref.stem)
    return found


def _concept_outcomes(study: StudyState, stem: str) -> list[str]:
    """The outcome notes a concept links to, then those that link to it, up
    to MAX_FILED_OUTCOMES. The concept is read from the path the state holds
    for it, never from a name in the request."""
    ref = study.notes.get(stem)
    if ref is None or ref.kind != "concept":
        return []
    try:
        _, body = split_frontmatter(ref.path.read_text(encoding="utf-8"))
    except OSError:
        body = ""
    linked = _outcome_stems(study, wikilinks_in(body))
    linking = _outcome_stems(study, study.backlinks.get(stem, []))
    found = list(dict.fromkeys(linked + linking))
    # A concept spans levels; the level being studied comes first.
    current = f"L{study.settings.level}-"
    found.sort(key=lambda s: not s.startswith(current))
    return found[:MAX_FILED_OUTCOMES]


def _filed_outcomes(study: StudyState, about: tuple[str, str]) -> list[str]:
    """The outcomes an answer is routed through, from what was open: a card's
    outcome, the outcome note itself, or a concept's linked outcomes. Anything
    else (a unit hub) gives none, and the filing says so."""
    kind, key = about
    if kind == "card":
        card = study.by_id.get(key) or {}
        if card.get("outcome"):
            return [str(card["outcome"])]
        if card.get("concept"):
            return _concept_outcomes(study, str(card["concept"]))
        return []
    ref = study.notes.get(key)
    if ref is None:
        return []
    if ref.kind == "outcome":
        return [ref.stem]
    if ref.kind == "concept":
        return _concept_outcomes(study, ref.stem)
    return []


def _routable(study: StudyState, about: tuple[str, str]) -> bool:
    """Whether what is open can ever give a filing an outcome: a card, an
    outcome note or a concept note can; a unit hub or a filed answer never
    can, so a reply beside one is not offered for filing at all."""
    kind, key = about
    if kind == "card":
        return True
    ref = study.notes.get(key)
    return ref is not None and ref.kind in ("outcome", "concept")


def _reply_concepts(study: StudyState, reply: str) -> list[str]:
    """The concept notes the reply links to by wikilink, that exist."""
    found: list[str] = []
    for target in wikilinks_in(reply):
        ref = study.note(target)
        if ref is not None and ref.kind == "concept" and ref.stem not in found:
            found.append(ref.stem)
    return found


def _obsidian(path: Path) -> str:
    return "obsidian://open?path=" + url_quote(str(path.resolve()), safe="")


def _file(request: Request, conversation: Conversation, exchange: Exchange) -> dict:
    """File one exchange, or say why not. Runs in a worker thread. A success
    is remembered on the exchange; a refusal wrote nothing and may be tried
    again once the notes have changed."""
    study = _study(request)
    with _conversations(request).filing_lock:
        if exchange.filed is not None:
            return exchange.filed
        try:
            filed = file_answer(
                study.root, question=exchange.message, answer_markdown=exchange.reply,
                outcomes=_filed_outcomes(study, conversation.about),
                concepts=_reply_concepts(study, exchange.reply),
                asked=date.today(), outcome_label=_outcome_label(request),
            )
        except FilingError as error:
            return {"filed_name": None, "filed_reason": str(error)}
        # Reloaded before the result goes back, so the page it links to is
        # one the app already knows.
        # Marked as filed before the vault is read again: the note is on
        # disk, and a reload that fails must not let a retry file it twice.
        exchange.filed = {"filed_name": filed.path.name, "filed_href": _obsidian(filed.path),
                          "filed_page": f"/note/{url_quote(filed.path.stem, safe='')}", "filed_reason": None}
        try:
            study.reload()
        except Exception:  # the answer is filed; its page appears at the next start
            exchange.filed["filed_page"] = None
        return exchange.filed


@router.post("/chat/file", response_class=HTMLResponse)
async def chat_file(request: Request) -> HTMLResponse:
    form = await request.form()
    conversation = _conversations(request).find(str(form.get("conversation") or ""))
    raw_index = str(form.get("index") or "")
    if conversation is None or not raw_index.isascii() or not raw_index.isdigit():
        raise HTTPException(status_code=404)
    exchange = conversation.exchanges.get(int(raw_index))
    if exchange is None or not exchange.filable:
        raise HTTPException(status_code=404)
    result = await anyio.to_thread.run_sync(_file, request, conversation, exchange)
    return templates.TemplateResponse(request, "_chat_message.html", {
        "request": request, "filing": True, **result,
    })
