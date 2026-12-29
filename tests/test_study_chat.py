"""Chat: the tutor beside the sheet, with a fake tutor standing in for the model.

The real tutor is a Claude Agent SDK loop and is never called here. What is
tested is everything around it: the prompt it would be given (hints before
the reveal, the answer only after), the conversation carried between
messages, how a reply is rendered, and that every failure lands in the
thread as an ordinary message rather than as an error page.
"""

from __future__ import annotations

import re
import shutil
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from textbook.study import routes_chat, tutor
from textbook.study.app import create_app
from textbook.study.tutor import (
    CardContext,
    NoteContext,
    TutorReply,
    TutorRequest,
    Turn,
    build_prompt,
)

FIXTURE = Path(__file__).parent / "fixtures" / "vault"

BASIC_ANSWER = "boat speed minus the opposing stream"


class FakeTutor:
    """Records every request and answers from a script, or raises."""

    def __init__(self, replies: list[str] | None = None, error: Exception | None = None, delay: float = 0.0):
        self.replies = list(replies or ["A reply."])
        self.error = error
        self.delay = delay
        self.requests: list[TutorRequest] = []

    def reply(self, request: TutorRequest) -> TutorReply:
        self.requests.append(request)
        if self.delay:
            time.sleep(self.delay)
        if self.error is not None:
            raise self.error
        text = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        return TutorReply(text=text, cost_usd=0.01)


@pytest.fixture
def vault(tmp_path):
    root = tmp_path / "vault"
    shutil.copytree(FIXTURE, root)
    return root


def _client(vault: Path, fake: FakeTutor | None = None) -> TestClient:
    app = create_app(vault)
    if not any(getattr(r, "path", None) == "/chat/ask" for r in app.routes):
        app.include_router(routes_chat.router)
    if fake is not None:
        app.state.tutor = fake
    return TestClient(app)


def _card(client: TestClient, stem: str, kind: str) -> dict:
    return next(c for c in client.app.state.study.cards
                if c["note"] == f"outcomes/{stem}.md" and c["type"] == kind)


def _conversation(html: str) -> str:
    match = re.search(r'name="conversation"[^>]*value="([0-9a-f]+)"', html)
    assert match, html
    return match[1]


# -- the prompt ------------------------------------------------------------------


def _basic_context(revealed: bool) -> CardContext:
    return CardContext(
        id="abc123", card_type="basic",
        question="A boat makes 5 knots through the water into a 3-knot foul stream. Speed over ground?",
        answer="2 knots. Speed over ground is " + BASIC_ANSWER + ".",
        revealed=revealed, note="L3-NAV-01a", path="outcomes/L3-NAV-01a.md",
    )


def test_before_the_reveal_the_prompt_asks_for_a_hint_and_hides_the_answer():
    prompt = build_prompt(_basic_context(False), [], "Where do I start?", "")
    assert "hint" in prompt.lower()
    assert "never state or confirm the answer" in prompt.lower()
    assert "at most three sentences" in prompt.lower()
    assert BASIC_ANSWER not in prompt
    assert "Speed over ground?" in prompt
    assert "outcomes/L3-NAV-01a.md" in prompt
    assert "Where do I start?" in prompt


def test_after_the_reveal_the_prompt_carries_the_answer_and_asks_for_a_direct_reply():
    prompt = build_prompt(_basic_context(True), [], "Why minus?", "", mode="tell")
    assert BASIC_ANSWER in prompt
    assert "never state or confirm the answer" not in prompt.lower()
    assert "answer directly" in prompt.lower()
    assert "at most 120 words" in prompt.lower()
    assert "everyday picture" in prompt


def test_by_default_the_tutor_leads_with_one_question_and_does_not_explain():
    prompt = build_prompt(_basic_context(True), [], "Why minus?", "")
    assert BASIC_ANSWER in prompt  # it must know the answer to lead towards it
    assert "exactly one short leading question" in prompt
    assert "at most 60 words" in prompt.lower()
    assert "answer directly" not in prompt.lower()


