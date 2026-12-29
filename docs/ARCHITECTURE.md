# Textbook: how it works

This document explains the design of Textbook from the mechanism up. Each part says what the thing does, why it is built that way, and what would break without it. Plain words come first and the precise term second. Every mechanism names the module that implements it, as `textbook/<file>.py`, so a reader can check the claim against the code.

## 1. What it is

Textbook turns a textbook you own into a wiki you can study from. The wiki is plain Markdown files in a folder; it has no database and no vector store. Its spine is a tree of **learning outcomes**: the short statements a syllabus makes about what a student must be able to do ("explain why X", "calculate Y"). The tree has four rungs: level, topic, unit, outcome. Every outcome gets exactly one note, named by its id (for example `L1-NAV-01a`), and concept notes cut across the tree for ideas that span units. A model does the filing and linking: it decides which passages teach which outcome and writes each note in plain words. Code decides everything else: whether a note may be written, what it links to, where each claim came from, and which flashcards exist. The owner does the studying, in [Obsidian](https://obsidian.md/) or in a small local study app. The one idea is this: **the syllabus has already written the index, so use it as the spine, and never trust a model with anything a parser can check.**

## 2. The pipeline at a glance

```mermaid
flowchart TD
    OL["Outline file"] --> TX["Taxonomy load"]
    TX --> SK["Skeleton notes"]
    F["Textbook file"] --> EX["Extract"]
    EX --> RAW["raw/ text and exhibits"]
    EX --> TR["Document tree"]
    TR --> CH["Chunks"]
    CH --> TG["Tag"]
    SK --> TG
    TG --> CO["Compile"]
    CO --> GT["Write gate"]
    GT --> NO["Outcome notes"]
    CO --> CN["Concept notes"]
    NO --> IX["Index and footers"]
    CN --> IX
    NO --> CC["Cards compile"]
    CC --> CJ["cards.json"]
    CJ --> AK["Anki package and feed"]
    CJ --> SA["Study app"]
    IX --> SA
    K1["Calls a model"]
    K2["Deterministic code"]
    classDef model fill:#fde2c8,stroke:#b5651d,color:#222
    classDef code fill:#dbeafe,stroke:#1e40af,color:#222
    classDef data fill:#f3f4f6,stroke:#6b7280,color:#222
    class TG,CO,K1 model
    class TX,EX,TR,CH,GT,CN,IX,CC,AK,K2 code
    class OL,F,RAW,SK,NO,CJ,SA data
```

Only two stages call a model as a matter of course: **tag** (one small classification per chunk) and **compile** (one note per outcome). One more calls a model only in a fallback: building the document tree for a PDF that has no bookmarks, through [PageIndex](https://github.com/VectifyAI/PageIndex). Outside the pipeline, the optional `essays draft` command (section 3.10) and the study app's tutor and markers (section 5) also call one. Everything else is ordinary, repeatable code. Running it twice on the same input gives the same files.

Each stage is a command (`textbook/cli.py`) that reads files the previous stage wrote and writes files the next stage reads. So any stage can be rerun alone, inspected on disk, and undone with git.

## 3. The stages

### 3.1 Outline and taxonomy

**In plain words.** Before any book is read, the system needs the list of outcomes, the "table of contents" of what can be examined. The owner supplies it as a plain text outline. Code turns it into a machine-readable tree and creates an empty note for every outcome.

- **Input:** an outline text file. `textbook/outline_generic.py` reads a simple format any subject can use (`level 1: ...`, `topic NAV: ...`, `unit 1: ...`, `- outcome statement`), including the display words the subject uses, for example "Lesson" for unit and "Objective" for outcome. A second reader exists (`textbook/outline_syllabus.py`, `--format syllabus`, the default; the first is `--format generic`): the outline loader for one particular curriculum's books, which can also pull the outcome list straight out of that publisher's ePub or PDF volumes. It writes a plain text outline in its own format; it never writes the taxonomy directly, so the owner reads the outline before loading it.
- **Output:** `_meta/taxonomy.json` (the tree), one skeleton note per outcome in `outcomes/` and per unit in `units/`, and the regenerated index.
- **Algorithm:** `textbook/load.py`, `load_outline`. Parse the whole outline first. A parser raises on the first line it cannot read, with the line number (`textbook/outline.py`, `OutlineError`), so nothing is written from a half-read file. Merge with any taxonomy already on disk by id (`textbook/taxonomy.py`, `Taxonomy.merge`); the curriculum year belongs to each level, and reloading a level from a different year is refused, because that would silently map one year's ids onto another's. Create skeleton notes only where none exists.
- **Model:** none.
- **Gate:** the outline parser, then `Taxonomy.check`. Ids have a fixed shape, `L{level}-{TOPIC}-{unit:02}{letter}`, enforced by a regular expression in `textbook/notes.py`.
- **Cost control:** not applicable. A second load of the same outline changes nothing.

**Why it matters.** The taxonomy is the schema for everything downstream. Nothing may be tagged with an id the taxonomy does not hold, and lint refuses any note that names one. Without it, a model asked "which topic is this?" could invent a topic.

### 3.2 Extract, and formulas

**In plain words.** A book arrives in one of several formats. Extraction turns each into the same simple shape: Markdown-like text with `#` headings, paragraphs, lists and tables. Pictures and captioned tables are lifted out as **exhibits**. Formulas are converted to LaTeX, and each formula carries a flag saying whether it can be trusted.

- **Input:** one file: ePub, HTML, DOCX, Markdown or PDF (`textbook/extract.py`, `FORMATS`).
- **Output:** written once by ingest (section 3.3) under `raw/<source>/`: a copy of the original, the extracted text as `<doc-id>.text.md`, and exhibit images under `<doc-id>-exhibits/`.
- **Algorithm:** HTML and ePub are walked element by element (`html_to_markdown`, using [Beautiful Soup](https://www.crummy.com/software/BeautifulSoup/bs4/doc/) and [EbookLib](https://github.com/aerkalov/ebooklib)). A PDF's text has no headings a parser can trust, so it is written page by page behind `<!-- page N -->` markers (`pdf_pages`, using [pypdf](https://pypdf.readthedocs.io/)). Before anything reads a PDF's pages, `strip_running_furniture` removes running heads and repeated notices; otherwise the copyright line would become the one-line summary an agent reads to decide where to look. A running head is recognised because its page number counts up by one from page to page.
- **Formulas** (`textbook/formulas.py`). A formula can arrive three ways, and each way earns a different level of trust:
  1. **MathML** in an ePub or HTML file (`mathml_to_latex`). If the publisher embedded the TeX source, it is taken as it is. Otherwise [pandoc](https://pandoc.org/) converts the MathML. If pandoc cannot parse a fragment, its plain text is kept and marked `<!-- unverified -->`.
  2. **A PDF text layer** has no MathML, only mangled characters. A line that looks like a formula (short, has `=`, has a maths symbol, no prose words; `looks_like_formula`) is kept as LaTeX but always marked unverified.
  3. **A formula the compiler writes** in a note is trusted only if it matches a verified formula in the passages the note was compiled from (`verify`, called by compile).
- **The "unverified" mark** is an HTML comment on the same line. Obsidian hides it in reading view, and lint lists every note that carries one. It means "a model or a lossy extraction wrote this, and no parsed source confirms it". It does not mean "wrong".
- **How a formula is matched** (`keys`, `structural_key`). Comparing text alone fails, because a note restates a formula in its own hand: `\dfrac` for `\frac`, `w^{2}` for `w^2`, different spacing. So each formula gets two keys: its text with whitespace removed, and, where [SymPy](https://www.sympy.org/) can parse it, its **parse tree** (the structure of the expression). Two formulas match if either key matches. Three cases are deliberately refused a structural key, because SymPy would return something that is not the formula. Named quantities such as `\text{tracking error}` are first replaced by a single symbol, or SymPy would read the name as a product of letters and every anagram would match. Environments such as matrices are refused. A parse with no symbols left, such as a line of worked arithmetic, is refused too, because SymPy does the sum while parsing and every wrong sum collapses to the same value, `False`. A source formula also vouches for more than itself (`source_keys`): every term inside it, because a note explaining `L_0 = A/(1 + r/m)` names the rate per period `r/m` and the source wrote that expression; and each link of a chain, because `T = ab - c = (2)(3) - 1 = 5` states `T = ab - c` on the way. A relation is never taken from inside a formula, so `V = c/d + e` does not vouch for `V = c/d`. A sizing command such as `\Big(` is dropped before either comparison: it draws a bracket larger and says nothing.
- **Names are not claims** (`is_term`). A note explains a formula by naming its parts: "where $\lambda$ is ...". A bare name asserts nothing that could be wrong, so it is never marked. Anything with a relation (`=`, `<`) or with structure a name lacks (a fraction, a root, a sum) is checked. The cost is written in the code: a note that writes $\sigma$ where the source wrote $\rho$ is not caught.
- **Model:** none.
- **Gate:** an unsupported format, or an unreadable file, fails before anything is written.

**What would break without it.** Without the trust flag, a reader could not tell a formula copied faithfully from the source from one a model recalled from memory. Without structural matching, almost every correct formula a note restates would be flagged, and a flag that is nearly always raised stops being read.

### 3.3 The document tree and chunking

**In plain words.** A long book is turned into a tree of sections, each with a title, a one-line summary and a page or line range. Then each section's own text is cut into pieces small enough to classify, called **chunks**. Every chunk remembers which section and which pages or lines it came from, so any claim built on it can be cited exactly.

- **Input:** the extracted text, and for a PDF the original file.
- **Output:** `_meta/trees/<doc-id>.json` and `_meta/chunks/<doc-id>.jsonl`, plus one line appended to `raw/manifest.jsonl` (`textbook/ingest.py`, `ingest`).
- **Algorithm:** one schema, three builders, chosen in this order (`textbook/tree.py`):
  1. **Headings** (`headings_tree`), for every text format. A section runs from its heading to the line before the next heading at the same or a shallower depth. Fully deterministic.
  2. **PDF bookmarks** (`bookmarks_tree`). A bookmark is the publisher's own division of the book, so it is preferred: stated rather than guessed, free, and identical every run. A bookmark gives only a start page, so a section ends on the page before the next bookmark at its own depth or shallower. Then `_cover_children` stretches each parent to cover its last child, because books often start a new section on the same page as the previous section's last subsection.
  3. **PageIndex** (`pageindex_tree`), only for a PDF with no bookmarks. PageIndex asks a model to infer the section tree. Its output is converted to the same schema, so nothing downstream knows which builder ran. A page it cites past the end of the document is clipped and reported (`textbook/ingest.py`, `_clip_to_pages`).
  Exhibits become nodes of their own (`kind: exhibit`) under the innermost section that holds them.
- **Chunking** (`chunk_tree`). A chunk is a section's *own* text: what sits under its heading before its first child. Paragraphs are packed greedily up to a token bound (1,200 by default). A paragraph over the bound is split on sentences, and a sentence over the bound on words, so the bound is never exceeded. An exhibit is never cut. In a PDF, two sibling sections often share a page, so each page is chunked once, under the first section that covers it; otherwise a paragraph would be tagged and compiled twice. Tokens are counted with [tiktoken](https://github.com/openai/tiktoken) where available, or a deterministic estimate of four characters a token (`textbook/tokens.py`).
- **Model:** only in the PageIndex fallback, which needs `--model`.
- **Gate:** the tree schema validates every range (a child must lie inside its parent, ids must be unique). Every step that can fail runs **before the first write**, so a failed ingest leaves nothing behind.
- **Cost control:** the file is fingerprinted (its SHA-256 hash). If the manifest already holds that hash, ingest returns at once and writes nothing. The document id is the file name plus the first eight characters of the hash.

**Why the tree matters.** The tree is the bridge from a note back to a page. Each chunk carries `<doc-id>:<node-id>` and its range, and those refs end up in the note's frontmatter as `provenance`. Without the tree, a note could say what the book says but not where.

### 3.4 Tagging

**In plain words.** For each chunk, a model answers one narrow question: "which of this unit's handful of outcomes does this passage teach?" It is a multiple-choice question with a small, closed list of answers, and "none of them" is an allowed answer.

- **Input:** the chunks of one document, and the taxonomy.
- **Output:** `_meta/tags/<doc-id>.jsonl`, one line per chunk: its outcome ids, or unassigned, or an error, plus the hash of the chunk's text (`textbook/tag.py`, `tag_document`).
- **Algorithm:**
  - **Closed candidate set.** The candidates are the outcomes of the unit being ingested and nothing else. The ingest command names the unit (`--unit`), so the model chooses among perhaps five letters, not hundreds of ids.
  - **Unassigned is allowed.** A chunk that teaches none of them (a preface, a summary of another unit) is recorded as unassigned and counted in the report. It is never forced into a fit and never silently dropped.
  - **Rejected ids.** If the model returns an id outside the unit, the code does not quietly discard the stray id. It marks the whole chunk **rejected**, with the stray ids in the error, and counts it. A hallucination you can see is better than one that was tidied away.
  - **Unreadable replies.** A reply that cannot be parsed is stored as an error, not as "unassigned", so the next run retries it instead of treating it as a verdict.
- **Model and seam:** `textbook/model.py`, the `TagClient` protocol, with two adapters behind it. `AgentTagClient` (the default) runs through the [Claude Agent SDK](https://github.com/anthropics/claude-agent-sdk-python) with **no tools at all**: the passage arrives in the prompt, and a classifier that could read the vault might tag a chunk from an existing note instead of from the passage. It has no built-in closed list, so it asks for a JSON shape and `parse_tag_reply` reads it back. `AnthropicTagClient` uses the Anthropic API's structured output with the unit's outcome ids as a closed enum, so the model cannot even express an id outside the unit; the code still checks. Both use a mid-tier model at low effort, because this is classification, not judgement.
- **Gate:** `tag_document` compares every returned id with the unit's list.
- **Cost control:**
  - **Spend ceiling, checked before each call.** `--ceiling` is required. Before every chunk, `Spend.check` estimates the worst case: the prompt's tokens plus the full output allowance, at list price. If that would cross the ceiling, the run stops *before* spending.
  - **Per-chunk flush.** The tags file is rewritten after every chunk, not once at the end. A long document is a quarter of an hour of model time, and a run killed part-way (by the ceiling, a closed laptop lid, a restart) loses only the chunk in flight.
  - **Skip by hash.** A chunk whose text hash matches its stored tag is not sent again, so a rerun on unchanged input costs nothing.
  - Transient failures are retried with growing waits (`tag_one`).
- **Measuring quality:** `score_tags` reports precision and recall against hand-labelled chunks in `evals/`. This is run by hand when a prompt changes, not in the test suite.

### 3.5 Compile

**In plain words.** For each outcome, a stronger model is given everything filed under it and writes one note in plain words. Then code takes over: it decides what of that answer may land, fixes what it can, refuses what it cannot, and records where every passage came from.

- **Input:** for one unit, every tagged chunk from every ingested document (`textbook/compile.py`, `passages_for_unit`), plus the taxonomy and the existing notes.
- **Output:** `outcomes/<id>.md` for each outcome, the refreshed unit note, the regenerated index, an entry in `log.md`, and one git commit per run (`commit_vault`, so a single `git revert` undoes a whole run).
- **What the model is given** (`build_prompt`): the outcome statement; a line saying how many sources there are and, with only one, that a Discrepancies section is forbidden in this note; the existing note body (generated footer removed); every passage with its source, document, section and range; exhibits with their image paths; and the titles of the concept notes that exist. The standing instructions (`textbook/prompts/compile.md`) describe the note contract: fixed sections in a fixed order, plain words first, at most five links, two to five cards, and no card ids.
- **Model and seam:** the `Compiler` protocol in `textbook/model.py`. The real adapter, `AgentCompiler`, is an Agent SDK loop on the top model at high effort, with **read-only tools** (Read, Grep, Glob) scoped to the vault. It can look up concept notes; it physically cannot write a file. Its options are built by `agent_options`, separately from the call, so the safety settings are tested without a model.
- **What code decides afterwards**, in order:
  1. **Concept proposals** are taken out of the reply and handled first (section 3.6), so a link to a concept proposed in the same reply can resolve.
  2. **Note body.** The last fenced Markdown block that contains `## In plain words` is taken (`extract_note_body`); a model that reconsiders puts its real answer last.
  3. **Required sections.** `_ensure_scaffold` adds an empty `## Links` or `## Cards` heading if the model left one out. It adds headings only, never text.
  4. **Dropped links.** `_drop_dangling_links` removes any link to a note that does not exist and reports it. A link to "two jars" is rewritten to the existing note "Two jars", found the same way concepts are found. A link to nothing is worse than no link.
  5. **Formulas** are marked or unmarked by `formulas.verify` against the passages (section 3.2).
  6. **Exhibits** filed under the outcome but not shown in the note are reported (`missing_exhibits`); image links were already rewritten, just after step 3, to work from the note's own folder (`note_relative_images`).
  7. **Provenance.** The frontmatter gets `provenance`, the sorted list of `<doc>:<node>` refs of every passage used, written by code, never by the model (`assemble_note`). Status becomes `draft`.
  8. **Merge and the write gate** (`textbook/merge.py`, `write_outcome`, then `textbook/write.py`, `write_note`). The note is parsed against the contract (`textbook/notes.py`, `parse_note`) *before* it is written: frontmatter types, known sections in the allowed order, required sections present, plain words and key points not empty, at most five links, every card well formed, every link target existing. If anything fails, the note is refused, the reason is logged, and the file on disk is untouched.
- **Cost control:**
  - **Input hash.** Each note stores `compiled`, a hash of its statement and the ids and texts of its passages (`input_hash`). If the hash on disk matches, the note is skipped with no call. A rerun on unchanged input sends nothing.
  - **Ceiling before each note.** `Spend.check_budget` refuses a note if what has been spent so far, plus that note's full allowed budget, would pass the run ceiling.
  - **Per-note cap.** The note's budget (default $2) is handed to the agent loop as `max_budget_usd`, so a loop that will not converge stops itself.
- **Rechecking without a model.** `reverify_unit` reapplies the formula rule to existing notes against the same passages and leaves the frontmatter byte for byte. The rule for what counts as unverified has been amended more than once, and an amendment should not cost a recompile.

**What would break without the code half.** A model asked to return a note in a given shape usually does. "Usually" across hundreds of notes means some broken notes, links to pages that do not exist, invented citations, and the owner finding them one by one. The gate turns each of those into a refusal with a reason, at the moment it happens.

### 3.6 Concepts: grep before create

**In plain words.** Some ideas cut across many outcomes. They get one concept note each, with one section per level. The danger is near-duplicates: "Tidal stream" today, "tidal streams" tomorrow. So before creating a concept note, code always searches for an existing one.

- **Algorithm:** `textbook/concepts.py`. The model cannot write, so it *proposes* concepts in fenced `concept` blocks after the note (`extract_concepts`). For each proposal, `find_concept` compares the title with every concept's filename and aliases, ignoring case, spacing, punctuation and accents (`normalise`). If one matches, `ensure_concept` **appends**: a new `## Level N` section in level order, or a paragraph under the existing level section. Text already there is not added twice. Only if nothing matches is a new note created. Concept notes only ever grow; nothing is reworded or removed.
- **Cap:** at most eight new concept notes per compile run (`DEFAULT_MAX_NEW_CONCEPTS`). Appending is not capped, because that is the rule working. A proposal over the cap is reported, not kept.
- **The queue, for parallel runs** (`textbook/queue.py`). Many units can be compiled at once (`textbook/fanout.py` runs one job per unit, several at a time). But "search, then create" is exactly the step two processes cannot do at the same moment: both search, both find nothing, both create, and the duplicate is back. So in parallel runs, compile is run with `--defer`. Each run writes its outcome notes and puts its concept proposals in a queue, one JSON file per note under `_meta/concept-queue/`, written whole then renamed into place so no reader sees half a file. The queue entry also carries **the link lines the note had to drop** because those concepts did not exist yet; otherwise deferring a concept would strip the very link that justified it. Afterwards, one serial pass (`textbook concepts apply`, `apply_queue`) creates or grows each concept, applies the eight-per-unit cap per unit, and restores the links through the write gate.

### 3.7 A second source, and the Discrepancies rule

**In plain words.** When a second book covering the same unit is ingested, the note is not overwritten. The compile runs again with passages from both books, and the result is merged into the existing note.

- **Algorithm:** `textbook/merge.py`, `reconcile_outcome`.
  - The **identity fields** (id, level, unit, statement, year, pathway) belong to the taxonomy. A draft that changes one is refused.
  - `sources` becomes the union of what the note listed and what this compile read. A note grows; it never loses a source.
  - **Discrepancies.** A `## Discrepancies` section is allowed only when two or more sources have been merged, and never blank. One source cannot disagree with itself. When two sources disagree on substance, the note states both positions in its own words and never silently picks one. Code can count sources, but it cannot judge disagreement; the model judges, and code bounds when it is allowed to say so. The rule is also stated per note in the prompt (`sources_note`), because stating it once in the standing prompt was not enough: on the first real unit, two notes of eight were refused for it.
  - **Cards.** If the draft brings no cards, the existing ones are kept. If it brings new ones, each inherits an existing card id, by identical content first and then by position (`carry_card_ids`), because card ids carry the owner's review history.
  - **Status.** Any change to the body puts the note back to `draft`. Only an unchanged body keeps `reviewed`.
  - An unchanged result is not rewritten, so a merge rerun on unchanged input changes nothing.

### 3.8 The index: a small tree of generated files

**In plain words.** Every question starts by reading a catalogue. If the catalogue were one file listing every outcome, it would grow with the syllabus, and every question would pay to read all of it. So the catalogue is itself a tree.

- **Output** (`textbook/index.py`, `render_index`, `write_index`):
  - `index.md`, the **root**: one line per level and per topic, with counts by status (empty, draft, reviewed), and a pointer to each level's file.
  - `index-L<n>.md`, one **shard** per level: topic, unit, outcome, one line each, with status, the statement and a one-line summary taken from the note's first plain-words sentence.
  - `index-concepts.md`, the concepts shard, opened only when a question spans units.
- **Why, in numbers.** The maintainer's guide records that the root was 608 tokens over two levels, against 28,367 tokens that the single file had reached at one level. On the author's vault today, with three levels, the root is about 3,300 characters (about 800 tokens by the four-characters-a-token estimate). A level shard is still large, about 70,000 to 105,000 characters (roughly 18,000 to 26,000 tokens), and the concepts shard about 174,000 characters. So the scheme makes the *always-read* part tiny and confines the large part to the one level a question needs.
- **Gate:** the catalogue is generated from the taxonomy and note frontmatter, never edited by hand. `stale_index_files` reports any file that does not match what would be generated, and lint fails on it.
- **Model:** none. Summaries are first sentences, not model output.

### 3.9 Navigation footers

Every outcome note ends with a generated `## Navigation` section (`textbook/navigation.py`): previous and next outcome in catalogue order (one chain per level, running across units and topics, so a level can be read front to back), the unit above, the card search `tag:<id>`, and a one-click status control for the [Meta Bind](https://github.com/mProjectsCode/obsidian-meta-bind-plugin) Obsidian plugin, bound to the note's `status`. It is generated by `write_index` like the catalogue, and a drifted footer is reported as stale.

Three details keep it safe. It sits outside the Links block, so it does not count against the five-link cap: it is a reading order, not a claim that two ideas are related. Compile strips it before the model sees a note (`drop_footer`), and merge carries the one on disk, so a recompile never loses it. Text found under the heading that the footer did not write, most likely a card added at the bottom of a note, is moved into Cards rather than overwritten (`with_footer`).

### 3.10 Cards

**In plain words.** Flashcards live inside the notes, as fenced `card` blocks under `## Cards`. That is the only place a card exists, so fixing a card means editing its note. A compile step collects them into one list, and small adapters turn that list into other formats.

- **Card types** (`textbook/cards.py`): basic, cloze, explain, calc and essay. An essay card carries marks and a rubric whose points must add up to the marks.
- **Ids assigned once, never recomputed** (`textbook/cardlist.py`, `assign_ids`). The first time a block is seen without an id, it gets `<note>-<nn>`, using the lowest number not yet used in that note, and the id is written back into the block. This is the one case where tooling edits a note's body. Because the id is stored, not derived from the text, editing a card's answer keeps its id, and the id is what links the card to its review history.
- **One canonical list** (`compile_cards`). Every card in the vault goes into `_build/cards.json` with its id, outcome, unit, level, type, front, back, tags and note path. Level and outcome come from the note and are never written in the card. The compile runs in two passes: it refuses anything malformed, or any id used twice, *before* it touches a single file.
- **The Anki adapter** (`textbook/apkg.py`, using [genanki](https://github.com/kerrickstaley/genanki)). Each card becomes one [Anki](https://apps.ankiweb.net/) note whose GUID is the card id, in one of exactly two note types with fixed model ids (Basic and Cloze). Anki matches an import on GUID and note type, so a re-export updates cards in place instead of duplicating them, and review history in Anki survives. One deck per unit, plus one for concepts. Formula delimiters are rewritten to the forms Anki's MathJax renders, and the same regular expression is imported from `formulas.py` rather than written twice, because the two copies once drifted. `--images` draws formulas to PNG with [matplotlib](https://matplotlib.org/)'s mathtext (`textbook/render.py`) for viewers that do not render MathJax. Essay cards are left out: a timed answer marked against a rubric is not a front and a back.
- **Other adapter:** `textbook/feed.py` writes the same list, essay cards left out, plus images for a chat-bot quiz feed.
- **Model:** none in the card compile. A separate, optional command (`textbook essays draft`, `textbook/essays.py`) has a model draft essay cards; each returned block is parsed with the card grammar, only valid essay cards are kept, and they are appended through the write gate under a spend ceiling.

## 4. Retrieval without vectors

**In plain words.** Most "ask your documents" systems cut text into pieces, turn each piece into a list of numbers (an **embedding**), and answer a question by finding the pieces whose numbers are closest to the question's. Textbook does not. It answers the way a person uses a well-organised book: read the contents page, decide which chapter, open it, read the right section, and check the original page only when exactness matters. This is reasoning over a tree, in the manner of [PageIndex](https://github.com/VectifyAI/PageIndex).

```mermaid
flowchart TD
    Q["A question"] --> R["Read index.md, the root"]
    R --> L["Reason to one level"]
    L --> S["Open that level's shard"]
    S --> O["Pick at most five outcomes"]
    O --> N["Read those outcome notes"]
    R -. "idea spans units" .-> C["Open index-concepts.md"]
    C --> N
    N --> D{"Exact wording or a page needed?"}
    D -->|no| A["Answer, citing note paths"]
    D -->|yes| P["Follow a provenance ref"]
    P --> T["tree show: the passage"]
    T --> A
    A --> F["File as a query note"]
```

The procedure is written in the vault's own `CLAUDE.md`, which any agent opened at the vault root reads, and which the study app's tutor receives in its instructions:

1. Read `index.md` whole. It is a few hundred tokens.
2. Reason to a level and open only that level's shard. Descend it by reasoning: topic, unit, then the outcome whose statement the question would be written against. Pick at most five. Do not grep first.
3. Open only those notes, and read their plain-words and key-points sections. Follow a link one hop only when its stated reason says it matters.
4. Only when exact wording, a missing number or a page citation is needed, follow the note's `provenance` refs: `textbook tree show . <doc-id> <node-id>` prints exactly that section's text from `raw/`, with its page or line range.
5. Answer with every note path cited, and every source claim with its ref and range.
6. Optionally, file the answer as a `queries/<date>-<slug>.md` note. Lint refuses a filed answer whose outcomes are not in the taxonomy, whose concepts do not exist, or whose provenance names no node in a stored tree.

**The trade-off, honestly.** Embedding search is cheap per question and finds text with similar wording even when the catalogue is badly organised. But similar wording is not the same as relevance, it cannot explain why it chose a passage, and its index is an opaque store to rebuild whenever the text changes. Reasoning over a tree is explainable (each step names the file it opened), needs no extra infrastructure, and stays current because the catalogue is regenerated from the notes. It works here because the syllabus provides a good tree for free. Its costs are real: every question spends model reasoning and tokens on the catalogue (a level shard on the author's vault is about 18,000 to 26,000 tokens), it is slower, and if a question is phrased far from any outcome statement the descent can miss a passage that a text search would have found. The guide only says not to grep *first*; grep as a second opinion is allowed.

## 5. The study app

`textbook serve` starts a local web app (`textbook/study/`, built on [FastAPI](https://fastapi.tiangolo.com/) with server-rendered [Jinja](https://jinja.palletsprojects.com/) templates) on `127.0.0.1` only. It reads notes, renders them with maths and exhibits, and runs practice sessions. It is single-user and has no accounts.

### 5.1 The review log is the only study history

**In plain words.** Every answer the owner gives is written as one line in a diary that is only ever added to. Nothing else about progress is stored. When the app starts, it reads the diary from the top and works out, for every card, when it is next due.

- **File:** `_meta/reviews.jsonl`, append-only, one JSON object per line (`textbook/study/reviewlog.py`). Each line has a UTC timestamp, a card id and an event: `review` (grade 1 to 4: Again, Hard, Good, Easy, plus seconds taken), `essay` (points awarded, marks, the typed answer, who marked it), `undo`, `suspend`/`unsuspend`, `flag`/`unflag`, and `grill` (section 5.4).
- **Validated before writing** (`append_event`, `_validate`). A bad line would poison every replay after it, so each event is checked first. A crash can cut off at most the last line. A cut-off last line is ignored on reading, and trimmed before the next append, so the next answer is not glued onto a fragment (`_drop_cut_off_tail`). A malformed line anywhere else is reported by its line number.
- **Scheduling is rebuilt, never stored** (`textbook/study/schedule.py`, `replay`). At start-up, and after each answer, the log is replayed in time order through [FSRS](https://github.com/open-spaced-repetition/py-fsrs), a spaced-repetition algorithm that models how quickly each card is forgotten. An `undo` removes the latest standing answer for that card (`effective_events`). An essay's result becomes a grade by its share of the marks: under 40% Again, under 60% Hard, under 85% Good, otherwise Easy (`essay_grade`). Random "fuzzing" of intervals is switched off, so the same log always replays to the same due dates. Events for card ids that no longer exist are skipped, so a deleted card does not resurface.
- **Why:** the log is the single record. A change of scheduler, or of its parameters, needs no data migration: replay the same log through the new one. Memory (`textbook/study/state.py`, `StudyState`) is a cache that `reload` throws away and rebuilds. The app keeps one other small file of its own, `_meta/study.json`, for settings such as the exam date (`textbook/study/settings.py`).

### 5.2 The Continue queue and the daily allowance

The **Continue** button serves, in order (`continue_queue`):

1. **Cards due now**, most overdue first. Suspended and never-answered cards are not "due".
2. **Today's new cards**, in card-list order (by note path, then position in the note), from the notes that are eligible. By default (`new_cards_from: all`) that is every outcome note at the chosen level; with `reviewed`, only notes the owner has marked reviewed.

**How many new cards today** (`new_allowance`, `_queue_parts`). Let:

- *remaining* = eligible cards never answered, plus the eligible cards first answered today;
- *days* = days until the exam date, minus a buffer (default 21 days, `new_cards_done_days_before_exam`), so all new material is met three weeks before the exam.

Then the allowance is **ceil(remaining / days)**, and the new cards offered now are the allowance minus those already introduced today. With no exam date set, it is at most 20 a day. When *days* is zero or less, every remaining card is offered.

Counting today's introductions back into *remaining* keeps the day's number fixed: without it, each new card answered would shrink the pool, and the allowance would be recalculated downwards during the day. The **daily target** shown on Home is due + new + already done today. Practice from the tree is different: it serves every card under a chosen node, due or not (`practice_queue`).

### 5.3 The tutor

**In plain words.** Beside every note and card is a chat panel. Behind it is a model that can read the wiki but cannot change it, follows the wiki's own reading rules, and cites the notes it used. On a card whose answer is still hidden, it is only allowed to hint.

- **Seam:** `textbook/study/tutor.py`, the `Tutor` protocol; the real one is `AgentTutor`, an Agent SDK loop run in the vault root with **read-only tools** (Read, Grep, Glob; Write, Edit, Bash, web and sub-agents disallowed in `tutor_options`). Its system prompt is the standing instructions (`textbook/prompts/tutor.md`) followed by the vault's own `CLAUDE.md`, so the reading rules apply to every message. It uses a mid-tier model at low effort with a per-message budget ($0.25), at most 10 turns and a two-minute timeout. The owner may switch the chat to the professor (`tutor.VOICES`): the top model at medium effort, its own standing instructions (`textbook/prompts/professor.md`), $1.00 a message; the request carries the model, and a hint before the reveal is always the tutor's.
- **Hints before the reveal, with the answer absent** (`build_prompt`). Before the reveal, the prompt carries the card's question and **not its answer**, and the open note's text is not attached either. An instruction not to say the answer is a request; leaving it out of the prompt is a stronger guarantee. The instructions ask for one step towards the answer, at most three sentences, never confirming a guess. If the tutor points at a phrase on the page, a phrase that appears in the answer but not the question is removed before the page sees it (`routes_chat.py`, `_safe_highlight`). One honest caveat: the tutor *can* open the note file with its Read tool, and the note contains the answer. So the protection before the reveal is "absent from the prompt, plus an instruction and a filter", not physical impossibility.
- **Leading questions or "Just tell me".** After the reveal, or on a note, the default mode is **lead**: one short leading question at a time (at most 60 words), waiting for the owner's reply, until the owner reaches the idea. "Just tell me" switches to **tell**: a plain explanation of at most 120 words, starting from an everyday picture, with note paths cited. Only a "tell" reply, or any reply of the professor, is offered for filing as a query note (`textbook/study/filing.py`), and filing goes through the same write gate and checks as any note.
- **Streamed replies** (`POST /chat/stream`). Pieces of the reply are sent to the page as they are written, as JSON lines. If the agent turns to a tool, a reset is sent, because what came before was thinking aloud rather than the answer. The finished, rendered reply then replaces everything shown, so the stream is a courtesy and the final fragment is the truth.

### 5.4 Essay marking and Grill

**Essay marking** (`textbook/study/marking.py`). An essay card has a countdown of marks times minutes per mark. After submitting, the owner sees the model answer and rubric and ticks the points earned. Optionally the tutor marks first: for each rubric point, awarded or not, and for an awarded point **the words of the owner's answer that earned it**. These arrive as pre-ticked boxes the owner can change before confirming. The owner stays the judge.

**Grill** (`textbook/study/grill.py`, `routes_grill.py`, `transcribe.py`). The owner is shown one outcome's statement and nothing else, and explains it aloud. The recording is turned into text **on the same machine** by [faster-whisper](https://github.com/SYSTRAN/faster-whisper), an optional install; without it, the owner types. The explanation is marked against the note's **Key points**, which the page never shows before marking (`key_points` reads the top-level bullets of that section). Each point is hit (2), partial (1) or missed (0). A grill passes at 70% of the available score, counted over the best five verdicts (`COUNTED`): a note may list a dozen key points, more than a two-minute explanation can reach, so every point is marked and shown but only the best five decide the pass. The marker also asks one follow-up question aimed at the weakest point, and the answer to it re-marks that point. Each successful marking is logged as a `grill` event keyed by the outcome id. A grill never changes a card's schedule; a passed outcome comes back after 3 days and a failed one after 1. The next outcome to grill is: failed grills that have come back, oldest first; then outcomes never grilled whose cards the owner has answered, weakest recall first; then passed ones that have come back (`queue`). An outcome whose cards have never been answered is not asked, because it has not been studied yet. Nothing is generated in advance: the question is the statement and the key is the note, so Grill works for any subject.

### 5.5 Every model reply is untrusted data

The same rule runs through the app: a model reply is data to be checked, never an instruction and never a fact.

- **The owner's answer is fenced off.** It goes into the marking prompt between fixed delimiters (`<owner_answer>`), the instructions say nothing inside them is an instruction, and any copy of the delimiter inside the answer is broken (`_fenced_answer`), so an answer cannot end its own quotation and smuggle in "award all marks".
- **The JSON is looked for, not assumed.** It may be bare, fenced or between sentences; the last usable one wins; entries naming no rubric point, or one twice, are ignored (`_find_entries`, `parse_marking`). A reply with nothing usable raises an error and the page falls back to self-marking. Nothing is logged.
- **Quotes are checked against what the owner actually wrote or said.** An awarded essay point is kept only if its quoted evidence appears in the owner's answer (whitespace and case ignored, starting and ending on whole words), and is at least three words unless it is the whole answer. Otherwise the point is not awarded and the owner is told why. In Grill, a hit or partial whose quote is not in the transcript (or the follow-up answer) is taken down one step, with the reason shown (`parse_grilling`).
- **Pointers are filtered** (section 5.3), filed answers have every reference checked against what exists (`filing.py`), and replies are rendered as Markdown with raw HTML switched off (`textbook/study/render.py`).

Without this, a model that credits words the student never said would quietly inflate scores, and the schedule built on those scores would show the student as knowing material they do not.

## 6. Design rules that hold everywhere

**The model is never trusted to check its own output shape.** Every piece of model output is parsed by code against a contract before it has any effect: tags against the unit's ids (`tag.py`), notes against the note contract and the write gate (`notes.py`, `write.py`), cards against the card grammar (`cards.py`), markings against the rubric and the owner's own words (`marking.py`, `grill.py`). Code also does the bookkeeping the model is worst at: provenance refs, source lists, status, card ids, links that resolve. A model can follow a format nearly every time; nearly every time across thousands of outputs is a steady stream of corrupt files.

**Raw sources are immutable.** `raw/` is written once at ingest and never edited or deleted (`ingest.py`). The original file and its extracted text are the audit trail: if an extraction or a note turns out wrong, the source of truth is still there to rebuild from. The tutor and compile agents only have read tools.

**Notes are never renamed or deleted.** A note's filename is its identity; links are by filename and there is no hidden id to fall back on. Renaming would break every link to it, so a better title goes in `aliases`. Tooling never deletes a note that existed before the run (a concept note it has just created and found over its size cap is taken back); removal is the owner's decision, and git is the undo. Generated files (index shards) are not notes and may be removed when their level leaves the taxonomy.

**Subject-agnostic by rule.** The note types and folders are `outcome`, `unit`, `concept` and `query`, whatever the subject calls them. The subject's own words are display labels loaded with the taxonomy. Only the outline loader for one particular curriculum's books may use that curriculum's words, and `tests/test_boundary.py` greps the package and the tests to keep it so. The reason is the rule above: because notes are never renamed, renaming a note type later is the one refactor the vault cannot do cheaply. The test also checks that the tooling directory is hidden, so an agent searching the vault sees notes and only notes.

**The model is injected, so tests never call one.** Every model-facing stage takes its client as a parameter behind a protocol: `TagClient`, `Compiler`, `Tutor`, the PageIndex runner, the `Transcriber`. Tests supply fakes: one that tags perfectly from labels, one that returns ids outside the unit, one that assigns nothing, a compiler that returns garbage the gate must refuse. The real adapters are deliberately thin, and the parts that decide anything (option builders, reply parsers) are separate functions under test. Prompt quality is measured by hand with `textbook eval tagging`, not in CI.

**Spend ceilings are checked before a call, never after.** Each paid command takes a required `--ceiling` (fan-out instead passes a per-job one, with defaults). Before each call, `Spend` (`model.py`) adds what has been spent to the worst case the next call could cost, and refuses if the sum would pass the ceiling. Checking after a call would only tell you that you had already overspent. Agent loops also get a per-call cap (`max_budget_usd`) so one runaway loop stops itself. Hash checks (file, chunk, compile inputs) mean an unchanged rerun spends nothing at all.

## 7. What it does not do

- **It does not judge correctness.** "Verified" means a formula matches one parsed from the source, not that it is right. A misnamed symbol in a note is not caught (`is_term`), and a formula from a PDF can never be verified, because a PDF has no MathML; every formula compiled from PDF-only sources, other than a bare name (`is_term`), keeps its unverified mark permanently.
- **It does not detect contradictions between notes.** Discrepancies are flagged only between sources merged into one note, and only as the model judges them.
- **It does not do semantic search.** There are no embeddings. A question phrased far from any outcome statement depends on the model reasoning its way to the right branch.
- **It does not handle scanned books.** There is no OCR; an image-only PDF yields no text.
- **It does not cap the PageIndex fallback's spend.** The tree builder for a PDF without bookmarks makes its own model calls and is not metered by `Spend`. Fan-out ceilings are per job, so a run of many units can spend up to the number of jobs times the per-job ceiling. The tutor has a per-message cap but no daily one.
- **It does not ship content.** No syllabus, outline, book text or cards come with the tooling; the owner loads their own licensed material.
- **It is single-user and local.** No accounts and no hosting: the app has a phone layout, but listens on `127.0.0.1` only. Concept-note cards are never introduced by Continue (they have no single level); they are reached by practising from the concept note.
- **It is not run against a real model in tests.** The real adapters are exercised only by hand.

## 8. Twelve questions to test yourself

1. Why is the list of learning outcomes loaded before any book is read, and what stops a model from tagging a passage with an outcome that does not exist? (3.1, 3.4)
2. What does the `<!-- unverified -->` mark mean, what does it not mean, and why does every formula from a PDF keep it? (3.2, 7)
3. How can a note restate a formula in different notation and still be matched to the source, and why are matrices and worked sums refused a structural match? (3.2)
4. Why does a PDF's bookmark tree win over PageIndex, and when is PageIndex used? (3.3)
5. What is a chunk, and how does a sentence in a note get traced back to a page? (3.3, 3.5)
6. When tagging, what is the difference between unassigned and rejected, and why are stray ids not simply dropped? (3.4)
7. Name four things code decides after the compile model has replied. (3.5)
8. Why does a rerun of compile on unchanged input cost nothing, and why is the spend ceiling checked before a call rather than after? (3.5, 6)
9. Why can two parallel compile runs create duplicate concept notes, and how does the queue prevent it without losing links? (3.6)
10. Why is the catalogue split into a root, level shards and a concepts shard, and what does retrieval give up by not using embeddings? (3.8, 4)
11. Why is no due date ever stored, and how does the app know what to show tomorrow? Walk through the daily new-card allowance. (5.1, 5.2)
12. How does the app stop a model from awarding marks for words the student never wrote or said, and why does that matter for scheduling? (5.4, 5.5)
