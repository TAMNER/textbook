# Tooling

Python 3.11, argparse, pydantic. A vault is a directory of notes; this is the
tooling that builds and checks one, and every command takes the vault root as
a parameter. Kept inside a vault, the tooling goes in a hidden directory, so
that Obsidian and default ripgrep never show it: consuming agents grepping
the vault must see notes and only notes.

```bash
uv venv .venv && uv pip install --python .venv/bin/python -e ".[dev]"   # from this directory
.venv/bin/pytest
.venv/bin/textbook lint .
.venv/bin/textbook init path/to/new/vault
.venv/bin/textbook outline from-epub book.epub [book2.epub ...] [--topic [FILE=]CODE] [-o outline.txt]
.venv/bin/textbook outline from-pdf vol1.pdf [vol2.pdf ...] [--topic "TITLE=CODE"] [--vault .] [-o outline.txt]
.venv/bin/textbook taxonomy load . path/to/outline.txt [--format syllabus|generic] [--replace]
.venv/bin/textbook index .
.venv/bin/textbook ingest . path/to/reading.epub --unit L3-AB-01 --source book [--model anthropic/<id>]
.venv/bin/textbook tree show . <doc-id> [<node-id>]
.venv/bin/textbook tag . <doc-id> --ceiling 0.50 [--model claude-sonnet-5 --effort low --retag]
.venv/bin/textbook eval tagging . <doc-id> --labels evals/tagging-smoke.jsonl
.venv/bin/textbook split . path/to/volume.epub --topic AA [--level 3] [--out _build/parts/AA]
.venv/bin/textbook split . vol2.pdf vol3.pdf --topic FSA --level 1    # a topic carried across volumes
.venv/bin/textbook compile . --unit L3-AB-01 --ceiling 5.00 [--outcome L3-AB-01a --force --no-commit --defer]
.venv/bin/textbook concepts apply .                     # drain what deferred runs queued, and relink
.venv/bin/textbook fanout . --level 1 --workers 6 --source book --volume v1.pdf [--topic ECO --dry-run]
.venv/bin/textbook reverify . [--unit L3-AB-01]          # re-decide the unverified marks, no model
.venv/bin/textbook cards compile .                      # ids written back, _build/cards.json emitted
.venv/bin/textbook cards export . --apkg _build/wiki.apkg [--images]   # --images: formulas as PNG, for AnkiWeb
.venv/bin/textbook cards export . --feed _build/feed                   # quiz-bot feed: cards.json + media/
.venv/bin/textbook log append . query <slug> --line "routed via L3-AB-01a"
```

- `textbook/layout.py` — where things live; the vault root is a parameter of every
  command, never a global. `init` creates the empty skeleton.
- `textbook/notes.py` — the outcome, unit, concept, and query contracts, the Links
  block grammar, and the outcome section order. Validation lives here, in code.
  **The model is never trusted to check its own output shape.** A query note
  is an answer the query agent filed back (`queries/`): its outcomes must be
  in the taxonomy, its concepts on disk, its provenance in a stored tree, and
  lint checks all three.
- `textbook/cards.py` — the fenced `card` block grammar.
- `textbook/lint.py` — walks the typed directories and collects every problem
  rather than raising on the first, so a bad batch costs one fix. It also
  refuses ids the taxonomy does not hold, reports coverage by status
  per unit, and fails on a stale `index.md`.
- `textbook/taxonomy.py` — the outcome tree the vault is tagged against: levels,
  topics, units, outcomes, plus the display labels the subject uses for them.
  Persisted at `_meta/taxonomy.json`; merged by id on each load. The
  curriculum year belongs to the **level**, not to the vault: books are
  bought a level at a time, and one vault holds a 2027 Level III beside a
  2024 Level I. Merge compares years per level, so reloading a level from
  another year's outline is still refused -- that one would map ids across
  years -- and a taxonomy written before the move is migrated on read.
