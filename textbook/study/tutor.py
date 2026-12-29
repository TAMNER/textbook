"""The tutor behind the chat panel: what it is told, and the one adapter that asks a model.

The chat is a second reader of the vault, not a second source of it. It is
run in the vault root with the vault's own guide in its instructions, so it
answers the way any session here answers a question -- index first, a
handful of notes, a drill into the source only when the question needs one
-- and cites the note paths and `<doc>:<node>` refs it used.

What the tutor is told depends on what is open. On a card whose answer is
still hidden it may only hint: the point of a card is the retrieval, and a
tutor that gives the answer away spends the card. So before the reveal the
prompt carries the question and never the answer, and the instructions say
to move the owner one step and stop. After the reveal, or on a note, it
answers directly.

Who answers is the owner's choice, message by message (`VOICES`). The
Socratic tutor is the default: the mid-tier model, one question at a time.
The professor is the larger model asked for a fuller answer, with examples
and what it knows beyond the notes, said to be beyond them. A hint is a
hint whichever was asked for.

`Tutor` is the seam, as `model.Compiler` is for compile: the routes take one
from the app state, tests hand them a fake, and only `AgentTutor` imports the
Agent SDK. It is read-only by construction: the only tools it may use are
Read, Grep and Glob, so it can look at the vault and cannot change it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Protocol, Sequence, Union

from textbook.model import MAX_BUFFER_BYTES

PROMPTS = Path(__file__).parent.parent / "prompts"
PROMPT = PROMPTS / "tutor.md"

#: The model behind the chat. A reply is wanted in seconds, and finding the
#: right note and saying a few sentences about it is not the judgement compile
#: needs, so the mid-tier model at low effort.
DEFAULT_TUTOR_MODEL = "claude-sonnet-5"
DEFAULT_TUTOR_EFFORT = "low"
#: The most one message may spend. Enforced inside the agent loop: a loop that
#: would pass it stops, and the owner is told so in the thread.
DEFAULT_BUDGET_USD = 0.25
#: Enough turns to read the index, a shard, two or three notes and one source
#: passage, and not enough to wander the vault.
DEFAULT_MAX_TURNS = 10
#: How long one reply may take before the owner is told it took too long.
DEFAULT_TIMEOUT_SECONDS = 120.0


@dataclass(frozen=True)
class Voice:
    """Who answers a message: the model, how hard it thinks, what one
    message may spend, and its standing instructions."""

    model: str
    effort: str
    budget_usd: float
    prompt: Path


#: The professor is the top model at medium effort: the reply is several
#: times longer and drawn from more than the note, and the owner has asked to
#: wait for it. Its budget is four times the tutor's for the same reason.
VOICES = {
    "socratic": Voice(DEFAULT_TUTOR_MODEL, DEFAULT_TUTOR_EFFORT, DEFAULT_BUDGET_USD, PROMPT),
    "professor": Voice("claude-opus-5", "medium", 1.00, PROMPTS / "professor.md"),
}

#: The vault's own guide, read from the root by this fixed name.
GUIDE = "CLAUDE.md"

_CLOZE_OPEN = re.compile(r"\{\{c\d+::")


def _cloze_parts(text: str) -> list[str | tuple[str, str | None]]:
    """A cloze text as plain runs and (answer, hint) deletions.

    Braces inside a deletion (TeX) nest, as in `render._cloze_rule`: the
    closing `}}` is the first at depth zero, and the hint starts at the first
    `::` at depth zero. A deletion never closed is taken to run to the end,
    so an unbalanced card blanks too much rather than leaking its answer."""
    parts: list[str | tuple[str, str | None]] = []
    pos = 0
    while True:
        match = _CLOZE_OPEN.search(text, pos)
        if match is None:
            parts.append(text[pos:])
            return parts
        parts.append(text[pos:match.start()])
        depth, i, end, split = 0, match.end(), len(text), None
        while i < len(text):
            char = text[i]
            if char == "\\":
                i += 2
                continue
            if char == "{":
                depth += 1
            elif char == "}":
                if depth == 0 and text.startswith("}}", i):
                    end = i
                    break
                depth = max(0, depth - 1)
            elif depth == 0 and split is None and text.startswith("::", i):
                split = i
            i += 1
        body = text[match.end():end]
        if split is None:
            parts.append((body, None))
        else:
            parts.append((text[match.end():split], text[split + 2:end]))
        pos = min(len(text), end + 2)


class TutorError(RuntimeError):
    """The tutor could not answer; the message is fit to show the owner as it is."""


@dataclass(frozen=True)
class TutorRequest:
    """One message to the tutor. `system` is the standing instructions and
    the vault's guide, the same for every message; `prompt` is what is open,
    the conversation so far, and the owner's message."""

    root: Path
    system: str
    prompt: str
    budget_usd: float = DEFAULT_BUDGET_USD
    #: The model and effort for this message; `None` is the tutor's own.
    model: str | None = None
    effort: str | None = None
    #: Called with each piece of the reply as it is written, so the page can
    #: show it arriving. `None` means "what came so far was not the reply"
    #: (the agent went to read something): the page clears what it has shown.
    #: A tutor that cannot stream never calls it; the reply is the return.
    on_text: Callable[[str | None], None] | None = None