def test_before_the_reveal_asking_to_be_told_still_gets_a_hint():
    prompt = build_prompt(_basic_context(False), [], "Just tell me.", "", mode="tell",
                          note_text="The stream moves the water itself.")
    assert "never state or confirm the answer" in prompt.lower()
    assert "answer directly" not in prompt.lower()
    # The note holds the answer, so it does not ride along while the answer is hidden.
    assert "moves the water itself" not in prompt and BASIC_ANSWER not in prompt


def test_the_open_notes_text_rides_along_once_nothing_is_hidden():
    prompt = build_prompt(_basic_context(True), [], "Why?", "", note_text="The stream moves the water itself.")
    assert "moves the water itself" in prompt
    assert "need not open it" in prompt
    long = build_prompt(_basic_context(True), [], "Why?", "", note_text="x" * (tutor.MAX_NOTE_CHARS + 500))
    assert "x" * tutor.MAX_NOTE_CHARS in long and "x" * (tutor.MAX_NOTE_CHARS + 1) not in long


def test_on_a_note_the_prompt_names_the_note_and_answers_directly():
    prompt = build_prompt(NoteContext(stem="Tidal stream", kind="concept", path="concepts/Tidal stream.md"),
                          [], "What is slack water?", "", mode="tell")
    assert "concepts/Tidal stream.md" in prompt
    assert "answer directly" in prompt.lower()
    assert "hint" not in prompt.lower()


def test_the_quote_and_the_history_are_in_the_prompt():
    history = [Turn("owner", "First question"), Turn("tutor", "First reply")]
    prompt = build_prompt(_basic_context(True), history, "And then?", "a 3-knot foul stream")
    assert "a 3-knot foul stream" in prompt
    assert prompt.index("First question") < prompt.index("First reply") < prompt.index("And then?")


def test_a_cloze_question_is_blanked_before_the_reveal(vault):
    client = _client(vault, FakeTutor())
    card = _card(client, "L3-NAV-01a", "cloze")
    fake = client.app.state.tutor
    client.post("/chat/ask", data={"card": card["id"], "revealed": "0", "message": "Hint please"})
    prompt = fake.requests[-1].prompt
    assert "{{c1::" not in prompt
    assert "every [" in prompt or "every _" in prompt
    assert "six" not in prompt
    client.post("/chat/ask", data={"card": card["id"], "revealed": "1", "message": "Why?"})
    assert "six" in fake.requests[-1].prompt


def test_the_system_carries_the_standing_instructions_and_the_vault_guide(vault):
    (vault / "CLAUDE.md").write_text("# How to read this vault\n\nRead index.md first.\n", encoding="utf-8")
    fake = FakeTutor()
    client = _client(vault, fake)
    card = _card(client, "L3-NAV-01a", "basic")
    client.post("/chat/ask", data={"card": card["id"], "revealed": "0", "message": "Hint"})
    request = fake.requests[-1]
    assert "Read index.md first." in request.system
    assert "[[highlight:" in request.system
    assert request.root == vault.resolve()
    assert request.budget_usd == tutor.DEFAULT_BUDGET_USD == 0.25


def test_the_agent_options_are_read_only():
    options = tutor.tutor_options(Path("."), system="s", model="m", effort="low", budget_usd=0.25)
    assert set(options.allowed_tools) == {"Read", "Grep", "Glob"}
    for name in ("Write", "Edit", "Bash"):
        assert name in options.disallowed_tools
    assert options.max_budget_usd == 0.25
    assert options.max_turns and options.max_turns <= 12


# -- the panel -------------------------------------------------------------------


def test_the_panel_for_a_card_offers_two_starters_and_an_input(vault):
    client = _client(vault, FakeTutor())
    card = _card(client, "L3-NAV-01a", "basic")
    response = client.get(f"/chat/panel?card={card['id']}&revealed=0")
    assert response.status_code == 200
    html = response.text
    assert html.count("data-starter") == 2
    assert 'name="message"' in html
    assert "data-chat-quote" in html
    assert f'value="{card["id"]}"' in html


def test_the_panel_for_a_note(vault):
    client = _client(vault, FakeTutor())
    response = client.get("/chat/panel?note=Tidal stream")
    assert response.status_code == 200
    assert 'value="Tidal stream"' in response.text


