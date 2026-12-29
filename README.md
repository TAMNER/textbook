# Textbook

I built Textbook while studying for the CFA exams. I wanted to practise a
question, see the passage behind the answer and challenge a mark without
searching through several books.

Across three exam levels, the project produced 989 learning outcome notes
and 860 concept notes from 176 source documents. The [build report](docs/COSTS.md)
works out at about $0.68 per outcome note at API list prices. I used a
subscription for that build.

![A study note beside the book passages it cites](docs/img/note.png)

## Try a chapter without an API key

[Download the project](https://github.com/TAMNER/textbook/archive/refs/heads/main.zip),
unzip it and open [demo/browser/index.html](demo/browser/index.html).
Reveal an answer, check the source passage and send a difficult card to the
back of the queue. The three cards work offline and reset on reload.

### Run the study app

The [demo](demo/README.md) covers loan analysis. It includes seven learning
objectives and 35 flashcards. With Python 3.11 or later and
[uv](https://docs.astral.sh/uv/), run the following on macOS or Linux.

```bash
git clone https://github.com/TAMNER/textbook.git
cd textbook
uv venv .venv
source .venv/bin/activate
uv pip install -e ".[dev]"
textbook serve demo/vault
```

Open [the study app](http://127.0.0.1:8765), choose **Continue**, then
**Show answer**. Open **Source** to check where the answer came from. The
browser loads KaTeX and htmx from a CDN, so it needs an internet connection.
Reading the notes and practising cards make no model calls.

On a keyboard, tap left Alt to show shortcuts on the controls in view and
Escape to dismiss them. In Chat, drag the divider below the thread to
change its height. On wide screens you can also resize the side panel.
The browser remembers both sizes.

![A flashcard before the answer is revealed](docs/img/practice.png)

## How marking works

For an essay or spoken explanation, the model has to quote the words that
earned each mark. The [marker](textbook/study/marking.py) checks the quote
against the answer. If it can't find the words, the point is withheld. That
catches invented evidence. The model can still misjudge what a genuine
quote means.

- **Continue** schedules reviews with [FSRS](https://github.com/open-spaced-repetition/py-fsrs).
  Set an exam date to spread new cards across the time you have left.
- **Socratic** asks a short question to help you reason through the answer.
  **Professor** gives a longer explanation with examples. Before you reveal
  a flashcard, either choice gives you a hint.
- **Grill** asks you to explain an objective from memory. You'll see which
  points you covered, with a follow-up question on the weakest one.

![The home page with today's target and coverage by chapter](docs/img/home.png)

## Where the information goes

The app stores the book, notes and review history in a local folder called
a vault. You can open the Markdown files in an editor or in
[Obsidian](https://obsidian.md/). The index follows the course outline.
Each note links to passages in a document tree, an approach inspired by
[PageIndex](https://github.com/VectifyAI/PageIndex).

Tagging, writing notes, tutoring and marking use Claude through the
[Claude Agent SDK](https://code.claude.com/docs/en/agent-sdk/overview).
These operations can send passages, notes, questions and your answers to the
model provider and may incur charges. Only use material you have permission
to process. To enable them, set `ANTHROPIC_API_KEY` in the shell that starts
the app and restart it. Keep the key out of the vault and Git.

Spoken answers are transcribed locally with
[faster-whisper](https://github.com/SYSTRAN/faster-whisper). The transcript
goes to the model for marking. To add voice input, run
`uv pip install -e ".[voice]"`. You can always type instead.

The web server listens on 127.0.0.1 and has no login. Keep it local. To
change the appearance, add a trusted stylesheet at `_meta/theme.css` in
your vault. The demo uses the default theme.

## Build a vault from your own book

With the virtual environment active, create the vault.

```bash
textbook init my-vault
```

Write the course outline in `outline.txt`. Here's a short example.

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

Load the outline and ingest your chapter. Ingest copies the source file,
extracts its text and builds the document tree.

```bash
textbook taxonomy load my-vault outline.txt --format generic
textbook ingest my-vault chapter-1.epub --unit L1-NAV-01 --source book
```

Use the document ID printed by ingest in place of `DOC_ID` below. Tagging
assigns passages to learning objectives and compilation writes the notes.
The two ceilings are in US dollars.

```bash
textbook tag my-vault DOC_ID --ceiling 0.50
textbook compile my-vault --unit L1-NAV-01 --ceiling 5.00
textbook cards compile my-vault
textbook lint my-vault
textbook serve my-vault
```

## Checks and limits

Run `python -m pytest` to exercise the engine, study app and model adapters
with test doubles. Run `textbook lint demo/vault` to check the supplied notes.
The [architecture guide](docs/ARCHITECTURE.md) explains what each check covers.

- The generic workflow needs a hand-written outline. The automatic syllabus
  loader supports one curriculum's format.
- Formula checks use the MathML in supported ePub and HTML sources. A formula
  in a note compiled from a PDF is marked unverified. The [demo notes](demo/README.md)
  explain how that differs from an error.
- Keep derived notes private unless the book's licence allows you to share them.

## Licence and attribution

The engine uses the [MIT licence](LICENSE). The [demo](demo/LICENSE) and
screenshots in `docs/img/` use [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
They draw on *Financial Management for Small Businesses* by Lindon J.
Robison, Steven D. Hanson and J. Roy Black, Michigan State University Libraries.
See [NOTICE](NOTICE) for attribution. The two Sofia Sans font files in the
browser sample use the [SIL Open Font License](demo/browser/fonts/OFL.txt).

I developed the project with AI coding assistants. Textbook is independent
of Anthropic and CFA Institute. CFA® is a registered trademark of CFA Institute.
