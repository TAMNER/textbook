# Demo vault: one chapter, built end to end

`vault/` is what Textbook produces from one real chapter: 7 learning-objective
notes, 10 concept notes and 35 flashcards, built from chapter 16, "Loan
Analysis", of *Financial Management for Small Businesses: Financial Statements
& Present Value Models* (1st OER edition) by Lindon J. Robison, Steven D.
Hanson and J. Roy Black, Michigan State University Libraries, 2020. The book is
licensed CC BY 4.0; see [LICENSE](LICENSE) for the attribution.

Open it without a model or an API key:

```bash
textbook serve demo/vault
```

Asking the tutor, marking an essay and Grill do need a model; reading notes
and practising cards do not. Practising writes your review log to
`vault/_meta/reviews.jsonl` and settings to `vault/_meta/study.json`; both,
and `vault/_build/`, are gitignored, so trying the demo leaves the tree clean.

## How it was built

`outline.txt` is the hand-written step. The chapter opens with seven learning
objectives for the chapter as a whole; the units are its six sections, and
placing each objective under the section that teaches it was the outline's
choice, not the book's.

The chapter's web page was saved once and split into one HTML file per
section (the introduction goes with the first section, and the "Supplemental
Materials" on refinancing with the fifth; the summary and the end-of-chapter
questions were left out). The book's equations are images whose alt text is
their LaTeX, so each was replaced before ingest by a MathML element carrying
that LaTeX as a TeX annotation, which is how Textbook reads formulas from
HTML. No image from the book is in the vault. Then:

```bash
textbook init vault
textbook taxonomy load vault outline.txt --format generic
textbook ingest vault loan-16-1.html --unit L1-LOAN-01 --source msu   # and 16-2 to 16-6
textbook tag vault <doc-id> --ceiling 1.00                            # once per section
textbook compile vault --unit L1-LOAN-01 --ceiling 5.00               # once per section
textbook reverify vault --unit L1-LOAN-01                             # once per section, no model
textbook cards compile vault
textbook lint vault
```

Nothing in `vault/` was edited by hand afterwards. The build cost 2.74 US
dollars of model usage: 0.35 to tag 21 passages and 2.39 to write 7 notes.
`reverify` calls no model: it was run after the formula check learnt that a
term or a chained step of a source formula counts as the source's own (75
marks before it, 49 after).

What it shows honestly:

- **One tagging answer could not be read.** The model's reply for the passage
  holding the elasticity table was not in the shape asked for, so the passage
  was marked rejected rather than guessed at. Tagging that section again with
  `--retag` filed it (0.01 dollars of the 0.35).
- **One passage is unassigned.** The tagger judged the worked example of
  Excel's `PPMT` function not to be about building an amortization table, and
  said so, rather than forcing it under the only objective it could choose.
- **49 formulas are marked unverified, in every note.** Most are values and
  small sums the book states only in running prose, such as $m = 12$ or
  $.12/4 = 3\%$, which no source formula can confirm; the rest are steps the
  compiler took on its own, such as $e^{rn} > 1$. A mark means "no formula in
  the source says this", not "this is wrong".
- **The notes call out the book's slips instead of copying them.** The
  chapter prints a monthly payment as both \$379.22 and \$379.33, and writes
  the elasticity formula with `e^{rm}` where its own example uses `rn`; the
  notes say which figure the arithmetic uses. Four of the book's equations
  carried a stray closing brace that its renderer tolerated; it was removed
  in the split so the formulas render.