def test_unknown_ids_are_404(vault):
    client = _client(vault, FakeTutor())
    assert client.get("/chat/panel?card=feedface0000").status_code == 404
    assert client.get("/chat/panel?note=..%2F..%2Fsecret").status_code == 404
    assert client.get("/chat/panel").status_code == 404
    assert client.post("/chat/ask", data={"card": "feedface0000", "message": "hi"}).status_code == 404
    assert client.post("/chat/ask", data={"note": "No such note", "message": "hi"}).status_code == 404
    assert client.app.state.tutor.requests == []


# -- asking ----------------------------------------------------------------------


def test_an_empty_message_is_refused(vault):
    fake = FakeTutor()
    client = _client(vault, fake)
    card = _card(client, "L3-NAV-01a", "basic")
    response = client.post("/chat/ask", data={"card": card["id"], "revealed": "0", "message": "   "})
    assert 400 <= response.status_code < 500
    assert fake.requests == []


def test_an_overlong_message_is_refused_and_an_overlong_quote_is_cut(vault):
    fake = FakeTutor()
    client = _client(vault, fake)
    card = _card(client, "L3-NAV-01a", "basic")
    long = "x" * (routes_chat.MAX_MESSAGE + 1)
    assert client.post("/chat/ask", data={"card": card["id"], "message": long}).status_code == 413
    assert fake.requests == []
    quote = "q" * (routes_chat.MAX_QUOTE + 500)
    assert client.post("/chat/ask", data={"card": card["id"], "message": "hi", "quote": quote}).status_code == 200
    assert "q" * routes_chat.MAX_QUOTE in fake.requests[-1].prompt
    assert "q" * (routes_chat.MAX_QUOTE + 1) not in fake.requests[-1].prompt


def test_a_reply_shows_both_messages_and_the_quote_reaches_the_tutor(vault):
    fake = FakeTutor(["Think about what the stream does to the **water**."])
    client = _client(vault, fake)
    card = _card(client, "L3-NAV-01a", "basic")
    response = client.post("/chat/ask", data={
        "card": card["id"], "revealed": "0", "message": "Give me a hint", "quote": "foul stream",
    })
    assert response.status_code == 200
    html = response.text
    assert "Give me a hint" in html
    assert "<strong>water</strong>" in html
    assert "foul stream" in fake.requests[-1].prompt
    assert BASIC_ANSWER not in fake.requests[-1].prompt


def test_history_is_carried_within_a_conversation(vault):
    fake = FakeTutor(["Reply one", "Reply two"])
    client = _client(vault, fake)
    card = _card(client, "L3-NAV-01a", "basic")
    first = client.post("/chat/ask", data={"card": card["id"], "revealed": "1", "message": "Question one"})
    conversation = _conversation(first.text)
    client.post("/chat/ask", data={"card": card["id"], "revealed": "1", "message": "Question two",
                                   "conversation": conversation})
    prompt = fake.requests[-1].prompt
    assert prompt.index("Question one") < prompt.index("Reply one") < prompt.index("Question two")


def test_a_new_card_starts_a_new_conversation(vault):
    fake = FakeTutor(["Reply one"])
    client = _client(vault, fake)
    basic = _card(client, "L3-NAV-01a", "basic")
    cloze = _card(client, "L3-NAV-01a", "cloze")
    first = client.post("/chat/ask", data={"card": basic["id"], "revealed": "1", "message": "Question one"})
    conversation = _conversation(first.text)
    second = client.post("/chat/ask", data={"card": cloze["id"], "revealed": "1", "message": "Question two",
                                            "conversation": conversation})
    assert "Question one" not in fake.requests[-1].prompt
    assert _conversation(second.text) != conversation


def test_conversations_are_capped(vault):
    fake = FakeTutor(["ok"])
    client = _client(vault, fake)
    card = _card(client, "L3-NAV-01a", "basic")
    conversation = ""
    for n in range(routes_chat.MAX_TURNS + 4):
        response = client.post("/chat/ask", data={"card": card["id"], "revealed": "1",
                                                  "message": f"message number {n:03d}", "conversation": conversation})
        conversation = _conversation(response.text)
    prompt = fake.requests[-1].prompt
    assert "message number 000" not in prompt
    assert f"message number {routes_chat.MAX_TURNS + 2:03d}" in prompt