- `textbook/outline.py` — the outline formats. `outline_syllabus.py` reads the subject's
  own outline and is the one module allowed to say the subject's words;
  `outline_generic.py` is how any other subject reaches the same tree. Both
  fail on the first unreadable line with its line number, before anything
  is written. `outline_syllabus.read_volume` also reads an outline back out of the
  subject's own ePub, so the list need not be pasted by hand: the volume's
  `dc:title` carries the year, the level, core-or-pathway, and the topic
  title, each module's "Learning Outcomes" list carries its statements verbatim, and
  the spine carries their order. The reading repeats every statement one heading
  rung down in a box of its own, so only a list at the document's top heading
  level is a module's — without that rule each module is found twice. The one
  thing no book carries is the **topic code**; it is proposed from the title's
  initials and the owner is told to check it, because a code becomes part of
  every filename under it and a note is never renamed. The generator writes
  text, never a taxonomy, so `taxonomy load` stays the only way into a vault
  and the owner reads the outline in between.
- `textbook/load.py` — `taxonomy load`: parse, merge, write the taxonomy, create
  the skeleton unit and outcome notes that do not exist yet, regenerate the
  index. Existing notes are never touched, so a second load is a no-op.
- `textbook/index.py` — renders the catalogue from the taxonomy and note
  frontmatter, as a small tree of generated files rather than one: the root
  `index.md` (levels, topics, counts, a pointer to each shard), a shard per
  level (`index-L3.md`: topic, unit, outcome), and `index-concepts.md`.
  `render_index` returns a mapping of path to text, `write_index` writes
  each and returns the ones that changed, and `stale_index_files` is what
  lint reports on, so a batch of drift costs one fix. The root is read on
  every question and is what the scheme exists to keep small: 608 tokens
  over two levels, against the 28,367 the single file had reached at one.
  A shard whose level has left the taxonomy is deleted by `write_index` --
  a shard is generated, and the never-delete rule governs notes, whose
  filename is their identity.
- `textbook/extract.py` — any supported file to Markdown-shaped text: `#`
  headings, paragraphs, `- ` items, pipe tables (a `| --- |`
  delimiter under the first row, spans laid out on a rectangle, so they
  render), fences. PDFs are written page
  by page behind `<!-- page N -->` markers instead, because their text has
  no headings a parser can trust. Exhibits are lifted out as `Asset`s
  (`<img>`/`<figure>` in HTML and ePub, image links in Markdown, embedded
  images in a PDF) and referenced as `![caption](exhibits/<name>)`; a
  captioned table gets a `Table: <caption>` line above its rows. MathML
  becomes LaTeX through `formulas.py`; formula-looking lines in a PDF text
  layer are kept as unverified LaTeX. `strip_running_furniture` drops a PDF's
  running heads and repeated notices before anything else reads the pages,
  because otherwise they open most pages and a node's summary — what an agent
  reads to decide whether to descend — is the copyright line.
- `textbook/formulas.py` — LaTeX in text and whether it is trusted. MathML to
  LaTeX (TeX annotation first, then pandoc via `pypandoc-binary`, plain text
  marked `<!-- unverified -->` when texmath cannot parse it); the PDF
  formula heuristic; `find()` and `verify()`, which compile uses to mark
  every formula in a note that no verified passage formula matches — unless
  `is_term()` says it names a quantity rather than asserting something about
  one. A note explains a formula by naming its parts in the next sentence
  (`$w^*$`, `$\lambda$`, `$X - M$`, `$\text{GDP}_t$`), and a name is not a
  claim that can be got wrong; on the first five real modules 31 of 57 marks
  were names of that kind, and noise at that ratio is what stops a mark being
  read. A relation makes a claim, and so does structure a name does not have
  (a quotient, a root, a sum over an index), so `\frac{E(R_P)-R_L}{\sigma_P}`
  is checked even with no equals sign in it. The cost is stated in the code:
  `$\sigma$` written for `$\rho$` is not caught. What
  counts as a match is `keys()`: the text with the whitespace out, plus, when
  sympy can read the formula, `structural_key()` — the parse tree, so a note
  restating a formula in its own hand still matches (measured 10/10 against
  whitespace comparison's 3/10 and a pandoc round-trip's 7/10). Both sides are
  keyed the same way and a match on either counts, so the rule can only trust
  more than the old string comparison, never less. Three things it refuses to
  key structurally, each because sympy returns something that is not the
  formula: a named quantity is swapped for one symbol first (`\text{ab}`
  parses as a·b, and a product commutes, so anagrams would key alike), an
  environment is refused outright (`\begin{matrix}` parses as the product of
  its letters), and so is a parse with no symbol left in it (the arithmetic is
  done during the parse, so `3,323,625 × … = 4,079,520` comes back as the word
  False, which every inexact sum in a book shares). On the real Portfolio
  Management volume: 34 of 104 formulas key structurally, one merge, and it is
  a correct one — a redundant pair of brackets. A source formula is keyed
  by `source_keys`, which adds every term inside it and each link of a chain
  (`links`); a note's chain is trusted when each of its links is. Never a
  relation from inside a formula: `V = c/d + e` does not vouch for `V = c/d`.
  On the demo chapter this cleared 26 of 75 marks, every one a term or a link
  the book wrote; the 49 left are values and sums the book gives only in prose,
  and the compiler's own steps.
