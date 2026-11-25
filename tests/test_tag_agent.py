"""`textbook tag` through the Claude Agent SDK: the adapter that needs no API key.

Nothing here calls a model. The adapter itself is driven with a fake `query`
so the message loop and the usage it meters are exercised; the two pieces
that decide anything, the options and the reply parser, are tested directly.
"""

import claude_agent_sdk
from pathlib import Path

import pytest
from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock

from textbook.model import (
    TAG_JSON_INSTRUCTION,
    AgentTagClient,
    TagRequest,
    parse_tag_reply,
    tag_agent_options,
)

REQUEST = TagRequest(system="You classify.", text="A jar is a bucket.", allowed=("L3-SM-01a", "L3-SM-01b"))


def test_the_classifier_is_given_no_tools_at_all():
    """Compiling greps the vault for concepts; classifying must not.

    A classifier that can read the vault could tag a chunk from a note the
    vault already holds instead of from the passage in front of it.
    """
    options = tag_agent_options(system="S", model="m", effort="low")
    assert options.allowed_tools == []
    for tool in ("Read", "Grep", "Glob", "Write", "Edit", "Bash", "WebFetch"):
        assert tool in options.disallowed_tools
    assert options.max_turns == 1
    assert options.setting_sources == []
    assert options.permission_mode == "default"


def test_both_agent_loops_raise_the_transport_buffer():
    """The SDK's 1 MiB default kills a compile on a real module: the agent
    greps and reads a vault of hundreds of notes, and one tool result bursts
    it. When it bursts the transport dies mid-stream and the run writes
    nothing, so the bound is set generously on both loops rather than left
    to chance."""
    from textbook.model import MAX_BUFFER_BYTES, agent_options

    assert MAX_BUFFER_BYTES >= 16 * 1024 * 1024
    tagging = tag_agent_options(system="S", model="m", effort="low")
    compiling = agent_options(
        Path("."), system="S", model="m", effort="high", budget_usd=1.0
    )
    assert tagging.max_buffer_size == MAX_BUFFER_BYTES
    assert compiling.max_buffer_size == MAX_BUFFER_BYTES


@pytest.mark.parametrize(
    "reply, expected",
    [
        ('{"outcomes": ["L3-SM-01a"], "unassigned": false, "reason": "weights"}', (("L3-SM-01a",), False, "weights")),
        ('Sure. ```json {"outcomes": [], "unassigned": true, "reason": "none fit"} ```', ((), True, "none fit")),
        # A model that reconsiders puts its real answer last.
        ('{"outcomes": ["A"]} ... on reflection {"outcomes": ["B"], "reason": "final"}', (("B",), False, "final")),
        # An empty list means unassigned even when the model forgets to say so.
        ('{"outcomes": []}', ((), True, "")),
        ("no object here at all", None),
        ("{not json}", None),
        ('{"reason": "forgot the list"}', None),
    ],
)
def test_parse_tag_reply(reply, expected):
    assert parse_tag_reply(reply) == expected


def test_an_id_outside_the_unit_is_passed_through_not_dropped():
    """`tag.tag_document` is the gate, and it says so out loud.

    Silently dropping a hallucinated id would leave a chunk tagged with
    whatever survived and no record that the model invented anything.
    """
    assert parse_tag_reply('{"outcomes": ["L3-XX-99z"], "unassigned": false}') == (("L3-XX-99z",), False, "")


class _FakeQuery:
    """Stands in for `claude_agent_sdk.query`, recording what it was given."""

    def __init__(self, reply, usage=None):
        self.reply = reply
        self.usage = usage or {}
        self.prompt = None
        self.options = None

    def __call__(self, *, prompt, options):
        self.prompt, self.options = prompt, options

        async def stream():
            yield AssistantMessage(content=[TextBlock(text=self.reply)], model="m")
            yield ResultMessage(
                subtype="success", duration_ms=1, duration_api_ms=1, is_error=False,
                num_turns=1, session_id="s", usage=self.usage,
            )

        return stream()


@pytest.fixture()
def fake_query(monkeypatch):
    def install(reply, usage=None):
        fake = _FakeQuery(reply, usage)
        monkeypatch.setattr(claude_agent_sdk, "query", fake)
        return fake

    return install


def test_the_adapter_carries_the_classification_and_the_usage_back(fake_query):
    fake = fake_query(
        '{"outcomes": ["L3-SM-01b"], "unassigned": false, "reason": "drift"}',
        {"input_tokens": 900, "output_tokens": 20, "cache_read_input_tokens": 800},
    )
    response = AgentTagClient(model="m", effort="low").tag(REQUEST)
    assert response.outcomes == ("L3-SM-01b",)
    assert response.unassigned is False
    assert response.reason == "drift"
    assert (response.usage.input_tokens, response.usage.output_tokens) == (900, 20)
    assert response.usage.cache_read_tokens == 800
    # The chunk is the prompt; the per-unit prefix and the shape are the system.
    assert fake.prompt == REQUEST.text
    assert fake.options.system_prompt == REQUEST.system + TAG_JSON_INSTRUCTION


def test_an_unparseable_reply_is_unassigned_rather_than_a_crash(fake_query):
    """The same answer `AnthropicTagClient` gives when nothing parses."""
    fake_query("I would rather not say.")
    response = AgentTagClient().tag(REQUEST)
    assert response.outcomes == ()
    assert response.unassigned is True
    assert response.reason == "no parseable output"