def test_a_highlight_marker_becomes_an_attribute(vault):
    fake = FakeTutor(["Look again at the stream. [[highlight: 3-knot foul stream]]"])
    client = _client(vault, fake)
    card = _card(client, "L3-NAV-01a", "basic")
    html = client.post("/chat/ask", data={"card": card["id"], "revealed": "0", "message": "Hint"}).text
    assert 'data-highlight="3-knot foul stream"' in html
    assert "[[highlight" not in html
    assert "Look again at the stream." in html


def test_a_highlight_that_points_at_the_hidden_answer_is_dropped(vault):
    fake = FakeTutor(["Nearly there. [[highlight: opposing stream]]"])
    client = _client(vault, fake)
    card = _card(client, "L3-NAV-01a", "basic")
    hidden = client.post("/chat/ask", data={"card": card["id"], "revealed": "0", "message": "Hint"}).text
    assert "data-highlight" not in hidden
    assert "[[highlight" not in hidden
    shown = client.post("/chat/ask", data={"card": card["id"], "revealed": "1", "message": "Why?"}).text
    assert 'data-highlight="opposing stream"' in shown


def test_raw_html_in_a_reply_is_escaped_and_wikilinks_resolve(vault):
    fake = FakeTutor(['<script>alert("x")</script> See [[L3-NAV-01b]] and $v = s - c$.'])
    client = _client(vault, fake)
    card = _card(client, "L3-NAV-01a", "basic")
    html = client.post("/chat/ask", data={"card": card["id"], "revealed": "1", "message": "Why?"}).text
    assert "<script>alert" not in html
    assert "&lt;script&gt;" in html
    assert 'href="/note/L3-NAV-01b"' in html
    assert "v = s - c" in html


def test_the_owners_message_is_escaped(vault):
    client = _client(vault, FakeTutor())
    card = _card(client, "L3-NAV-01a", "basic")
    html = client.post("/chat/ask", data={"card": card["id"], "message": "<b>bold</b>?"}).text
    assert "<b>bold</b>" not in html
    assert "&lt;b&gt;bold&lt;/b&gt;" in html


def test_a_tutor_error_is_a_message_in_the_thread_not_a_500(vault):
    fake = FakeTutor(error=RuntimeError("the CLI went away"))
    client = _client(vault, fake)
    card = _card(client, "L3-NAV-01a", "basic")
    response = client.post("/chat/ask", data={"card": card["id"], "revealed": "0", "message": "My careful question"})
    assert response.status_code == 200
    assert "My careful question" in response.text
    assert "could not answer" in response.text
    assert response.headers.get("X-Chat-Failed") == "1"


def test_a_budget_refusal_is_a_plain_message(vault):
    fake = FakeTutor(error=tutor.TutorError("That question ran past the budget for one message."))
    client = _client(vault, fake)
    note = client.post("/chat/ask", data={"note": "Tidal stream", "message": "Explain it all"})
    assert note.status_code == 200
    assert "ran past the budget" in note.text


def test_a_tutor_that_takes_too_long_is_a_message_too(vault):
    fake = FakeTutor(delay=1.0)
    client = _client(vault, fake)
    client.app.state.tutor_timeout = 0.2
    card = _card(client, "L3-NAV-01a", "basic")
    started = time.monotonic()
    response = client.post("/chat/ask", data={"card": card["id"], "message": "Slow one"})
    assert time.monotonic() - started < 0.9
    assert response.status_code == 200
    assert "took too long" in response.text
    assert "Slow one" in response.text


def test_a_failed_turn_is_not_carried_as_history(vault):
    fake = FakeTutor(error=RuntimeError("boom"))
    client = _client(vault, fake)
    card = _card(client, "L3-NAV-01a", "basic")
    first = client.post("/chat/ask", data={"card": card["id"], "revealed": "1", "message": "Lost question"})
    conversation = _conversation(first.text)
    fake.error = None
    client.post("/chat/ask", data={"card": card["id"], "revealed": "1", "message": "Again",
                                   "conversation": conversation})
    assert "boom" not in fake.requests[-1].prompt


def test_the_tutor_runs_off_the_event_loop(vault, monkeypatch):
    import threading

    seen: list[str] = []

    class Spy(FakeTutor):
        def reply(self, request):
            seen.append(threading.current_thread().name)
            return super().reply(request)

    client = _client(vault, Spy())
    card = _card(client, "L3-NAV-01a", "basic")
    client.post("/chat/ask", data={"card": card["id"], "message": "hi"})
    assert seen and "worker" in seen[0].lower()