- `textbook/tree.py` — the document tree: one schema (`DocumentTree`, nodes with
  id, title, one-line summary, page or line range, and a `kind`: section or
  exhibit, the latter with its image `asset` or its table rows), three
  adapters — headings, bookmarks, PageIndex. A bookmark gives a start and
  nothing else, so a node ends the page before the next bookmark at its own
  depth or shallower and is then stretched to cover its own subtree: the
  books start a section on a page the previous section's last subsection
  also starts on, two bookmarks on one page with the deeper first, and
  without the stretch the parent ends a page before a child it holds.
  An exhibit chunks to its image line or its rows, never cut; its parent's
  own text skips it. The
  heading parser is deterministic; the PageIndex adapter converts what
  `pageindex.page_index()` returns and takes the runner as a parameter so
  tests inject a canned result. Chunks are a node's own text cut to a token
  bound, each carrying node id and range. `textbook/tokens.py` counts tokens
  (tiktoken when available, a deterministic estimate otherwise).
- `textbook/ingest.py` — the first half of ingest: hash and skip if seen, copy
  the original and write the extracted text under `raw/<source>/`, the
  exhibit images under `raw/<source>/<doc-id>-exhibits/`, write the tree to
  `_meta/trees/` and the chunks to `_meta/chunks/`, append one manifest line. Everything that can fail runs before the first write.
  Raw is immutable: nothing here edits a file that exists.
