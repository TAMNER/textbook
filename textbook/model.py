"""The model client seam, and the spend ceiling that sits on top of it.

Every command that calls a model takes the client as a parameter. The real
client wraps the Anthropic SDK; tests supply a fake that returns canned
structured output. Nothing else in the package imports the SDK, which is
what makes the fake a real second adapter rather than a monkeypatch.

Prices are per million tokens, copied from the Claude API reference at
build time (cached 2026-06-24). They exist only so a per-run ceiling can be
enforced; confirm them against the reference before trusting a bill.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

#: Tagging is classification: a mid-tier model at low effort, as the spec
#: decides. Compile is judgement and runs on the top model.
DEFAULT_TAG_MODEL = "claude-sonnet-5"
DEFAULT_TAG_EFFORT = "low"

#: How large a single message from the CLI may be. The SDK's own default is
#: 1 MiB, which a real curriculum module overruns on the first note: the agent
#: greps and reads a vault holding hundreds of notes and a whole reading's
#: extracted text, and one tool result is enough to burst it. When it bursts
#: the transport dies mid-stream and the run ends with nothing written, so the
#: bound has to be generous rather than merely sufficient.
MAX_BUFFER_BYTES = 64 * 1024 * 1024

#: (input, output) USD per million tokens. Cache reads are charged at a
#: tenth of input and cache writes at a quarter more than input.
PRICES_PER_MTOK: dict[str, tuple[float, float]] = {
    "claude-opus-5": (5.00, 25.00),
    "claude-sonnet-5": (2.00, 10.00),
    "claude-haiku-4-5": (1.00, 5.00),
}
CACHE_READ_FACTOR = 0.1
CACHE_WRITE_FACTOR = 1.25


class SpendExceeded(RuntimeError):
    """The run's ceiling would be crossed by the next call; nothing more is spent."""


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(
            self.input_tokens + other.input_tokens,
            self.output_tokens + other.output_tokens,
            self.cache_read_tokens + other.cache_read_tokens,
            self.cache_write_tokens + other.cache_write_tokens,
        )


def cost_usd(usage: Usage, price_in: float, price_out: float) -> float:
    return (
        usage.input_tokens * price_in
        + usage.cache_read_tokens * price_in * CACHE_READ_FACTOR
        + usage.cache_write_tokens * price_in * CACHE_WRITE_FACTOR
        + usage.output_tokens * price_out
    ) / 1_000_000


@dataclass
class Spend:
    """Accumulates usage for one run and refuses to pass a ceiling.

    `check()` is called before each model call with an estimate of what the
    call could cost; the ceiling is hard, so the estimate errs high (the
    call's full max_tokens as output).
    """

    ceiling_usd: float
    price_in: float
    price_out: float
    usage: Usage = field(default_factory=Usage)
    calls: int = 0
    #: Cost reported directly by a runner (the Agent SDK reports dollars),
    #: kept apart from token usage so nothing is counted twice.
    direct_usd: float = 0.0

    @property
    def spent_usd(self) -> float:
        return cost_usd(self.usage, self.price_in, self.price_out) + self.direct_usd

    def check_budget(self, budget_usd: float) -> None:
        """Refuse a call that is allowed to spend up to `budget_usd`."""
        if self.spent_usd + budget_usd > self.ceiling_usd:
            raise SpendExceeded(
                f"ceiling ${self.ceiling_usd:.2f}: spent ${self.spent_usd:.4f} over {self.calls} call(s) and "
                f"the next call may spend up to ${budget_usd:.2f}"
            )

    def record_cost(self, usd: float) -> None:
        self.direct_usd += usd
        self.calls += 1

    def check(self, *, input_tokens: int, max_output_tokens: int) -> None:
        worst = cost_usd(Usage(input_tokens, max_output_tokens), self.price_in, self.price_out)
        if self.spent_usd + worst > self.ceiling_usd:
            raise SpendExceeded(
                f"ceiling ${self.ceiling_usd:.2f}: spent ${self.spent_usd:.4f} over {self.calls} call(s) and "
                f"the next call could cost ${worst:.4f}"
            )

    def record(self, usage: Usage) -> None:
        self.usage = self.usage + usage
        self.calls += 1