# -- round two fixes ---------------------------------------------------------------


def _sdk_stopping_on(monkeypatch, subtype: str):
    """Stand in for the SDK's `query` as the installed SDK behaves when the loop
    stops on a cap: it yields an error result, then raises ResultError as the
    CLI exits non-zero."""
    sdk = pytest.importorskip("claude_agent_sdk")

    async def fake_query(*, prompt, options):
        yield sdk.ResultMessage(subtype=subtype, duration_ms=1, duration_api_ms=1, is_error=True,
                                num_turns=3, session_id="s", total_cost_usd=0.26)
        raise sdk.ResultError("stopped", data={"subtype": subtype, "is_error": True}, exit_code=1)

    monkeypatch.setattr(sdk, "query", fake_query)


@pytest.mark.parametrize("subtype, words", [
    ("error_max_budget_usd", "ran past the budget"),
    ("error_max_turns", "more looking up"),
])
def test_the_agent_tutor_names_a_budget_or_turn_stop(monkeypatch, tmp_path, subtype, words):
    _sdk_stopping_on(monkeypatch, subtype)
    request = TutorRequest(root=tmp_path, system="s", prompt="p")
    with pytest.raises(tutor.TutorError, match=words):
        tutor.AgentTutor(timeout=5).reply(request)


def test_the_agent_tutor_turns_a_bare_process_error_into_a_tutor_error(monkeypatch, tmp_path):
    sdk = pytest.importorskip("claude_agent_sdk")

    async def fake_query(*, prompt, options):
        raise sdk.ProcessError("the CLI went away", exit_code=1)
        yield  # pragma: no cover

    monkeypatch.setattr(sdk, "query", fake_query)
    with pytest.raises(tutor.TutorError):
        tutor.AgentTutor(timeout=5).reply(TutorRequest(root=tmp_path, system="s", prompt="p"))


def test_the_agent_tutor_asks_the_model_the_request_names_and_its_own_otherwise(monkeypatch, tmp_path):
    sdk = pytest.importorskip("claude_agent_sdk")
    asked = []

    async def fake_query(*, prompt, options):
        asked.append((options.model, options.effort, options.max_budget_usd))
        raise sdk.ProcessError("stop here", exit_code=1)
        yield  # pragma: no cover

    monkeypatch.setattr(sdk, "query", fake_query)
    professor = tutor.VOICES["professor"]
    for request in (TutorRequest(root=tmp_path, system="s", prompt="p"),
                    TutorRequest(root=tmp_path, system="s", prompt="p", model=professor.model,
                                 effort=professor.effort, budget_usd=professor.budget_usd)):
        with pytest.raises(tutor.TutorError):
            tutor.AgentTutor(timeout=5).reply(request)
    assert asked == [(tutor.DEFAULT_TUTOR_MODEL, "low", 0.25), (professor.model, "medium", 1.00)]


def test_a_cloze_deletion_with_nested_braces_is_blanked_whole():
    front = r"Duration is {{c1::$\frac{D_{1}}{1+y} \times t$}}."
    question, answer = tutor.card_texts({"type": "cloze", "front": front, "back": ""})
    assert question == "Duration is […]."
    assert r"$\frac{D_{1}}{1+y} \times t$" in answer
    question, _ = tutor.card_texts({"type": "cloze", "front": r"A {{c1::$x^{2}$::a power}} and {{c2::b}}."})
    assert question == "A [a power] and […]."


def test_an_unclosed_cloze_deletion_does_not_leak_its_answer():
    question, _ = tutor.card_texts({"type": "cloze", "front": "Speed is {{c1::boat minus stream"})
    assert "boat minus stream" not in question


def test_an_acronym_outcome_label_keeps_its_case():
    system = tutor.standing_instructions(outcome_label="ILO")
    assert "one ILO at a time" in system
    assert "one objective at a time" in tutor.standing_instructions(outcome_label="Objective")


def _panel_tag(html: str, marker: str) -> str:
    match = re.search(r"<[^>]*" + re.escape(marker) + r"[^>]*>", html, re.DOTALL)
    assert match, html
    return match[0]