- `textbook/model.py` — the model client seam. `TagClient` is a Protocol with two
  adapters, chosen by `textbook tag --via`. `AnthropicTagClient` uses
  `messages.parse` with a per-unit schema whose outcome ids are a closed
  enum, a cached system prefix, and low effort on a mid-tier model (the
  spec's decision for classification); it needs `ANTHROPIC_API_KEY`.
  `AgentTagClient` is the default and goes through the Claude Agent SDK, so
  tagging runs on the owner's subscription instead. It buys that with three
  losses: no closed enum, so `TAG_JSON_INSTRUCTION` asks for a shape and
  `parse_tag_reply` reads it back; no per-call price, so what is metered is
  the token usage the SDK reports; and one CLI subprocess per chunk, so it
  is slower (7.5 seconds a chunk, measured). An id outside the unit is
  passed through either adapter, never dropped — `tag.py` is the gate that
  refuses it and says so. `tag_agent_options` gives the classifier no tools
  at all, and is separate from the call so it can be asserted on without a
  model, as `agent_options` is for compile. `Spend` is the per-run ceiling:
  checked before every call with a worst-case estimate, never after. Prices
  are copied from the Claude API reference at build time and are the only
  place a model id or price is named.
- `textbook/tag.py` — the second half of ingest. Candidates for a chunk are the
  unit's own outcomes; unassigned is allowed and reported, never dropped;
  an answer with an id outside the unit is refused and the chunk marked
  rejected. Tags live in `_meta/tags/<doc>.jsonl` with the chunk text's
  hash, so a rerun on unchanged input sends nothing. The file is flushed
  after **every** chunk, not once at the end: a document of 182 chunks is a
  quarter of an hour of model time, and a worker killed part-way through a
  fan-out should lose the chunk in flight and not the run. `score_tags` is the
  eval: micro precision and recall against hand labels in `evals/`.
- `textbook/prompts/tag.md` — the tagging prompt; labels are filled from the
  taxonomy, so it never names a subject.
- `textbook/compile.py` — the compile stage. For each outcome of a unit it
  gathers every tagged chunk from every ingested document, hands the
  statement, the existing note, the passages with provenance, and the
  existing concept titles to the compiler, and then decides in code whether
  the returned body may land: required scaffold headings are added, links
  to notes that do not exist are dropped and reported, provenance is
  written as `<doc>:<node>` refs in frontmatter, and the whole note must
  pass the contract before it is written. A note carries the hash of its
  inputs, so a rerun on unchanged input sends nothing. The run refills the
  unit note, regenerates the index (now with a one-line summary per note
  taken from the plain-words section), appends to `log.md`, and commits.
  `sources_note` states per note how many sources it has: with one, a
  Discrepancies section is forbidden in those words, because saying it once in
  the standing prompt lost two notes of eight to the gate on the first real
  module. `reverify_unit` re-applies `formulas.verify` to a unit's notes
  against the same passages, calling no model and leaving the frontmatter byte
  for byte (`swap_body`, not `assemble_note`: re-deciding a comment must not
  stamp a reviewed note back to draft). It exists because what counts as an
  unverified formula is a rule that gets amended, and an amendment should not
  cost a recompile.
  The `Compiler` protocol's real adapter, `AgentCompiler` in `model.py`,
  is a Claude Agent SDK loop with read-only tools scoped to the vault, the
  top model at high effort, and a per-note `max_budget_usd`; the run
  ceiling is checked before every note with that budget as the worst case.
- `textbook/prompts/compile.md` — the compile prompt: the note contract in the
  wiki's voice.
- `textbook/write.py` — the write gate: `write_note` parses before it writes, so
  a sixth link, a malformed card, or a link to a note that does not exist
  is refused at write time and never lands on disk. `set_section` and
  `insert_section_before` edit one section of a note and leave the rest
  byte for byte; `render_frontmatter` is the one frontmatter emitter every
  note the tooling writes goes through.
- `textbook/concepts.py` — grep before create. `find_concept` matches a title
  against every concept's filename and aliases ignoring case, spacing, and
  punctuation; `ensure_concept` appends a `Level N` section or a paragraph
  to what it finds and creates a note only when nothing matches. Concept
  notes only ever grow.
- Concepts in compile: the agent cannot write, so it proposes concept
  notes in fenced ```concept blocks after the note; `compile.py` runs each
  through `ensure_concept` (grep before create, appended to when found)
  before the note's links are resolved, so a link to a proposed concept
  resolves and a link spelt "two jars" is rewritten to the note's title.
  New concept notes are capped per run (`max_new_concepts`); proposals over
  the cap are reported, not kept. The note itself then goes through
  `reconcile_outcome` and the write gate, which is how a second source
  becomes a merge pass rather than an overwrite.
- `textbook/merge.py` — what compile calls with a finished draft.
  `reconcile_outcome` keeps the identity fields the taxonomy's, unions
  `sources`, allows a Discrepancies section only when two or more sources
  have been merged (and never blank), keeps existing cards when the draft
  brings none, and drops `reviewed` back to `draft` on any change of body.
  `write_outcome` writes the result through the gate; an unchanged note is
  not rewritten, so a merge rerun on unchanged input changes nothing.
- `textbook/lint.py` also reports, as warnings with their paths, dangling
  wikilinks (a target that is not a note) and orphan concepts (a concept
  no note links to). Tooling cannot leave either behind; the owner can.
- `textbook/cardlist.py` — `cards compile`: every card block in the vault as one
  canonical list, `_build/cards.json`. A block gets its id the first time it
  is seen (`<note stem>-<nn>`), written back into the block — the one case
  where tooling edits a note body — and never recomputed, so an edited
  answer keeps its id and a re-export updates in place. Level, outcome, and
  unit are inherited from the note. A malformed block or a duplicate id
  fails the whole compile with path and line; nothing is written.
- `textbook/apkg.py` — the first adapter over the list: an Anki package, note
  GUID = card id, exactly two note types with fixed model ids (Basic and
  Cloze), one deck per unit under the subject plus one for concepts, `$`
  math rewritten to the delimiters Anki's MathJax renders, exhibits packaged
  as media, and `--images` drawing each side's formulas to a PNG for
  review where MathJax is not rendered (AnkiWeb).
- `textbook/render.py` — formulas to PNG with matplotlib's mathtext, no TeX; a
  fragment it cannot draw is drawn as source text and reported, never dropped.
- `textbook/feed.py` — the quiz-bot feed: `cards.json` plus `media/` with an image
  for every side carrying a formula or an exhibit, the LaTeX kept in the JSON. `inspect_apkg`
  reads the package's own SQLite so tests can check GUIDs and models
  without an Anki install. The JSON list itself is the quiz-bot feed.
- `textbook/log.py` — `log.md`, append-only, one grep-able header per run;
  `textbook log append` is how a session that filed an answer adds its entry.
- `textbook/locking.py` — a lock file, for the two files every worker of a
  fan-out appends to: `raw/manifest.jsonl` and `log.md`. A single small
  append is very likely atomic and "very likely" is not what an audit trail
  is for. O_EXCL, spun on, stolen when older than the timeout so a killed
  worker cannot wedge the build; held for microseconds.
- `textbook/queue.py` — the concept queue, and the serial pass that drains it.
  `compile --defer` writes one JSON file per note (whole file, then rename)
  carrying the concepts it proposed **and the link lines it had to drop for
  them** — compile drops a link whose target does not exist, so deferring a
  concept would otherwise strip the very link that justified it. `textbook
  concepts apply` creates or grows each concept through `ensure_concept`,
  enforces `max_new_concepts` per unit across that unit's queued notes,
  which is what one direct run would have allowed (one cap over the whole
  queue gave a three-topic fan-out the allowance of a single run),
  then puts the links back through `write_note`, where the five-link cap
  still applies: a deferred run may not produce a note a direct run would
  have been refused.
- `textbook/fanout.py` — the scheduler. `plan()` turns the taxonomy into one job
  per learning module, each carrying its three commands, and is pure, so
  the schedule is tested without a model; `run_jobs()` runs them N at a
  time through a thread pool over subprocesses, one log per unit, a failed
  step stopping its own job and no other. The unit of work is the module
  and not the topic, because the topics are lopsided — nineteen modules
  against six — and topic workers would end the run one worker at a time.
  A worker owns a module from ingest to compile rather than the build
  running in phases, because a phase ends at the pace of its slowest
  member. The document id is a content hash and so cannot be planned: the
  tag step carries `@doc`, which the runner fills from the manifest after
  ingest. None of this needs an agent — the judgement is already inside
  `textbook tag` and `textbook compile`, one per chunk and one per note.
- `textbook/navigation.py` — the `## Navigation` footer every outcome note ends
  with: previous and next in catalogue order, one chain per level, the unit
  above, `tag:<id>` for the note's cards, and a Meta Bind inline select
  bound to `status`, the owner's one click to `reviewed`. The control is the
  same line whatever the status, so using it never stales the footer; it
  stales the catalogue, which counts by status. Generated like the catalogue:
  `write_index` writes it, `stale_index_files` reports a drifted one, and it
  sits outside the Links block, so the cap does not see it. Compile strips it
  before the model sees a note and `reconcile_outcome` carries the one on
  disk, so a recompile never loses it. Text under the heading that the footer
  did not write (a card added at the bottom of the note) is moved into Cards,
  never overwritten; a heading swallowed by an unclosed fence is left alone
  rather than footed twice.
- `textbook/cli.py` — argparse. Resist a framework.

**Subject-agnostic by rule.** Note types and directories are `outcome`,
`unit`, `concept`, `query`. The subject's own words for these are supplied by the
taxonomy that a vault loads, and only that subject's outline loader may say
them; `tests/test_boundary.py` greps the package to keep it so. The reason:
the filename is a note's identity and nothing is ever renamed, so the one
refactor this vault cannot do cheaply is renaming a note type.

**Fixtures are invented.** `tests/fixtures/vault` is a made-up unit about
passage planning, written in the implementer's own words, and carries the
taxonomy and index that `tests/fixtures/vault-outline.txt` loads to.
`smoke-outline.txt` is an invented module in the subject's outline format;
`tiny-generic-outline.txt` is another subject entirely. `fixtures/queries-smoke/`
holds the answers Claude Code filed against the compiled smoke wiki;
`test_query_smoke.py` rebuilds that wiki with the fakes, drops them in, and
lints, so the filed citations are checked against the tree they name.
`fixtures/readings/jars-arithmetic.{md,html,epub,pdf}` is a second invented
reading for the smoke module carrying three formulas (MathML in the HTML and
ePub, with one deliberately broken fragment), a chart (`jars-drift.png`,
drawn by `make_exhibit.py`) and a captioned table; `make_epub.py` and
`make_pdf.py jars-arithmetic` build the binaries.
`fixtures/readings/allocating-jars.md` is an invented reading for the smoke
module, `allocating-jars.pdf` is generated from it by `make_pdf.py` (one
section per page) and carries no bookmarks, which is what keeps the PageIndex
path covered now that a bookmarked PDF does not take it, and
`allocating-jars.pageindex.json` is a hand-written result in PageIndex's
output shape that stands in for a live run until one has been recorded.
`jars-volume-1.pdf` and `jars-volume-2.pdf`, from `make_volume_pdf.py`, are
two invented curriculum volumes in the shape `outline from-pdf` reads: a
printed cover line, a bookmark tree of topic to module to section, outcome
blocks separated by nothing but their leading, running heads carrying a
folio, a front-matter pseudo-topic, a glossary and an appendix bookmarked
among the modules, and one topic carried into the second volume with its
module numbers starting over. `fixtures/readings/jar-method-notes.md` is a second
invented reading for the same module, written as if by another publisher
and written to disagree with the first on one outcome (which rebalancing
rule is cheaper) and nowhere else; `evals/tagging-smoke-second.jsonl`
labels it. Nothing from any real curriculum is ever committed as a
fixture; the real outline and readings are loaded into the vault, not into
the tests.

**The model is injected.** Tests never call a model: `tests/test_tag.py`
supplies fakes (a perfect one answering from the labels, one that returns
ids outside the unit, one that assigns nothing), and `tests/test_compile.py`
supplies a compiler that writes a note from the passages' first sentences
and one that returns garbage, which the validator must refuse. The run against the real
client is done by hand and scored with `textbook eval tagging`; `evals/README.md`
has the commands. A prompt change is checked there, not in CI.
`tests/test_merge_pass.py` runs the merge pass end to end with canned
drafts standing in for the compile agent's output: two sources, one note
per outcome, a Discrepancies section only where the fixtures disagree, a
concept named by two notes existing once, a rerun changing nothing.

**Test-first, at the deterministic edges.** Ingest and compile are
non-deterministic, so the tests assert on files: what exists, what validates,
what is unchanged, never on internal calls. `docs/ARCHITECTURE.md` gives the reason for each
rule; several look arbitrary without it.

**A curriculum in PDF reaches the same taxonomy and the same tree, and still
needs no API key.** `outline from-pdf` and the bookmarks tree adapter were
added when one level's books turned out to be PDFs. Three differences from the ePub path, each with its reasoning
beside the code in `outline_syllabus.py`, `tree.py` and `extract.py`:

- **A PDF volume holds several topics**, where an ePub volume holds one, so
  `read_volume_pdf` returns a Volume per topic and `--topic` is keyed by topic
  title rather than by filename. Each volume numbers its own modules from one,
  so a topic carried across two of them is concatenated by `merge_topics` and
  renumbered by order; the outline says so in its header, because that is the
  one thing in the file the book does not vouch for. `textbook split` therefore
  takes several PDFs at once, and takes `--level`, because a code is
  level-scoped and the same one properly means the same subject at two levels.
- **The statements are told apart by their spacing**, not by a list item:
  there is no bullet glyph in a text layer. A gap wider than 1.4 times the
  type size ends a statement; over a real level the gaps take four values and
  only four, 1.25 inside a statement and 1.53 or more between two. Two
  relative rules — the block's own smallest gap, the page's commonest gap —
  were written first and both are wrong, in opposite directions, and the
  comment records which and by how much. The block itself is the run of lines
  sharing a measure, and a line off it is skipped rather than taken as the
  block's end, because a sidebar interleaves with the statements by baseline.
- **`ingest` prefers the book's own bookmarks to PageIndex.** They are the
  publisher's division of the document, they point at pages, and reading them
  costs nothing; PageIndex is kept for a PDF with no bookmarks, which is now
  the only case `--model` is for. `extract` drops the running heads and the
  copyright notice first, finding the head by its folio counting on a page at
  a time rather than by any repeat — a head carries the current section's
  title, so it repeats too rarely to be found by counting.

What it costs is formulas. A PDF carries no MathML, so no formula a note
writes can match a parsed source formula, and every formula in a note compiled
from a PDF keeps its `<!-- unverified -->` mark. The mark still means what it
means — the compiler wrote this and no source confirmed it — but for a
PDF-sourced level it means that about all of them.
