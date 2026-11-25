# What a build costs

These figures are measured, not projected. They come from the append-only
`log.md` of one real build: a professional exam curriculum, three levels,
176 source documents, 989 outcome notes and 860 concept notes, built between
13 September and 4 October 2026. Every number below was summed from the
`spend`, `tagged` and `tree` lines that the tool writes into the log at the end
of each run. Where the log does not hold a number, this file says so rather
than guessing one.

In short: **about $0.68 of model time per outcome note, at API list prices,
of which about $0.52 is writing the note and about $0.16 is classifying the
text it is written from.** The whole three-level build logged $671.91. It was
run on a Claude subscription, so that figure is what the same work would have
cost through the API, not money that was paid. Read "How to read this" before
quoting it.

## What was built

| | Level 1 | Level 2 | Level 3 | Total |
|---|---:|---:|---:|---:|
| Source documents (`raw/manifest.jsonl`) | 93 | 47 | 36 | 176 |
| Source format | PDF | PDF | ePub | |
| Document tree nodes | 2,005 | 1,575 | 2,965 | 6,545 |
| Text chunks | 2,459 | 2,449 | 2,889 | 7,797 |
| Exhibits lifted out | 38 | 12 | 259 | 309 |
| Outcome notes on disk | 365 | 377 | 247 | 989 |
| of which with content (draft or reviewed) | 364 | 377 | 247 | 988 |
| Concept notes (shared across levels) | | | | 860 |

## Cost per stage

| Stage | What calls a model | Runs logged | Items | Logged cost | Average |
|---|---|---:|---:|---:|---:|
| ingest | nothing (trees come from headings or bookmarks) | 176 | 7,797 chunks | $0 | $0 |
| tag | one call per chunk | 527 | 7,923 chunks sent | $173.06 | $0.022 per chunk |
| compile | one agent loop per outcome note | 205 | 960 notes written, 6 refused | $498.85 | $0.52 per note written |
| concepts apply | nothing | 14 | | $0 | $0 |
| index, cards | nothing | not logged | | $0 | $0 |
| **Total** | | | | **$671.91** | **$0.68 per outcome note** |

The tag average per run ranged from $0.016 to $0.047 per chunk (median
$0.023, over the 249 runs that sent at least one chunk). The compile average
per run ranged from $0.29 to $2.50 per note (median $0.51, over 205 runs).
The dearest notes are those whose outcome draws on a long stretch of text.

## Cost per level

| | Level 1 | Level 2 | Level 3 | Total |
|---|---:|---:|---:|---:|
| Chunks sent to tag | 2,475 | 2,471 | 2,977 | 7,923 |
| Tag cost | $54.50 | $59.27 | $59.29 | $173.06 |
| Tag cost per chunk | $0.022 | $0.024 | $0.020 | $0.022 |
| Notes written by compile | 406 | 317 | 237 | 960 |
| Compile cost | $202.39 | $194.38 | $102.08 | $498.85 |
| Compile cost per note written | $0.50 | $0.61 | $0.43 | $0.52 |
| Total logged cost | $256.90 | $253.64 | $161.37 | $671.91 |
| Total per outcome note with content | $0.71 | $0.67 | $0.65 | $0.68 |

More chunks were sent to tag than were ingested, and more notes were written
than exist, because some documents were retagged and some notes recompiled
after a prompt or rule changed. Those reruns are part of the real cost of the
build and are included.

## Time

Wall time per run is not in the log: each entry carries one timestamp, taken
when the run ends. What can be derived is the gap between consecutive entries
for the same unit (ingest, then tag, then compile), taken only where a run
followed straight on from the one before and was not interrupted:

| | Level 1 | Level 2 | Level 3 |
|---|---:|---:|---:|
| Tag, seconds per chunk (median) | 10 (72 runs) | 10 (12 runs) | 6 (18 runs) |
| Compile, seconds per note (median) | 89 (86 runs) | 90 (33 runs) | 77 (30 runs) |
| First to last entry | 22 to 25 Sep | 3 Oct 11:20 to 4 Oct 08:18 | 13 to 18 Sep |

Levels 1 and 2 ran six modules at a time, so these are times per item with six
workers sharing one machine, not serial times. The elapsed spans include
waiting for the subscription's usage window to reset, and Level 3 was built
while the tool itself was still being written, so the spans say little about
how long a build has to take.

## How to read this

- **The dollars are API-equivalent, not a bill.** The whole build ran on a
  Claude subscription through the
  [Claude Agent SDK](https://docs.claude.com/en/docs/agent-sdk/overview), with
  no API key. For tagging, the tool takes the token usage the SDK reports and
  prices it from a table in `textbook/model.py` (input, output, cache reads at
  a tenth of input, cache writes at 1.25 times input). For compile, it records
  the dollar figure the SDK itself reports for each agent loop. Both are what
  the work would cost at API list prices, as those prices stood when the table
  was copied; neither is what was paid. On an API key the figure would be a
  real charge.
- **They are actual usage, not worst-case estimates.** The tool also checks a
  worst-case estimate before each call against a per-run ceiling, but the
  logged figure is what was used, not that ceiling.
- **No token counts.** The tool meters tokens but logs only the dollar figure
  derived from them, so input and output tokens cannot be recovered from the
  log.
- **No model names.** The log does not record which model ran. The defaults
  in the code are `claude-sonnet-5` at low effort for tagging and
  `claude-opus-5` at high effort for compile; the log cannot confirm that no
  run overrode them.
- **Compile cost is understated, by an amount the log cannot tell.** A compile
  run writes its log entry only when it finishes. A run killed part-way
  through (by the subscription's usage limit, or by the machine) leaves the
  notes it wrote on disk but no entry and no cost. 81 notes with content (10
  at Level 1, 60 at Level 2, 11 at Level 3, about 8% of the total) never
  appear as compiled in the log, so their cost is missing from the tables.
  The "per note written" averages are unaffected, since they divide logged
  cost by logged notes; the "per outcome note with content" figures and the
  totals are low by whatever those 81 notes cost.
- **Tag cost may also be slightly understated** for the same reason: a tag
  run killed outright writes no entry, although one stopped cleanly by the
  usage limit does (296 tag entries end in a stop, 278 of them having sent
  nothing).
- **Stages that make no model call cost nothing here.** Ingest built every
  tree from the documents' own headings (ePub) or bookmarks (PDF), so the
  paid structure-inference path was never used. Concept application, the
  index and the card export do not call a model at all. Answering questions
  against the finished wiki (8 `query` entries) was done in separate sessions
  and is not metered by the tool.
- **What this predicts for another book.** Cost scales with the amount of
  text (tagging, about two cents a chunk) and with the number of outcomes
  (compile, about fifty cents a note, more for outcomes that draw on a lot of
  text). A chunk here is a section of the document cut to a token bound; this
  build averaged about 44 chunks a document. Other subjects, prompts or prices
  will move these figures.

The aggregation was done by a throwaway script over `log.md`, and the stage
totals were checked against an independent `awk` sum of every `spend` line in
the log; the two agree to the cent.