def test_new_conversation_takes_the_reveal_from_the_form_not_the_first_load(vault):
    client = _client(vault, FakeTutor())
    card = _card(client, "L3-NAV-01a", "basic")
    html = client.get(f"/chat/panel?card={card['id']}&revealed=0").text
    button = re.search(r"<button[^>]*>New conversation</button>", html, re.DOTALL)[0]
    assert "revealed=" not in button
    assert 'hx-include="#chat-revealed"' in button
    shown = client.get(f"/chat/panel?card={card['id']}&revealed=1").text
    assert "still hidden" not in shown
    assert 'id="chat-revealed" value="1"' in shown


def test_a_starter_message_clears_the_quote_after_it_is_sent(vault):
    client = _client(vault, FakeTutor())
    card = _card(client, "L3-NAV-01a", "basic")
    html = client.get(f"/chat/panel?card={card['id']}&revealed=0").text
    starters = _panel_tag(html, 'class="chat-starters"')
    assert "hx-on::after-request" in starters
    assert "quote.value = ''" in starters
    assert "X-Chat-Failed" in starters


# -- filing ---------------------------------------------------------------------------


def test_only_a_successful_answer_carries_the_file_control(vault):
    fake = FakeTutor(["A hint.", "The answer."])
    client = _client(vault, fake)
    card = _card(client, "L3-NAV-01a", "basic")
    hint = client.post("/chat/ask", data={"card": card["id"], "revealed": "0", "message": "Hint"}).text
    assert "data-chat-file" not in hint
    question = client.post("/chat/ask", data={"card": card["id"], "revealed": "1", "message": "Why?"}).text
    assert "data-chat-file" not in question  # a leading question is not an answer to file
    answer = client.post("/chat/ask", data={"card": card["id"], "revealed": "1", "message": "Why?", "mode": "tell"}).text
    assert "File this answer" in answer and 'hx-post="/chat/file"' in answer
    fake.error = RuntimeError("boom")
    failed = client.post("/chat/ask", data={"card": card["id"], "revealed": "1", "message": "Again", "mode": "tell"}).text
    assert "data-chat-file" not in failed


def test_a_unit_hub_reply_carries_no_file_control(vault):
    # A unit routes through no single outcome, so filing from it could only
    # be refused; the control is not offered there.
    client = _client(vault, FakeTutor(["The unit is about tides."]))
    html = client.post("/chat/ask", data={"note": "L3-NAV-01", "message": "What is this unit about?"}).text
    assert "The unit is about tides." in html
    assert "data-chat-file" not in html and "File this answer" not in html


def test_a_filed_answer_reply_carries_no_file_control(vault):
    client = _client(vault, FakeTutor(["It was the tide."]))
    html = client.post("/chat/ask", data={"note": "2026-09-11-foul-tide-or-headwind", "message": "Why?"}).text
    assert "It was the tide." in html
    assert "data-chat-file" not in html


# -- leading questions, being told, and the reply arriving ------------------------------


def test_the_mode_and_the_note_reach_the_tutor(vault):
    fake = FakeTutor()
    client = _client(vault, fake)
    card = _card(client, "L3-NAV-01a", "basic")
    client.post("/chat/ask", data={"card": card["id"], "revealed": "1", "message": "Why?"})
    client.post("/chat/ask", data={"card": card["id"], "revealed": "1", "message": "Why?", "mode": "tell"})
    client.post("/chat/ask", data={"card": card["id"], "revealed": "1", "message": "Why?", "mode": "shout"})
    client.post("/chat/ask", data={"card": card["id"], "revealed": "0", "message": "Why?", "mode": "tell"})
    lead, tell, unknown, hidden = (r.prompt for r in fake.requests)
    assert "exactly one short leading question" in lead and "## The note (outcomes/L3-NAV-01a.md)" in lead
    assert "Answer directly" in tell
    assert "exactly one short leading question" in unknown  # an unknown mode is the default
    assert "Never state or confirm the answer" in hidden and "## The note (" not in hidden