@dataclass(frozen=True)
class TutorReply:
    text: str
    cost_usd: float = 0.0


class Tutor(Protocol):
    def reply(self, request: TutorRequest) -> TutorReply: ...


# -- what is open ----------------------------------------------------------------


@dataclass(frozen=True)
class NoteContext:
    """A note open on the sheet."""

    stem: str
    kind: str
    #: Relative to the vault root, as the tutor should cite it.
    path: str


@dataclass(frozen=True)
class CardContext:
    """A card open in practice. `question` and `answer` are the card's own
    text; `build_prompt` decides which of them the tutor may see."""

    id: str
    card_type: str
    question: str
    answer: str
    revealed: bool
    #: The stem and path of the note the card is written in.
    note: str
    path: str


Context = Union[NoteContext, CardContext]


@dataclass(frozen=True)
class Turn:
    """One message in a conversation: `owner` or `tutor`."""

    role: str
    text: str


def card_texts(card: dict) -> tuple[str, str]:
    """A card from the card list as (question, answer) in plain text.

    A cloze card's question is its text with each deletion blanked, because
    the raw text carries the answer inside the braces; its answer is the
    text with the deletions filled in, plus any extra on the back. An essay
    card's answer is its model answer and its rubric."""
    front = str(card.get("front") or "")
    back = str(card.get("back") or "")
    if card.get("type") == "cloze":
        parts = _cloze_parts(front)
        question = "".join(p if isinstance(p, str) else (f"[{p[1]}]" if p[1] else "[…]") for p in parts)
        answer = "".join(p if isinstance(p, str) else p[0] for p in parts)
        return question, (answer + ("\n\n" + back if back else "")).strip()
    answer = back
    rubric = card.get("rubric") or []
    if rubric:
        points = "\n".join(f"- {p.get('marks')} | {p.get('point')}" for p in rubric if isinstance(p, dict))
        answer = f"{answer}\n\nMarking scheme:\n{points}".strip()
    return front, answer


# -- what the tutor is told ------------------------------------------------------

HINT_INSTRUCTIONS = (
    "The answer has not been revealed. Give a hint that moves the owner one step "
    "towards it, as one leading question where you can: a question to ask "
    "themselves, the idea to reach for, or where in the note to look. Never state "
    "or confirm the answer, not even in part, and do not say whether a guess is "
    "right. At most three sentences. You may read the "
    "card's note to aim the hint, but the note holds the answer: do not quote it."
)

#: The default once nothing is hidden: the owner reaches the idea themselves.
LEAD_INSTRUCTIONS = (
    "Do not explain. Lead the owner to the idea with one question at a time: ask "
    "exactly one short leading question that takes them one step from what they "
    "have just said towards the outcome, then stop and wait for their reply. If "
    "their last reply was right, say so in a few words and ask the next question; "
    "if it was wrong, do not correct it outright, ask the question that exposes the "
    "gap. Work through the whole idea in series this way. When they have reached "
    "it, close with two sentences in their own terms and the note path, and ask "
    "nothing more. At most 60 words. No lists, no headings."
)

#: When the owner asks to be told: the explanation itself, the way Feynman
#: would give it to someone new to the subject.
TELL_INSTRUCTIONS = (
    "Answer directly, the way you would explain it to a bright friend who has never "
    "studied the subject: start from an everyday picture or a small worked number, "
    "say why it must be so, and only then give the precise term. No jargon before "
    "its plain meaning. At most 120 words. Cite the note path of every note you "
    "drew on, and the ref and range of any source passage you used."
)