def prices_for(model: str, price_in: float | None = None, price_out: float | None = None) -> tuple[float, float]:
    if price_in is not None and price_out is not None:
        return price_in, price_out
    try:
        return PRICES_PER_MTOK[model]
    except KeyError:
        raise ValueError(
            f"no price known for model {model!r}; pass --price-in and --price-out (USD per million tokens) "
            "so the spend ceiling can be enforced"
        ) from None


# -- the seam ------------------------------------------------------------------

@dataclass(frozen=True)
class TagRequest:
    """One classification: which of `allowed` outcome ids does `text` teach?

    `system` is the stable per-unit prefix (instructions plus the unit's
    outcome list) and is what the real client caches; `text` varies.
    """

    system: str
    text: str
    allowed: tuple[str, ...]


@dataclass(frozen=True)
class TagResponse:
    outcomes: tuple[str, ...]
    unassigned: bool
    reason: str = ""
    usage: Usage = Usage()
    #: True when the reply could not be read at all, as opposed to read and
    #: found to teach nothing. The two look alike on the wire -- no outcomes
    #: either way -- but only the first is a failure, and only a failure may
    #: be sent again. Without the flag `tag.py` stores an unreadable reply as
    #: a considered verdict with no error, and its skip rule then refuses to
    #: retry it for good: 88 chunks of real curriculum text were lost that way
    #: before this existed.
    parse_failed: bool = False


class TagClient(Protocol):
    def tag(self, request: TagRequest) -> TagResponse: ...


#: The reason stored when a reply could not be read. Also matched on disk,
#: so tags written before `parse_failed` existed are retried too.
PARSE_FAILED = "no parseable output"

TAG_MAX_TOKENS = 512


