# Evals

Hand-labelled sets run by hand before any prompt change; never asserted in
CI, because the model is not deterministic.

- `tagging-smoke.jsonl` — one line per chunk of the smoke reading
  (`tests/fixtures/readings/allocating-jars.md`, headings adapter, default
  chunk bound), keyed by the chunk id's `node:nn` suffix so the label does
  not depend on the document hash. Empty `outcomes` means unassigned.

```bash
textbook ingest . tests/fixtures/readings/allocating-jars.md --unit L3-SM-01 --source fixture
textbook tag . <doc-id> --ceiling 0.50
textbook eval tagging . <doc-id> --labels evals/tagging-smoke.jsonl
```
- `tagging-smoke-second.jsonl` — the same for the second smoke reading
  (`tests/fixtures/readings/jar-method-notes.md`), which disagrees with the
  first on one outcome so the merge pass has a discrepancy to write.

```bash
textbook ingest . tests/fixtures/readings/jar-method-notes.md --unit L3-SM-01 --source notes
textbook tag . <doc-id> --ceiling 0.50
textbook eval tagging . <doc-id> --labels evals/tagging-smoke-second.jsonl
```
