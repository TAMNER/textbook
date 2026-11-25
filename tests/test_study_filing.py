"""Filing a tutor's answer into the vault as a query note.

The one write into the notes the app makes besides its own log. It goes
through the vault's write gate and must leave a vault the validator passes:
a query note in the query shape, one log entry, and nothing else touched.
A fake tutor stands in for the model throughout.
"""

from __future__ import annotations

import hashlib
import html as html_lib
import json
import re
import shutil
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from textbook.lint import lint_vault
from textbook.notes import parse_note
from textbook.study.app import create_app
from textbook.study.filing import FilingError, file_answer, slugify
from textbook.study.tutor import TutorReply, TutorRequest

FIXTURE = Path(__file__).parent / "fixtures" / "vault"
READING = Path(__file__).parent / "fixtures" / "readings" / "allocating-jars.md"
ASKED = date(2026, 11, 17)


class FakeTutor:
    def __init__(self, replies: list[str] | None = None, error: Exception | None = None):
        self.replies = list(replies or ["A reply."])
        self.error = error
        self.requests: list[TutorRequest] = []

    def reply(self, request: TutorRequest) -> TutorReply:
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        text = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        return TutorReply(text=text, cost_usd=0.0)


@pytest.fixture
def vault(tmp_path):
    root = tmp_path / "vault"
    shutil.copytree(FIXTURE, root)
    return root


def _client(vault: Path, fake: FakeTutor) -> TestClient:
    app = create_app(vault)
    app.state.tutor = fake
    return TestClient(app)


def _card(client: TestClient, stem: str, kind: str) -> dict:
    return next(c for c in client.app.state.study.cards
                if c["note"] == f"outcomes/{stem}.md" and c["type"] == kind)