#: When the owner has switched to the professor: the fuller answer, taught
#: through examples, with what the model knows beyond the notes kept apart
#: from what the exam can ask.
PROFESSOR_INSTRUCTIONS = (
    "Answer as the professor, in office hours, to a bright student who wants to "
    "understand and not only to pass. Give the answer itself in the first two "
    "sentences. Then teach it through examples: at least two, concrete and "
    "different in kind, such as a small worked number, a real market episode, or "
    "how a practitioner meets it, each showing something the bare rule does not. "
    "Add what makes it stick and the note leaves out: why it must be so, where the "
    "idea came from, where it breaks. Medium depth: 250 to 400 words, in short "
    "paragraphs, no headings; teach this one idea, do not survey the topic. Keep "
    "what the exam can ask apart from the colour: cite the note path for what the "
    "notes say, and the ref and range of any source passage; whatever you add from "
    "your own knowledge, say in passing that it is beyond the notes. Give a figure "
    "or a date from memory only when you are sure of it, and otherwise say roughly. "
    "If the notes and what you know disagree, say so and do not pick. Close with "
    "one sentence on how the exam is likely to ask this."
)

#: Kept under its old name for callers that mean "not a hint".
DIRECT_INSTRUCTIONS = TELL_INSTRUCTIONS

#: The ways a message can ask to be answered once nothing is hidden.
MODES = ("lead", "tell")

#: The most of the open note that rides along in the prompt, in characters.
#: With the note in hand the agent seldom needs to open a file, and opening
#: files is most of the wait.
MAX_NOTE_CHARS = 12000


def standing_instructions(*, outcome_label: str = "outcome", voice: str = "socratic") -> str:
    """The standing instructions of whoever answers, from `prompts/`.

    The label sits mid-sentence, so a capitalised word is lowered; an
    acronym (every letter a capital) keeps its case, since lowered it is a
    different word."""
    label = outcome_label.strip() or "outcome"
    if not (label.isupper() and len(label) > 1):
        label = label.lower()
    return VOICES[voice].prompt.read_text(encoding="utf-8").format(outcome_label=label)


def build_system(root: Path, *, outcome_label: str = "outcome", voice: str = "socratic") -> str:
    """The standing instructions, then the vault's own guide when it has one.

    The guide is put in the instructions by the app rather than left for the
    agent to find, so its reading rules apply to every message whether or not
    the agent thinks to open it."""
    system = standing_instructions(outcome_label=outcome_label, voice=voice)
    guide = root / GUIDE
    if guide.is_file():
        try:
            text = guide.read_text(encoding="utf-8")
        except OSError:
            text = ""
        if text.strip():
            system += "\n\n# The vault's own guide\n\n" + text.strip() + "\n"
    return system


def _quoted(text: str) -> str:
    return "\n".join("> " + line for line in text.strip().splitlines())


def build_prompt(context: Context, history: Sequence[Turn], message: str, quote: str, *,
                 mode: str = "lead", voice: str = "socratic", note_text: str = "") -> str:
    """The prompt for one message: what is open, how to answer this time,
    the conversation so far, any quote from the page, and the message.

    Before a card's reveal the card's answer is not in the prompt at all: an
    instruction not to say it is a request, its absence is a guarantee. For
    the same reason the note's text rides along only once nothing is hidden;
    and `mode` and `voice` are ignored before the reveal, where only a hint
    is given. The professor always answers, so `mode` means nothing to it."""
    if voice == "professor":
        answering = PROFESSOR_INSTRUCTIONS
    else:
        answering = TELL_INSTRUCTIONS if mode == "tell" else LEAD_INSTRUCTIONS
    parts: list[str] = ["## What is open", ""]
    if isinstance(context, CardContext):
        parts.append(f"The owner is practising a {context.card_type} card written in "
                     f"[[{context.note}]] ({context.path}).")
        parts += ["", "Card question:", "", _quoted(context.question) or "> (no question text)", ""]
        if context.revealed:
            parts += ["The answer has been revealed. Card answer:", "",
                      _quoted(context.answer) or "> (no answer text)"]
            instructions = answering
        else:
            instructions = HINT_INSTRUCTIONS
            note_text = ""
    else:
        parts.append(f"The owner is reading the {context.kind} note [[{context.stem}]] ({context.path}).")
        instructions = answering
    if note_text.strip():
        parts += ["", f"## The note ({context.path})", "",
                  "Its text, so you need not open it. Open other files only if this is not enough.", "",
                  note_text.strip()[:MAX_NOTE_CHARS]]
    parts += ["", "## How to answer this message", "", instructions]
    if history:
        parts += ["", "## The conversation so far", ""]
        for turn in history:
            who = "Owner" if turn.role == "owner" else "Tutor"
            parts += [f"{who}:", turn.text.strip(), ""]
    if quote.strip():
        parts += ["", "## Quoted from the page", "", _quoted(quote)]
    parts += ["", "## The owner's message", "", message.strip(), ""]
    return "\n".join(parts)


# -- the real tutor --------------------------------------------------------------