class AnthropicTagClient:
    """Structured-output classification through the Anthropic SDK.

    The schema is built per request so the outcome ids are a closed enum:
    the model cannot return an id outside the unit even by accident. The
    caller still validates in code; the enum makes rejection rare, not
    impossible to check.
    """

    def __init__(self, model: str = DEFAULT_TAG_MODEL, effort: str = DEFAULT_TAG_EFFORT, client=None):
        import anthropic

        self.model = model
        self.effort = effort
        self._client = client or anthropic.Anthropic()

    def tag(self, request: TagRequest) -> TagResponse:
        from typing import Literal

        from pydantic import BaseModel, Field, create_model

        ids = request.allowed or ("none",)
        Output = create_model(
            "TagOutput",
            outcomes=(list[Literal[ids]], Field(description="Every outcome id the text teaches; empty when none fits.")),  # type: ignore[valid-type]
            unassigned=(bool, Field(description="True when the text teaches none of the outcomes.")),
            reason=(str, Field(description="One sentence on why.")),
            __base__=BaseModel,
        )
        response = self._client.messages.parse(
            model=self.model,
            max_tokens=TAG_MAX_TOKENS,
            system=[{"type": "text", "text": request.system, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": request.text}],
            output_format=Output,
            output_config={"effort": self.effort},
        )
        if response.stop_reason == "refusal":
            return TagResponse(outcomes=(), unassigned=True, reason="model refused", usage=_usage_of(response))
        parsed = response.parsed_output
        if parsed is None:
            return TagResponse(outcomes=(), unassigned=True, reason=PARSE_FAILED,
                              usage=_usage_of(response), parse_failed=True)
        return TagResponse(
            outcomes=tuple(parsed.outcomes), unassigned=bool(parsed.unassigned),
            reason=str(parsed.reason), usage=_usage_of(response),
        )


def _usage_of(response) -> Usage:
    usage = getattr(response, "usage", None)
    if usage is None:
        return Usage()
    return Usage(
        input_tokens=getattr(usage, "input_tokens", 0) or 0,
        output_tokens=getattr(usage, "output_tokens", 0) or 0,
        cache_read_tokens=getattr(usage, "cache_read_input_tokens", 0) or 0,
        cache_write_tokens=getattr(usage, "cache_creation_input_tokens", 0) or 0,
    )


#: Appended to the per-unit system prompt when tagging runs through the CLI.
#: The Anthropic adapter gets a closed enum from structured output; the CLI
#: has no such thing, so the shape is asked for and checked in code instead.
TAG_JSON_INSTRUCTION = """

Reply with one JSON object and nothing else, in this shape:

{"outcomes": ["<id>", "..."], "unassigned": false, "reason": "<one sentence>"}

Use only ids from the list above. When the text teaches none of them, leave
"outcomes" empty and set "unassigned" to true."""


def tag_agent_options(*, system: str, model: str, effort: str, max_turns: int = 1):
    """Agent SDK options for one classification, separate from the call so the
    configuration can be asserted on without a model, as `agent_options` is.

    No tools at all. Compiling is judgement and needs to grep the vault for
    concepts; classifying is not, and the chunk it judges arrives in the
    prompt. A classifier that can read the vault could tag a chunk from a
    note the vault already holds instead of from the passage in front of it.
    """
    from claude_agent_sdk import ClaudeAgentOptions

    return ClaudeAgentOptions(
        system_prompt=system,
        allowed_tools=[],
        disallowed_tools=[
            "Grep", "Read", "Glob", "Write", "Edit", "Bash", "NotebookEdit", "WebFetch", "WebSearch",
        ],
        model=model,
        effort=effort,
        max_turns=max_turns,
        # As in `agent_options`: the default mode prompts for nothing when no
        # tool is allowed, and unlike bypassPermissions it runs under root.
        permission_mode="default",
        setting_sources=[],
        max_buffer_size=MAX_BUFFER_BYTES,
    )


def parse_tag_reply(text: str) -> tuple[tuple[str, ...], bool, str] | None:
    """The classification out of a CLI reply, or None when there is none.

    The reply may carry prose around the object, or fence it, or carry more
    than one. The last well-formed object wins, for the reason
    `extract_note_body` takes the last markdown block: a model that
    reconsiders puts its real answer last.

    Ids are returned exactly as the model gave them. An id outside the unit
    is not dropped here -- `tag.tag_document` rejects the chunk and prints
    it, and a hallucination nobody can see is worse than one that is refused.
    """
    import json

    spans: list[tuple[int, int]] = []
    depth = 0
    start = -1
    for i, ch in enumerate(text):
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}" and depth:
            depth -= 1
            if depth == 0:
                spans.append((start, i + 1))
    for begin, end in reversed(spans):
        try:
            data = json.loads(text[begin:end])
        except ValueError:
            continue
        if not isinstance(data, dict) or not isinstance(data.get("outcomes"), list):
            continue
        outcomes = tuple(str(o) for o in data["outcomes"])
        unassigned = bool(data.get("unassigned", not outcomes))
        return outcomes, unassigned, str(data.get("reason", ""))
    return None


class AgentTagClient:
    """Classification through the Claude Agent SDK, so `textbook tag` runs on the
    owner's Claude subscription rather than on an API key.

    The seam this fills is the one the spec asked for when it said the model
    client is injected: `TagClient` is a Protocol and this is a second
    adapter behind it, so nothing in `tag.py` changes.

    Three things the Anthropic adapter gets for free and this one does not.
    There is no closed enum, so the shape is prompted for and parsed. There
    is no per-call price, so what is metered is the token usage the SDK
    reports, priced like any other call -- on a subscription that figure is
    notional, and the ceiling it feeds is a guard rather than a bill. And
    there is one CLI subprocess per chunk, so this is slower per call than
    the API adapter; a learning module is tens of chunks, not hundreds.

    Not exercised by the test suite, which needs no credentials: the two
    pieces that decide anything, `tag_agent_options` and `parse_tag_reply`,
    are separate and are tested.
    """

    def __init__(self, model: str = DEFAULT_TAG_MODEL, effort: str = DEFAULT_TAG_EFFORT):
        self.model = model
        self.effort = effort

    def tag(self, request: TagRequest) -> TagResponse:
        import anyio
        from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock, query

        options = tag_agent_options(
            system=request.system + TAG_JSON_INSTRUCTION, model=self.model, effort=self.effort,
        )

        async def run() -> tuple[str, Usage]:
            replies: list[str] = []
            usage = Usage()
            async for message in query(prompt=request.text, options=options):
                if isinstance(message, AssistantMessage):
                    replies.extend(b.text for b in message.content if isinstance(b, TextBlock))
                elif isinstance(message, ResultMessage):
                    raw = message.usage or {}
                    usage = Usage(
                        input_tokens=int(raw.get("input_tokens", 0) or 0),
                        output_tokens=int(raw.get("output_tokens", 0) or 0),
                        cache_read_tokens=int(raw.get("cache_read_input_tokens", 0) or 0),
                        cache_write_tokens=int(raw.get("cache_creation_input_tokens", 0) or 0),
                    )
            return "\n".join(replies), usage

        text, usage = anyio.run(run)
        parsed = parse_tag_reply(text)
        if parsed is None:
            return TagResponse(outcomes=(), unassigned=True, reason=PARSE_FAILED,
                              usage=usage, parse_failed=True)
        outcomes, unassigned, reason = parsed
        return TagResponse(outcomes=outcomes, unassigned=unassigned, reason=reason, usage=usage)



# -- compile ---------------------------------------------------------------------

#: Compile is judgement, not classification: the top general model at high
#: effort, with the read-only tools of an agent loop so it can grep the vault
#: for concepts before writing (the spec's reason for an agent loop here).
DEFAULT_COMPILE_MODEL = "claude-opus-5"
DEFAULT_COMPILE_EFFORT = "high"
#: Per-note cap handed to the agent loop so a loop that will not converge
#: stops costing money by itself. The run ceiling still applies on top.
#:
#: Raised from 0.75 after the first overnight run. A note has averaged $0.39
#: over the 102 compiled so far, so 0.75 looked like generous headroom; it is
#: not, because the cost is driven by how much the module gives one outcome to
#: read, and the dense ones (liability-driven strategies, institutional
#: investors) overran it every time. The failure is also the worst shape
#: available: the budget is enforced inside the agent loop, so the note is
#: abandoned rather than written, the whole unit's compile exits non-zero, and
#: retrying reproduces it exactly. This is a guard against a runaway loop, not
#: a cost control -- the run ceiling is the cost control -- so it should sit
#: well clear of what an expensive note legitimately costs.
DEFAULT_NOTE_BUDGET_USD = 2.00


@dataclass(frozen=True)
class CompileRequest:
    """Everything the compiler is given for one outcome note.

    `system` is the stable prefix (instructions plus the note contract) and
    is what a real adapter caches; `prompt` is the per-outcome material:
    statement, existing note, every tagged chunk with its provenance, and
    the names of concept notes that already exist.
    """

    outcome_id: str
    system: str
    prompt: str
    #: The largest amount this one call may spend.
    budget_usd: float


@dataclass(frozen=True)
class CompileResponse:
    #: The note body the model wrote: the fixed sections from `## In plain
    #: words` onward. The caller validates it against the contract; the
    #: model is never trusted to have got the shape right.
    body: str
    cost_usd: float = 0.0
    usage: Usage = Usage()


class Compiler(Protocol):
    def compile(self, request: CompileRequest) -> CompileResponse: ...


def agent_options(vault_root, *, system: str, model: str, effort: str, budget_usd: float, max_turns: int = 16):
    """Agent SDK options for one compile call, separate from the call so the
    configuration — where the safety properties live — can be asserted on
    without a model. Read-only tools: the agent can grep and read the vault
    to find concept notes, but physically cannot write to it; every write
    goes through the validator in compile.py.
    """
    from claude_agent_sdk import ClaudeAgentOptions, ThinkingConfigAdaptive

    return ClaudeAgentOptions(
        system_prompt=system,
        allowed_tools=["Grep", "Read", "Glob"],
        disallowed_tools=["Write", "Edit", "Bash", "NotebookEdit", "WebFetch", "WebSearch"],
        cwd=str(vault_root),
        model=model,
        effort=effort,
        thinking=ThinkingConfigAdaptive(type="adaptive"),
        max_turns=max_turns,
        max_budget_usd=budget_usd,
        # Read-only tools are pre-approved through allowed_tools, so the default
        # permission mode needs no prompt and, unlike bypassPermissions, runs
        # under root (the CLI refuses --dangerously-skip-permissions as root).
        permission_mode="default",
        setting_sources=[],
        max_buffer_size=MAX_BUFFER_BYTES,
    )


class AgentCompiler:
    """The real compiler: a Claude Agent SDK loop over the vault.

    Not exercised by the test suite (it needs credentials). Everything that
    decides whether a note is safe to write lives in compile.py under test;
    this class only carries the request out and the reply back.
    """

    def __init__(self, vault_root, *, model: str = DEFAULT_COMPILE_MODEL, effort: str = DEFAULT_COMPILE_EFFORT):
        self.vault_root = vault_root
        self.model = model
        self.effort = effort

    def compile(self, request: CompileRequest) -> CompileResponse:
        import anyio
        from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock, query

        options = agent_options(
            self.vault_root, system=request.system, model=self.model, effort=self.effort,
            budget_usd=request.budget_usd,
        )

        async def run() -> tuple[str, float, Usage]:
            replies: list[str] = []
            cost = 0.0
            usage = Usage()
            async for message in query(prompt=request.prompt, options=options):
                if isinstance(message, AssistantMessage):
                    replies.extend(b.text for b in message.content if isinstance(b, TextBlock))
                elif isinstance(message, ResultMessage):
                    cost = float(message.total_cost_usd or 0.0)
                    raw = message.usage or {}
                    usage = Usage(
                        input_tokens=int(raw.get("input_tokens", 0) or 0),
                        output_tokens=int(raw.get("output_tokens", 0) or 0),
                        cache_read_tokens=int(raw.get("cache_read_input_tokens", 0) or 0),
                        cache_write_tokens=int(raw.get("cache_creation_input_tokens", 0) or 0),
                    )
            return "\n".join(replies), cost, usage

        text, cost, usage = anyio.run(run)
        # The whole reply: compile.py takes the note body and any concept proposals out of it.
        return CompileResponse(body=text, cost_usd=cost, usage=usage)


def extract_note_body(text: str) -> str:
    """The note body out of a model reply: the last fenced ```markdown block,
    or, failing that, everything from the first `## In plain words` heading.
    A model that reconsiders puts its real answer last.

    The scan is fence-aware, because a note body carries its own fenced
    ```card blocks: a bare ``` inside the markdown block closes an open card
    fence, not the note.
    """
    import re

    blocks: list[str] = []
    current: list[str] | None = None
    inner = False
    for line in (text or "").splitlines():
        stripped = line.strip()
        if current is None:
            if re.match(r"^```(?:markdown|md)?\s*$", stripped):
                current, inner = [], False
            continue
        if re.match(r"^```\w", stripped):
            inner = True
        elif stripped.startswith("```"):
            if inner:
                inner = False
            else:
                blocks.append("\n".join(current))
                current = None
                continue
        current.append(line)
    for block in reversed(blocks):
        if "## In plain words" in block:
            return block.strip() + "\n"
    at = text.find("## In plain words")
    return (text[at:].strip() + "\n") if at >= 0 else ""