def _snapshot(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def _changed(before: dict[str, str], after: dict[str, str]) -> set[str]:
    return {k for k in before.keys() | after.keys() if before.get(k) != after.get(k)}


def _log_entries(root: Path) -> list[str]:
    path = root / "log.md"
    if not path.is_file():
        return []
    return re.findall(r"^## \S+ .*$", path.read_text(encoding="utf-8"), re.MULTILINE)


def _file_control(html: str) -> dict | None:
    """The form values the reply's "File this answer" control posts, or None."""
    match = re.search(r"<button[^>]*data-chat-file[^>]*>", html, re.DOTALL)
    if match is None:
        return None
    vals = re.search(r"hx-vals='([^']*)'", match[0])
    assert vals, match[0]
    return json.loads(html_lib.unescape(vals[1]))


def _ask(client: TestClient, **data) -> str:
    response = client.post("/chat/ask", data={"mode": "tell", **data})
    assert response.status_code == 200, response.text
    return response.text


def _queries(root: Path) -> set[str]:
    return {p.name for p in (root / "queries").glob("*.md")}


def _assert_lints(root: Path) -> None:
    report = lint_vault(root)
    assert report.problems == [], [f"{p.path}: {p.message}" for p in report.problems]


def _ingest(root: Path) -> str:
    from textbook.ingest import ingest

    return ingest(root, READING, unit="L3-NAV-01", source="fixture").doc_id


# -- the slug ------------------------------------------------------------------------


@pytest.mark.parametrize("question, expected", [
    ("Which hurts more, a foul tide or a headwind?", "which-hurts-more-a-foul-tide-or-a-headwind"),
    ("../../etc/passwd", "etc-passwd"),
    ("C:\\Windows\\system32\\..", "c-windows-system32"),
    ("Café crème — à la carte?", "cafe-creme-a-la-carte"),
    ("...", "answer"),
    ("日本語の質問", "answer"),
    ("   ", "answer"),
])
def test_the_slug_is_safe_ascii_and_never_empty(question, expected):
    assert slugify(question) == expected


def test_the_slug_is_at_most_sixty_characters_and_ends_cleanly():
    slug = slugify("word " * 40)
    assert len(slug) <= 60
    assert not slug.endswith("-") and not slug.startswith("-")
    assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", slug)


# -- file_answer ---------------------------------------------------------------------


def test_file_answer_writes_a_query_note_in_the_query_shape(vault):
    before = _snapshot(vault)
    filed = file_answer(vault, question="Why is a foul tide worse?",
                        answer_markdown="Because the water moves. See [[Tidal stream]].",
                        outcomes=["L3-NAV-01a"], concepts=["Tidal stream"], asked=ASKED)
    assert filed.slug == "why-is-a-foul-tide-worse"
    assert filed.path == vault / "queries" / "2026-11-17-why-is-a-foul-tide-worse.md"
    note = parse_note(filed.path.read_text(encoding="utf-8"))
    assert note.type == "query"
    assert note.meta.question == "Why is a foul tide worse?"
    assert note.meta.outcomes == ["[[L3-NAV-01a]]"]
    assert note.meta.concepts == ["[[Tidal stream]]"]
    assert note.meta.provenance == [] and note.meta.aliases == []
    assert str(note.meta.asked) == "2026-11-17"
    assert "Why is a foul tide worse?" in note.body and "Because the water moves." in note.body
    assert note.links == []
    assert _changed(before, _snapshot(vault)) == {"queries/" + filed.path.name, "log.md"}
    _assert_lints(vault)


def test_file_answer_refuses_without_an_outcome_and_writes_nothing(vault):
    before = _snapshot(vault)
    for outcomes in ([], ["L3-NAV-09z"], ["Tidal stream"]):
        with pytest.raises(FilingError):
            file_answer(vault, question="Q?", answer_markdown="A.", outcomes=outcomes, concepts=[], asked=ASKED)
    assert _snapshot(vault) == before


def test_unknown_concepts_are_left_out(vault):
    filed = file_answer(vault, question="Q?", answer_markdown="A.", outcomes=["L3-NAV-01a"],
                        concepts=["Leeway", "../outcomes/L3-NAV-01a", "Tidal stream"], asked=ASKED)
    assert parse_note(filed.path.read_text(encoding="utf-8")).meta.concepts == ["[[Tidal stream]]"]
    _assert_lints(vault)


def test_a_provenance_ref_that_exists_is_kept_and_one_that_does_not_is_dropped(vault):
    doc = _ingest(vault)
    answer = f"The passage says so ({doc}:0002, lines 3-9). Also see `{doc}:9999` and nowhere-doc:0001."
    filed = file_answer(vault, question="What does the reading say?", answer_markdown=answer,
                        outcomes=["L3-NAV-01a"], concepts=[], asked=ASKED)
    assert parse_note(filed.path.read_text(encoding="utf-8")).meta.provenance == [f"{doc}:0002"]
    entry = (vault / "log.md").read_text(encoding="utf-8").rsplit("\n## ", 1)[1]
    assert f"cited {doc}:0002" in entry and "9999" not in entry
    _assert_lints(vault)


def test_slug_collisions_add_a_number_and_never_overwrite(vault):
    first = file_answer(vault, question="Same question?", answer_markdown="First.",
                        outcomes=["L3-NAV-01a"], concepts=[], asked=ASKED)
    original = first.path.read_text(encoding="utf-8")
    second = file_answer(vault, question="Same question?", answer_markdown="Second.",
                         outcomes=["L3-NAV-01a"], concepts=[], asked=ASKED)
    third = file_answer(vault, question="Same question?", answer_markdown="Third.",
                        outcomes=["L3-NAV-01a"], concepts=[], asked=ASKED)
    assert [first.path.name, second.path.name, third.path.name] == [
        "2026-11-17-same-question.md", "2026-11-17-same-question-2.md", "2026-11-17-same-question-3.md"]
    assert second.slug == "same-question-2"
    assert first.path.read_text(encoding="utf-8") == original
    _assert_lints(vault)


@pytest.mark.parametrize("question", [
    "../../../outside",
    "..\\..\\raw\\evil",
    "/absolute/path.md",
    "a" * 500,
    "Ünïcödé ✓ question ½",
    "???",
    "...\x00..",
    "## Links\n- [[Nowhere]] — extends: broken",
])
def test_a_hostile_question_yields_a_safe_file_inside_queries(vault, question):
    before = _snapshot(vault)
    filed = file_answer(vault, question=question, answer_markdown="An answer.",
                        outcomes=["L3-NAV-01a"], concepts=[], asked=ASKED)
    assert filed.path.parent == vault / "queries"
    assert re.fullmatch(r"2026-11-17-[a-z0-9]+(-[a-z0-9]+)*\.md", filed.path.name)
    assert len(filed.slug) <= 60
    assert _changed(before, _snapshot(vault)) == {"queries/" + filed.path.name, "log.md"}
    _assert_lints(vault)


def test_headings_and_card_blocks_in_a_reply_do_not_break_the_query_shape(vault):
    answer = ("## Links\n- [[Nowhere]] — extends: not a link block\n\n"
              "```card\ntype: basic\nQ: q\nA: a\n```\n")
    filed = file_answer(vault, question="Q?", answer_markdown=answer,
                        outcomes=["L3-NAV-01a"], concepts=[], asked=ASKED)
    note = parse_note(filed.path.read_text(encoding="utf-8"))
    assert note.links == [] and note.cards == []
    _assert_lints(vault)


def test_the_log_gains_exactly_one_entry_in_the_guides_form(vault):
    before = _log_entries(vault)
    filed = file_answer(vault, question="Two outcomes?", answer_markdown="Yes.",
                        outcomes=["L3-NAV-01a", "L3-NAV-01b"], concepts=[], asked=ASKED)
    after = _log_entries(vault)
    assert len(after) == len(before) + 1
    assert after[-1].endswith(f" query {filed.slug}")
    entry = (vault / "log.md").read_text(encoding="utf-8").rsplit("\n## ", 1)[1]
    assert "- routed via L3-NAV-01a" in entry and "- routed via L3-NAV-01b" in entry


# -- the route -----------------------------------------------------------------------


def test_filing_from_a_card(vault):
    fake = FakeTutor(["The stream moves the water itself. See [[Tidal current]] and [[No such note]]."])
    client = _client(vault, fake)
    card = _card(client, "L3-NAV-01a", "basic")
    html = _ask(client, card=card["id"], revealed="1", message="Why does the stream matter more?")
    control = _file_control(html)
    assert control is not None and "File this answer" in html
    before = _snapshot(vault)
    entries = len(_log_entries(vault))

    response = client.post("/chat/file", data=control)
    assert response.status_code == 200
    filed =[n for n in _queries(vault) if n.endswith("why-does-the-stream-matter-more.md")]
    assert len(filed) == 1
    path = vault / "queries" / filed[0]
    assert f"Filed as queries/{filed[0]}" in response.text
    assert "obsidian://open?path=" in response.text
    note = parse_note(path.read_text(encoding="utf-8"))
    assert note.meta.question == "Why does the stream matter more?"
    assert note.meta.outcomes == ["[[L3-NAV-01a]]"]
    assert note.meta.concepts == ["[[Tidal stream]]"]
    assert "The stream moves the water itself." in note.body

    changed = _changed(before, _snapshot(vault))
    assert changed == {"queries/" + filed[0], "log.md"}
    assert not any(c.startswith("raw/") for c in changed)
    assert len(_log_entries(vault)) == entries + 1
    _assert_lints(vault)


def test_a_hint_before_the_reveal_carries_no_control(vault):
    client = _client(vault, FakeTutor(["Think about the water."]))
    card = _card(client, "L3-NAV-01a", "basic")
    html = _ask(client, card=card["id"], revealed="0", message="Hint please")
    assert _file_control(html) is None
    assert "File this answer" not in html


def test_a_failure_message_carries_no_control(vault):
    client = _client(vault, FakeTutor(error=RuntimeError("boom")))
    card = _card(client, "L3-NAV-01a", "basic")
    html = _ask(client, card=card["id"], revealed="1", message="Why?")
    assert _file_control(html) is None


def test_filing_from_an_outcome_note(vault):
    client = _client(vault, FakeTutor(["Speed over ground is boat speed minus stream."]))
    html = _ask(client, note="L3-NAV-01b", message="How do I work out speed over ground?")
    response = client.post("/chat/file", data=_file_control(html))
    assert response.status_code == 200 and "Filed as queries/" in response.text
    (name,) = _queries(vault) - _queries(FIXTURE)
    note = parse_note((vault / "queries" / name).read_text(encoding="utf-8"))
    assert note.meta.outcomes == ["[[L3-NAV-01b]]"]
    _assert_lints(vault)


def test_filing_from_a_concept_note_with_a_linked_outcome(vault):
    client = _client(vault, FakeTutor(["It is the horizontal movement of water."]))
    html = _ask(client, note="Tidal stream", message="What is a tidal stream?")
    response = client.post("/chat/file", data=_file_control(html))
    assert "Filed as queries/" in response.text
    (name,) = _queries(vault) - _queries(FIXTURE)
    note = parse_note((vault / "queries" / name).read_text(encoding="utf-8"))
    assert note.meta.outcomes == ["[[L3-NAV-01a]]"]
    _assert_lints(vault)


def test_filing_from_a_concept_note_with_no_linked_outcome_says_why_and_writes_nothing(vault):
    (vault / "concepts" / "Leeway.md").write_text(
        "---\ntype: concept\nlevels: [3]\naliases: []\n---\n\n## Level 3\n\nSideways drift from the wind.\n",
        encoding="utf-8")
    client = _client(vault, FakeTutor(["Leeway is drift."]))
    html = _ask(client, note="Leeway", message="What is leeway?")
    before = _snapshot(vault)
    response = client.post("/chat/file", data=_file_control(html))
    assert response.status_code == 200
    assert "Filed as" not in response.text
    assert "could not be filed" in response.text.lower()
    assert _snapshot(vault) == before


def test_filing_twice_returns_the_first_result(vault):
    client = _client(vault, FakeTutor(["An answer."]))
    html = _ask(client, note="L3-NAV-01a", message="Once only?")
    control = _file_control(html)
    first = client.post("/chat/file", data=control)
    entries = len(_log_entries(vault))
    second = client.post("/chat/file", data=control)
    assert second.status_code == 200 and second.text == first.text
    assert len(_queries(vault) - _queries(FIXTURE)) == 1
    assert len(_log_entries(vault)) == entries


def test_each_reply_in_a_conversation_is_filed_on_its_own(vault):
    client = _client(vault, FakeTutor(["First answer.", "Second answer."]))
    first = _ask(client, note="L3-NAV-01a", message="First question?")
    one = _file_control(first)
    second = _ask(client, note="L3-NAV-01a", message="Second question?", conversation=one["conversation"])
    two = _file_control(second)
    assert two["conversation"] == one["conversation"] and two["index"] != one["index"]
    client.post("/chat/file", data=two)
    (name,) = _queries(vault) - _queries(FIXTURE)
    note = parse_note((vault / "queries" / name).read_text(encoding="utf-8"))
    assert note.meta.question == "Second question?" and "Second answer." in note.body


def test_unknown_conversation_or_index_is_404(vault):
    client = _client(vault, FakeTutor(["An answer."]))
    control = _file_control(_ask(client, note="L3-NAV-01a", message="Q?"))
    before = _snapshot(vault)
    for data in ({"conversation": "feedface00000000", "index": control["index"]},
                 {"conversation": control["conversation"], "index": "99"},
                 {"conversation": control["conversation"], "index": "-1"},
                 {"conversation": control["conversation"], "index": "../1"},
                 {"conversation": control["conversation"]},
                 {}):
        assert client.post("/chat/file", data=data).status_code == 404
    assert _snapshot(vault) == before


def test_a_hint_reply_cannot_be_filed_by_guessing_its_index(vault):
    client = _client(vault, FakeTutor(["A hint."]))
    card = _card(client, "L3-NAV-01a", "basic")
    html = _ask(client, card=card["id"], revealed="0", message="Hint?")
    conversation = re.search(r'id="chat-conversation" value="([0-9a-f]+)"', html)[1]
    for index in ("0", "1"):
        assert client.post("/chat/file", data={"conversation": conversation, "index": index}).status_code == 404


def test_the_filed_answer_is_known_to_the_app_afterwards(vault, monkeypatch):
    client = _client(vault, FakeTutor(["An answer."]))
    calls: list[int] = []
    study = client.app.state.study
    original = study.reload
    monkeypatch.setattr(study, "reload", lambda: (calls.append(1), original())[1])
    client.post("/chat/file", data=_file_control(_ask(client, note="L3-NAV-01a", message="Reload?")))
    assert calls == [1]


# -- image links and a failed log --------------------------------------------------------


@pytest.mark.parametrize("reply", [
    "See the chart.\n\n![Exhibit 1](exhibit.png)",
    "See ![x](raw/nothing.png) here.",
    "Nested ![![a](b.png)](c.png) link.",
    "In a fence:\n\n```\n![x](inside.png)\n```\n",
])
def test_an_image_link_in_a_reply_never_leaves_a_note_lint_rejects(vault, reply):
    _assert_lints(vault)
    client = _client(vault, FakeTutor([reply]))
    html = _ask(client, note="L3-NAV-01a", message="Why does it matter?")
    response = client.post("/chat/file", data=_file_control(html))
    assert response.status_code == 200 and "Filed as queries/" in response.text
    (name,) = _queries(vault) - _queries(FIXTURE)
    body = parse_note((vault / "queries" / name).read_text(encoding="utf-8")).body
    assert "![" not in body
    _assert_lints(vault)


def test_an_image_link_in_the_question_never_leaves_a_note_lint_rejects(vault):
    filed = file_answer(vault, question="What is ![this](nowhere.png)?", answer_markdown="An answer.",
                        outcomes=["L3-NAV-01a"], concepts=[], asked=ASKED)
    assert "![" not in parse_note(filed.path.read_text(encoding="utf-8")).body
    _assert_lints(vault)


def test_a_web_image_link_is_kept(vault):
    filed = file_answer(vault, question="Q?", answer_markdown="See ![chart](https://example.org/c.png).",
                        outcomes=["L3-NAV-01a"], concepts=[], asked=ASKED)
    assert "![chart](https://example.org/c.png)" in filed.path.read_text(encoding="utf-8")
    _assert_lints(vault)


def test_a_log_that_cannot_be_written_leaves_no_note_and_a_retry_files_once(vault, monkeypatch):
    import textbook.study.filing as filing

    client = _client(vault, FakeTutor(["An answer."]))
    control = _file_control(_ask(client, note="L3-NAV-01a", message="Q?"))
    before = _snapshot(vault)
    entries = len(_log_entries(vault))
    original = filing.append_log

    def locked(*args, **kwargs):
        raise PermissionError("log.md is locked")

    monkeypatch.setattr(filing, "append_log", locked)
    failed = client.post("/chat/file", data=control)
    assert failed.status_code == 200
    assert "Filed as" not in failed.text and "could not be filed" in failed.text.lower()
    assert _snapshot(vault) == before

    monkeypatch.setattr(filing, "append_log", original)
    retried = client.post("/chat/file", data=control)
    assert "Filed as queries/2026-" in retried.text
    (name,) = _queries(vault) - _queries(FIXTURE)
    assert name.endswith("-q.md") and f"Filed as queries/{name}" in retried.text
    assert len(_log_entries(vault)) == entries + 1
    _assert_lints(vault)


# -- the filed answer in the app -------------------------------------------------------


def test_a_filed_answer_opens_in_the_app_at_once(vault):
    client = _client(vault, FakeTutor(["Speed over ground is boat speed minus stream."]))
    html = _ask(client, note="L3-NAV-01b", message="How do I work out speed over ground?")
    assert client.get("/backlinks/L3-NAV-01b").status_code == 200  # cache the backlinks first
    response = client.post("/chat/file", data=_file_control(html))
    (name,) = _queries(vault) - _queries(FIXTURE)
    stem = name[:-3]
    assert f'href="/note/{stem}"' in response.text and "obsidian://open?path=" in response.text
    page = client.get(f"/note/{stem}")
    assert page.status_code == 200 and "How do I work out speed over ground?" in page.text
    assert f'href="/note/{stem}"' in client.get("/backlinks/L3-NAV-01b").text
    assert f'href="/note/{stem}"' in client.get("/search", params={"q": "speed over ground"}).text


# -- wikilinks in what is filed ----------------------------------------------------------


def _dangling_in(root: Path, path: Path) -> list[str]:
    return [target for p, target in lint_vault(root).dangling if p == path]


def test_a_wikilink_to_no_note_is_filed_as_its_text(vault):
    filed = file_answer(
        vault, question="What do [[Ghost question]] and [[Tidal stream]] mean?",
        answer_markdown="See [[No such note]], [[Nowhere|the shown words]], [[L3-NAV-01b]], "
                        "[[L3-NAV-01a#Key points|key points]] and ![[Missing embed]].",
        outcomes=["L3-NAV-01a"], concepts=[], asked=ASKED)
    body = parse_note(filed.path.read_text(encoding="utf-8")).body
    assert "[[Ghost question]]" not in body and "Ghost question" in body
    assert "[[No such note]]" not in body and "See No such note," in body
    assert "[[Nowhere" not in body and "the shown words" in body
    assert "Missing embed" in body and "[[Missing embed]]" not in body
    assert "[[Tidal stream]]" in body and "[[L3-NAV-01b]]" in body
    assert "[[L3-NAV-01a#Key points|key points]]" in body
    assert _dangling_in(vault, filed.path) == []
    _assert_lints(vault)


def test_a_wikilink_by_alias_or_other_case_points_at_the_note_by_name(vault):
    filed = file_answer(vault, question="Q?", answer_markdown="See [[Tidal current]] and [[l3-nav-01b]].",
                        outcomes=["L3-NAV-01a"], concepts=[], asked=ASKED)
    body = parse_note(filed.path.read_text(encoding="utf-8")).body
    assert "[[Tidal stream|Tidal current]]" in body and "[[L3-NAV-01b|l3-nav-01b]]" in body
    assert _dangling_in(vault, filed.path) == []


def test_at_most_five_notes_are_linked_from_a_filed_answer(vault):
    for n in range(1, 8):
        (vault / "concepts" / f"C{n}.md").write_text(
            f"---\ntype: concept\nlevels: [3]\naliases: []\n---\n\n## Level 3\n\nConcept {n}.\n", encoding="utf-8")
    links = " ".join(f"[[C{n}]]" for n in range(1, 8))
    filed = file_answer(vault, question="Q?", answer_markdown=f"{links} and [[C1]] again.",
                        outcomes=["L3-NAV-01a"], concepts=[], asked=ASKED)
    note = parse_note(filed.path.read_text(encoding="utf-8"))
    from textbook.write import wikilinks_in
    assert set(wikilinks_in(note.body)) == {"C1", "C2", "C3", "C4", "C5"}
    assert "C6" in note.body and "C7" in note.body
    assert _dangling_in(vault, filed.path) == []
    # the new concepts leave the catalogue stale; the filed note itself passes
    assert [p for p in lint_vault(vault).problems if p.path == filed.path] == []


def test_a_reload_that_fails_after_filing_does_not_file_twice(vault, monkeypatch):
    from textbook.study.state import StudyState

    client = _client(vault, FakeTutor(["An answer."]))
    control = _file_control(_ask(client, note="L3-NAV-01a", message="Once only?"))

    def broken(self):
        raise RuntimeError("the log is damaged")

    monkeypatch.setattr(StudyState, "reload", broken)
    for _ in range(2):
        response = client.post("/chat/file", data=control)
        assert response.status_code == 200 and "Filed as" in response.text
    assert len(_queries(vault) - _queries(FIXTURE)) == 1