def test_the_panel_offers_just_tell_me_only_once_nothing_is_hidden(vault):
    client = _client(vault, FakeTutor())
    card = _card(client, "L3-NAV-01a", "basic")
    hidden = client.get(f"/chat/panel?card={card['id']}&revealed=0").text
    shown = client.get(f"/chat/panel?card={card['id']}&revealed=1").text
    assert re.search(r'<p class="chat-tell-row" hidden', hidden)
    assert "Just tell me" in shown and not re.search(r'<p class="chat-tell-row" hidden', shown)
    assert 'name="mode" id="chat-mode" value="lead"' in shown
    note = client.get("/chat/panel?note=L3-NAV-01a").text
    assert "Just tell me" in note and not re.search(r'<p class="chat-tell-row" hidden', note)


# -- who answers: the Socratic tutor or the professor ----------------------------------


def test_the_professor_prompt_asks_for_examples_at_medium_depth():
    prompt = build_prompt(_basic_context(True), [], "Why minus?", "", voice="professor", note_text="The stream moves.")
    assert "professor" in prompt.lower() and "examples" in prompt.lower()
    assert "250 to 400 words" in prompt
    assert "beyond the notes" in prompt.lower()
    assert BASIC_ANSWER in prompt and "## The note (outcomes/L3-NAV-01a.md)" in prompt
    assert "exactly one short leading question" not in prompt and "At most 120 words" not in prompt


def test_before_the_reveal_the_professor_still_only_hints():
    prompt = build_prompt(_basic_context(False), [], "Tell me everything.", "", voice="professor",
                          note_text="Speed over ground is " + BASIC_ANSWER + ".")
    assert "Never state or confirm the answer" in prompt
    assert BASIC_ANSWER not in prompt and "250 to 400 words" not in prompt


def test_the_voice_chooses_the_model_the_budget_and_the_standing_instructions(vault):
    fake = FakeTutor()
    client = _client(vault, fake)
    card = _card(client, "L3-NAV-01a", "basic")
    for data in ({}, {"voice": "professor"}, {"voice": "oracle"}, {"voice": "professor", "revealed": "0"}):
        client.post("/chat/ask", data={"card": card["id"], "revealed": "1", "message": "Why?", **data})
    socratic, professor, unknown, hidden = fake.requests
    assert professor.model == tutor.VOICES["professor"].model != tutor.DEFAULT_TUTOR_MODEL
    assert professor.effort == "medium" and professor.budget_usd == tutor.VOICES["professor"].budget_usd > 0.25
    assert "You are the professor" in professor.system and "[[highlight:" in professor.system
    assert "250 to 400 words" in professor.prompt
    # The tutor as it was: nothing asked for means the Socratic voice, and so does a voice nobody has.
    for request in (socratic, unknown):
        assert (request.model, request.effort, request.budget_usd) == (tutor.DEFAULT_TUTOR_MODEL, "low", 0.25)
        assert "You are the tutor" in request.system and "exactly one short leading question" in request.prompt
    # A hint is a hint whoever was asked for: the small model, and no answer in the prompt.
    assert hidden.model == tutor.DEFAULT_TUTOR_MODEL and "You are the tutor" in hidden.system
    assert "Never state or confirm the answer" in hidden.prompt


def test_a_professor_reply_is_offered_for_filing_and_a_hint_from_it_is_not(vault):
    client = _client(vault, FakeTutor())
    card = _card(client, "L3-NAV-01a", "basic")
    told = client.post("/chat/ask", data={"card": card["id"], "revealed": "1", "message": "Why?", "voice": "professor"})
    assert "File this answer" in told.text
    hint = client.post("/chat/ask", data={"card": card["id"], "revealed": "0", "message": "Why?", "voice": "professor"})
    assert "File this answer" not in hint.text


def test_the_panel_offers_both_voices_and_starts_on_the_socratic_one(vault):
    client = _client(vault, FakeTutor())
    card = _card(client, "L3-NAV-01a", "basic")
    for url in (f"/chat/panel?card={card['id']}&revealed=0", "/chat/panel?note=L3-NAV-01a"):
        html = client.get(url).text
        assert re.search(r'<input type="radio" name="voice" value="socratic" checked>', html)
        assert re.search(r'<input type="radio" name="voice" value="professor">', html)
    # The choice is kept on the device, since the panel is drawn afresh for every card.
    assert "chatVoice" in client.get("/note/L3-NAV-01a").text


