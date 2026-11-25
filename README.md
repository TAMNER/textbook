# Textbook

Turn a textbook you own into a tutor that runs on your own machine.

You give it the book and the list of things the course expects you to be able
to do. It files the book into a wiki of plain markdown notes, one note per
learning outcome, each traceable to the page it came from. Then it helps you
study from them: flashcards on a spaced schedule, a tutor that asks you
leading questions instead of lecturing, timed essay questions marked against
a rubric, and **Grill**, where you explain an outcome aloud without notes and
are marked against the note's key points.

It was built by one person preparing for a professional exam, and is used
daily for that. It is published as it stands: it works, the edges are rough,
and the limits are listed below.

![The home page: today's target and coverage by chapter](docs/img/home.png)

![A note beside the passages of the book it was written from](docs/img/note.png)

![A flashcard in a Continue session](docs/img/practice.png)

The screenshots are of the demo vault in [`demo/`](demo/README.md): one
chapter of an openly licensed (CC BY 4.0) small-business finance textbook,
built end to end. Once installed (below), try it before building your own:

```bash
textbook serve demo/vault
```

## What is different about it

- **No vector database.** The index is a small tree of generated markdown
  files. A question is answered by reasoning down the tree to a handful of
  notes, and from a note to the exact passage of the book, in the manner of
  [PageIndex](https://github.com/VectifyAI/PageIndex). Every answer cites a
  note and a page.
- **Plain files.** Notes are markdown you can open in
  [Obsidian](https://obsidian.md/) or any editor. Study progress is one
  append-only log. There is no database, and git is the undo.
- **The model is never trusted to check itself.** Every note a model writes
  must pass a contract enforced in code before it lands. When a model marks
  your answer, each mark must quote words you actually wrote or said, and a
  quote that is not there costs the mark.
- **Any subject.** The tooling does not know what it is teaching. The course's
  own words ("module", "learning objective") come from the outline you load.
- **Yours.** Your book, your notes and your study history stay on your
  machine. Spoken answers are transcribed locally.

How each part works, and why it is built that way, is in
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). What a real three-level build
cost is in [docs/COSTS.md](docs/COSTS.md): about 0.68 US dollars of model
usage per finished note.

## Install

Python 3.11 or later. With [uv](https://docs.astral.sh/uv/):

```bash
git clone https://github.com/TAMNER/textbook.git
cd textbook
uv venv .venv
uv pip install --python .venv/bin/python -e ".[dev]"
.venv/bin/pytest
```

For spoken answers in Grill, add local speech to text
([faster-whisper](https://github.com/SYSTRAN/faster-whisper)); without it you
type:

```bash
uv pip install --python .venv/bin/python -e ".[voice]"
```

### The model

The stages that need a model use Claude through the
[Claude Agent SDK](https://code.claude.com/docs/en/agent-sdk/overview). Set
an API key from the [Claude Console](https://platform.claude.com/) in the
shell you run it from:

```bash
export ANTHROPIC_API_KEY=your-api-key
```

The SDK also supports Amazon Bedrock, Google Cloud and Microsoft Foundry; see
its [quickstart](https://code.claude.com/docs/en/agent-sdk/quickstart). Other
providers are not supported yet.

## Build a vault from your own book

A vault is a folder of notes. Every command takes the vault as its first
argument.

```bash
textbook init my-vault
```

**1. Write the outline.** This is the one step done by hand: the tree of
what the course expects, four deep. Most textbooks print it at the head of
each chapter.

```text
subject: Coastal navigation
year: 2026
labels: level=Course, topic=Section, unit=Lesson, outcome=Objective
level 1: Day Skipper
topic NAV: Navigation
unit 1: Tides
- work out the height of tide at a given time from a tide table
- explain why springs and neaps differ
```

```bash
textbook taxonomy load my-vault outline.txt --format generic   # generic is not yet the default
```

**2. Ingest a chapter** (ePub, HTML, markdown, PDF or Word), naming the unit
it teaches. The original is copied in and never changed; its text, section
tree and exhibits are extracted beside it.

```bash
textbook ingest my-vault chapter-1.epub --unit L1-NAV-01 --source book
```

**3. Tag and compile.** Tagging decides which outcome each passage teaches.
Compiling writes one note per outcome from its passages, with flashcards.
Each takes a spending ceiling in dollars and stops before crossing it.

```bash
textbook tag my-vault <doc-id> --ceiling 0.50
textbook compile my-vault --unit L1-NAV-01 --ceiling 5.00
textbook cards compile my-vault
textbook lint my-vault
```

**4. Study.**

```bash
textbook serve my-vault
```

The app opens at `http://127.0.0.1:8765`. It loads its formula renderer and
page-update library from a public CDN, so the browser needs to be online.
`serve` listens on 127.0.0.1 only and speaks plain HTTP, with no TLS.
Browsers allow the microphone only on a secure page or on `localhost`, so to
answer aloud from another device you need a reverse proxy in front of it
that adds HTTPS (and whatever access control you want); setting that up is
yours to do, and the app does nothing to secure it.

## The study app

- **Continue** serves the cards that are due, then enough new ones each day
  to have met every card three weeks before your exam date. Scheduling is
  [FSRS](https://github.com/open-spaced-repetition/py-fsrs).
- **The tutor** sits beside every note and card. Before a card's answer is
  revealed it only hints, and the answer is not in its prompt at all. After,
  it asks one leading question at a time; "Just tell me" gets a short plain
  explanation instead.
- **Grill** shows one outcome and nothing else. You explain it, spoken or
  typed; each of the note's key points comes back hit, partial or missed with
  the words that earned it, then one follow-up question on the weakest.
  The pass is 70% over your best five points, so a long note does not
  demand a long speech.
- **Home** shows days to the exam, today's target and a coverage table by
  topic, unit and outcome.

## Limits

- The outline is written by hand. A loader that reads it out of the book
  exists only for one particular curriculum's books (`--format syllabus`).
- Formulas are verified against the source only when the source carries
  MathML (ePub, HTML). Formulas in notes compiled from a PDF are marked
  unverified.
- One user, one machine, no accounts. A phone gets the same pages in one
  column, with the navigation along the bottom.
- Claude only, for now.
- You need the right to use the book you feed it. Notes compiled from a book
  are derived from it: keep them private unless its licence lets you share.

## Licence

The engine is [MIT](LICENSE). Two parts are not: the [`demo/`](demo/README.md)
folder and the screenshots in `docs/img/` are derived from a chapter of
*Financial Management for Small Businesses* by Lindon J. Robison, Steven D.
Hanson and J. Roy Black (Michigan State University Libraries), and are
licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/);
[demo/LICENSE](demo/LICENSE) has the full attribution and the changes made.
Built with the Claude Agent SDK; not an Anthropic product.

CFA® is a registered trademark of CFA Institute. This project is not affiliated with or endorsed by CFA Institute.