def tutor_options(vault_root, *, system: str, model: str, effort: str, budget_usd: float,
                  max_turns: int = DEFAULT_MAX_TURNS, partial: bool = False):
    """Agent SDK options for one chat message, apart from the call so the
    read-only configuration can be checked without a model, as
    `model.agent_options` is."""
    from claude_agent_sdk import ClaudeAgentOptions

    return ClaudeAgentOptions(
        system_prompt=system,
        allowed_tools=["Read", "Grep", "Glob"],
        disallowed_tools=["Write", "Edit", "Bash", "NotebookEdit", "WebFetch", "WebSearch", "Task"],
        cwd=str(vault_root),
        model=model,
        effort=effort,
        max_turns=max_turns,
        max_budget_usd=budget_usd,
        # As in `model.agent_options`: read-only tools are pre-approved, so the
        # default mode prompts for nothing. No settings are loaded from disk;
        # the vault's guide reaches the agent through `system` instead.
        permission_mode="default",
        setting_sources=[],
        max_buffer_size=MAX_BUFFER_BYTES,
        # The reply piece by piece, for a page that shows it arriving.
        include_partial_messages=partial,
    )


#: What the owner is told for each way the agent loop can stop without an answer.
_STOPPED = {
    "error_max_budget_usd": "That question ran past the budget for one message. Try asking something narrower.",
    "error_max_turns": "That question needed more looking up than one message allows. Try asking something narrower.",
}


_NOTHING = object()


def stream_piece(event: dict):
    """What one raw stream event means for a page showing the reply arrive:
    a piece of text to add, `None` when the agent turns to a tool (so what
    was shown was thinking aloud, not the reply), or `_NOTHING`."""
    kind = event.get("type")
    if kind == "content_block_delta":
        delta = event.get("delta") or {}
        if delta.get("type") == "text_delta" and delta.get("text"):
            return str(delta["text"])
    elif kind == "content_block_start":
        if (event.get("content_block") or {}).get("type") == "tool_use":
            return None
    return _NOTHING


class AgentTutor:
    """The real tutor: a Claude Agent SDK loop in the vault root.

    Not exercised by the test suite, which needs no credentials. Everything
    that decides what the tutor sees and how its reply is shown is under
    test; this class only carries the request out and the reply back.
    """

    def __init__(self, *, model: str = DEFAULT_TUTOR_MODEL, effort: str = DEFAULT_TUTOR_EFFORT,
                 timeout: float = DEFAULT_TIMEOUT_SECONDS):
        self.model = model
        self.effort = effort
        self.timeout = timeout

    def reply(self, request: TutorRequest) -> TutorReply:
        import anyio
        import claude_agent_sdk as sdk
        from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock
        from claude_agent_sdk.types import StreamEvent

        on_text = request.on_text
        options = tutor_options(request.root, system=request.system, model=request.model or self.model,
                                effort=request.effort or self.effort, budget_usd=request.budget_usd,
                                partial=on_text is not None)

        async def run() -> tuple[str, float, str | None]:
            last: list[str] = []
            result: str | None = None
            cost = 0.0
            stopped: str | None = None
            with anyio.fail_after(self.timeout):
                try:
                    async for message in sdk.query(prompt=request.prompt, options=options):
                        if isinstance(message, StreamEvent):
                            if on_text is not None and message.parent_tool_use_id is None:
                                piece = stream_piece(message.event)
                                if piece is not _NOTHING:
                                    on_text(piece)
                        elif isinstance(message, AssistantMessage):
                            texts = [b.text for b in message.content if isinstance(b, TextBlock)]
                            if texts:
                                last = texts
                        elif isinstance(message, ResultMessage):
                            cost = float(message.total_cost_usd or 0.0)
                            result = message.result
                            if message.is_error or message.subtype.startswith("error"):
                                stopped = message.subtype
                except sdk.ProcessError as error:
                    # After an error result the CLI exits non-zero and the SDK
                    # raises (ResultError, carrying the subtype) from the loop;
                    # the subtype is what decides what the owner is told.
                    stopped = getattr(error, "subtype", None) or stopped or "error_process"
            # The final message is the answer; text written between tool calls
            # ("let me read the index") is the agent thinking aloud.
            return (result if result else "\n".join(last)), cost, stopped

        try:
            text, cost, stopped = anyio.run(run)
        except TimeoutError:
            raise TutorError("The tutor took too long to answer. Try again, or ask something narrower.") from None
        if stopped:
            raise TutorError(_STOPPED.get(stopped, "The tutor stopped before it could answer. Try again."))
        if not text.strip():
            raise TutorError("The tutor returned an empty reply. Try again.")
        return TutorReply(text=text.strip(), cost_usd=cost)