def test_the_chat_has_grips_to_pull_it_taller_and_wider_and_both_sizes_are_kept(vault):
    client = _client(vault, FakeTutor())
    panel = client.get("/chat/panel?note=L3-NAV-01a").text
    assert panel.index('id="chat-thread"') < panel.index('data-chat-grip="height"') < panel.index('id="chat-form"')
    assert 'data-chat-grip="width"' in panel and panel.count('role="separator"') == 2
    page = client.get("/note/L3-NAV-01a").text
    assert "chatHeight" in page and "chatWidth" in page


def test_the_professor_has_its_own_standing_instructions():
    system = tutor.standing_instructions(outcome_label="ILO", voice="professor")
    assert "one ILO at a time" in system and "$\\frac{a}{b}$" in system
    assert "Short, always" not in system


class StreamingTutor(FakeTutor):
    """Thinks aloud, turns to a tool, then writes its reply in pieces."""

    def reply(self, request: TutorRequest) -> TutorReply:
        if request.on_text is not None:
            request.on_text("Let me look.")
            request.on_text(None)
            for piece in ("What moves, ", "the boat or the water?"):
                request.on_text(piece)
        return super().reply(request)


def _lines(response) -> list[dict]:
    import json
    return [json.loads(line) for line in response.text.splitlines() if line.strip()]


def test_a_streamed_reply_arrives_in_pieces_and_ends_with_the_finished_exchange(vault):
    client = _client(vault, StreamingTutor(["What moves, the boat or the water?"]))
    card = _card(client, "L3-NAV-01a", "basic")
    response = client.post("/chat/stream", data={"card": card["id"], "revealed": "1", "message": "Why minus?"})
    assert response.status_code == 200 and response.headers["content-type"].startswith("application/x-ndjson")
    items = _lines(response)
    assert items[:4] == [{"text": "Let me look."}, {"reset": True}, {"text": "What moves, "},
                         {"text": "the boat or the water?"}]
    last = items[-1]
    assert last["failed"] is False
    assert "Why minus?" in last["html"] and "What moves, the boat or the water?" in last["html"]
    assert _conversation(last["html"])
    # The exchange is kept exactly as one through /chat/ask is.
    again = client.post("/chat/ask", data={"card": card["id"], "revealed": "1", "message": "The water",
                                           "conversation": _conversation(last["html"])})
    assert "Why minus?" in client.app.state.tutor.requests[-1].prompt and again.status_code == 200


def test_a_tutor_that_cannot_stream_still_ends_the_stream_with_its_reply(vault):
    client = _client(vault, FakeTutor(["Plain reply."]))
    items = _lines(client.post("/chat/stream", data={"note": "L3-NAV-01a", "message": "Why?"}))
    assert len(items) == 1 and "Plain reply." in items[0]["html"] and items[0]["failed"] is False


def test_a_streamed_failure_ends_with_a_failed_fragment_and_a_bad_message_is_refused_first(vault):
    client = _client(vault, FakeTutor(error=RuntimeError("boom")))
    items = _lines(client.post("/chat/stream", data={"note": "L3-NAV-01a", "message": "Why?"}))
    assert items[-1]["failed"] is True and "could not answer" in items[-1]["html"]
    assert client.post("/chat/stream", data={"note": "L3-NAV-01a", "message": " "}).status_code == 400
    assert client.post("/chat/stream", data={"note": "no-such-note", "message": "Why?"}).status_code == 404


def test_stream_pieces_are_read_from_raw_events():
    assert tutor.stream_piece({"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Hi"}}) == "Hi"
    assert tutor.stream_piece({"type": "content_block_start", "content_block": {"type": "tool_use"}}) is None
    for event in ({"type": "content_block_start", "content_block": {"type": "text"}}, {"type": "message_stop"},
                  {"type": "content_block_delta", "delta": {"type": "input_json_delta", "partial_json": "{"}}):
        assert tutor.stream_piece(event) is tutor._NOTHING


def test_the_page_shows_the_tutor_working_and_keeps_the_thread_at_the_bottom(vault):
    client = _client(vault, FakeTutor())
    html = client.get("/note/L3-NAV-01a").text
    for needed in ("chat-dots", "/chat/stream", "scrollTop = thread.scrollHeight", "data-chat-tell"):
        assert needed in html, needed
