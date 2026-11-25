"""Ingest, second half: tag every chunk with the outcomes it teaches.

The candidates for a chunk are the outcomes of the unit being ingested and
nothing else, so classification is a choice among a handful of ids rather
than the whole taxonomy. Unassigned is allowed and reported, never dropped.
Results are written beside the chunks, one line per chunk, and a chunk
whose text has not changed is not sent again, so re-running on unchanged
input changes nothing and costs nothing.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import BaseModel

from textbook.model import PARSE_FAILED, Spend, SpendExceeded, TagClient, TagRequest, TAG_MAX_TOKENS
from textbook.taxonomy import Taxonomy, read_taxonomy
from textbook.tokens import default_counter
from textbook.tree import Chunk, DocumentTree, chunks_path, read_chunks, tree_path

TAGS_DIR = Path("_meta") / "tags"
PROMPT = Path(__file__).parent / "prompts" / "tag.md"

#: How many times a single chunk's call is retried before the run gives up on
#: it. One CLI subprocess is spawned per chunk, and on a loaded machine that
#: spawn fails for reasons that have nothing to do with the chunk -- Windows
#: answers 0xC0000142 when there is not enough memory to start a process. A
#: document is tens of chunks and each is a fresh process, so the chance of
#: meeting one such failure over a whole run is not small.
TAG_ATTEMPTS = 4
#: Seconds before each retry. Memory pressure on a working machine lasts
#: minutes, not seconds -- a browser holding several gigabytes does not give
#: them back on any schedule of ours -- so the waits grow to a few minutes in
#: total. A run that waits is a run that keeps its place; the alternative is
#: stopping, and a stopped run has to be started again by hand.
TAG_RETRY_WAIT = (10.0, 60.0, 180.0)


class TagError(ValueError):
    """A document that cannot be tagged. Nothing was written."""


class Tag(BaseModel):
    chunk: str
    #: sha256 of the chunk text it was computed from; a changed chunk is retagged.
    text_sha256: str
    outcomes: list[str] = []
    unassigned: bool = False
    reason: str = ""
    #: Set when the model's answer was refused (ids outside the unit); the
    #: chunk then carries no outcomes and counts as rejected, not unassigned.
    error: str | None = None


@dataclass
class TagReport:
    doc_id: str
    unit: str
    tags: list[Tag] = field(default_factory=list)
    per_outcome: Counter = field(default_factory=Counter)
    unassigned: int = 0
    rejected: int = 0
    skipped: int = 0
    tagged: int = 0
    stopped: str | None = None
    spend: Spend | None = None
    path: Path | None = None

    @property
    def changed(self) -> bool:
        return self.tagged > 0


def tags_path(root: Path, doc_id: str) -> Path:
    return root / TAGS_DIR / f"{doc_id}.jsonl"


def read_tags(path: Path) -> list[Tag]:
    if not path.is_file():
        return []
    return [Tag.model_validate_json(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def write_tags(path: Path, tags: list[Tag]) -> bool:
    text = "".join(json.dumps(t.model_dump(), ensure_ascii=False) + "\n" for t in tags)
    if path.is_file() and path.read_text(encoding="utf-8") == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return True


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def system_prompt(taxonomy: Taxonomy, unit_id: str) -> str:
    unit = taxonomy.unit(unit_id)
    assert unit is not None
    labels = taxonomy.labels
    listing = "\n".join(
        f"- {oid}: {o.statement if (o := taxonomy.outcome(oid)) else ''}" for oid in unit.outcomes
    )
    return PROMPT.read_text(encoding="utf-8").format(
        outcome_label=labels.outcome, unit_label=labels.unit, unit_id=unit.id,
        unit_title=unit.title, outcome_list=listing,
    ).strip()


def chunk_prompt(tree: DocumentTree, chunk: Chunk) -> str:
    node = tree.node(chunk.node_id)
    where = f"{'pages' if chunk.range_kind == 'page' else 'lines'} {chunk.start}-{chunk.end}"
    title = node.title if node else chunk.node_id
    return f"Section: {title} ({where})\n\n{chunk.text}"


def tag_one(client: TagClient, request: TagRequest, *, sleep=None):
    """One chunk's call, retried on a transient failure.

    The model client raises for two quite different reasons: the chunk was
    refused, or the call never happened -- a subprocess that could not start,
    a dropped connection. The second kind is worth asking again and the first
    is not, but the adapters do not distinguish them and the exception types
    they raise come from the SDK, so telling them apart here would mean
    matching on strings. Retrying either is harmless: a refusal that is really
    a refusal simply fails again, at the cost of a short wait.

    Raises the last exception if every attempt fails.
    """
    import time

    sleep = time.sleep if sleep is None else sleep
    for attempt in range(TAG_ATTEMPTS):
        try:
            return client.tag(request)
        except Exception:
            if attempt == TAG_ATTEMPTS - 1:
                raise
            sleep(TAG_RETRY_WAIT[min(attempt, len(TAG_RETRY_WAIT) - 1)])
    raise AssertionError("unreachable")


def tag_document(
    root: Path, doc_id: str, client: TagClient, *, spend: Spend, retag: bool = False,
) -> TagReport:
    taxonomy = read_taxonomy(root)
    if taxonomy is None:
        raise TagError("no taxonomy loaded; run `textbook taxonomy load` first")
    tree_file = tree_path(root, doc_id)
    if not tree_file.is_file():
        raise TagError(f"no tree for {doc_id!r}; ingest it first")
    tree = DocumentTree.read(tree_file)
    unit = taxonomy.unit(tree.unit)
    if unit is None:
        raise TagError(f"unit {tree.unit!r} is not in the taxonomy")
    chunks = read_chunks(chunks_path(root, doc_id))
    allowed = tuple(unit.outcomes)
    system = system_prompt(taxonomy, unit.id)
    count = default_counter()
    system_tokens = count(system)

    report = TagReport(doc_id=doc_id, unit=unit.id, spend=spend, path=tags_path(root, doc_id))
    existing = {} if retag else {t.chunk: t for t in read_tags(report.path)}

    kept_on_disk = {t.chunk: t for t in read_tags(report.path)}
    for chunk in chunks:
        digest = sha(chunk.text)
        old = existing.get(chunk.id)
        # A stored parse failure is not a verdict, so it is sent again even
        # though it carries no error: records written before the failure was
        # distinguished from a real 'unassigned' look exactly like one.
        stale = old is not None and (old.error is not None or old.reason == PARSE_FAILED)
        if old is not None and old.text_sha256 == digest and not stale:
            report.tags.append(old)
            report.skipped += 1
            continue
        text = chunk_prompt(tree, chunk)
        try:
            spend.check(input_tokens=system_tokens + count(text), max_output_tokens=TAG_MAX_TOKENS)
        except SpendExceeded as exc:
            report.stopped = str(exc)
            # Keep what is on disk for every chunk this run did not reach:
            # a stopped run must never throw away tags that were paid for.
            report.tags.extend(kept_on_disk[c.id] for c in chunks[len(report.tags):] if c.id in kept_on_disk)
            break
        try:
            response = tag_one(client, TagRequest(system=system, text=text, allowed=allowed))
        except Exception as exc:
            # A model that will not answer stops the run exactly as a spent
            # ceiling does. Letting the exception out would throw away every
            # tag this run has already paid for, because they are written
            # once, below, after the loop.
            report.stopped = f"{type(exc).__name__}: {exc}".strip()
            report.tags.extend(kept_on_disk[c.id] for c in chunks[len(report.tags):] if c.id in kept_on_disk)
            break
        spend.record(response.usage)
        stray = [o for o in response.outcomes if o not in allowed]
        if stray:
            report.tags.append(Tag(
                chunk=chunk.id, text_sha256=digest,
                error=f"model returned ids outside {unit.id}: {', '.join(stray)}",
            ))
            report.rejected += 1
        elif response.parse_failed:
            # Unreadable, not empty. Stored with an error so the next run sends
            # it again; counted with the rejected rather than the unassigned,
            # because nothing was decided about this chunk.
            report.tags.append(Tag(
                chunk=chunk.id, text_sha256=digest,
                reason=PARSE_FAILED, error="could not read the model's answer",
            ))
            report.rejected += 1
        else:
            outcomes = [o for o in allowed if o in response.outcomes]  # unit order, deduplicated
            unassigned = not outcomes
            report.tags.append(Tag(
                chunk=chunk.id, text_sha256=digest, outcomes=outcomes,
                unassigned=unassigned, reason=response.reason,
            ))
        report.tagged += 1
        # Flushed after every chunk, not once at the end. A document of 182
        # chunks is a quarter of an hour of model time, and a worker that is
        # killed — by a ceiling, a laptop lid, or a fan-out being restarted —
        # should lose the chunk in flight and not the run. The next run skips
        # what is on disk by the chunk text's hash.
        write_tags(report.path, report.tags)

    for tag in report.tags:
        if tag.error is None:
            if tag.unassigned:
                report.unassigned += 1
            for oid in tag.outcomes:
                report.per_outcome[oid] += 1
    if report.tags:
        write_tags(report.path, report.tags)
    if report.tagged or report.stopped:
        from textbook.log import append_log

        append_log(root, "tag", doc_id, [
            f"{report.tagged} tagged, {report.skipped} unchanged, {report.unassigned} unassigned, {report.rejected} rejected",
            *[f"{oid}: {n}" for oid, n in sorted(report.per_outcome.items())],
            f"spend ${spend.spent_usd:.4f} of ${spend.ceiling_usd:.2f} over {spend.calls} call(s)",
            *([f"STOPPED: {report.stopped}"] if report.stopped else []),
        ])
    return report


# -- eval ---------------------------------------------------------------------------

class Label(BaseModel):
    """A hand label: the chunk (by its id, or its `node:nn` suffix) and the
    outcome ids it should carry. An empty list means unassigned."""

    chunk: str
    outcomes: list[str] = []


@dataclass
class EvalReport:
    labelled: int = 0
    matched: int = 0
    true_positives: int = 0
    predicted: int = 0
    expected: int = 0
    exact: int = 0
    mismatches: list[tuple[str, list[str], list[str]]] = field(default_factory=list)
    unlabelled_chunks: int = 0

    @property
    def precision(self) -> float:
        return self.true_positives / self.predicted if self.predicted else 0.0

    @property
    def recall(self) -> float:
        return self.true_positives / self.expected if self.expected else 0.0


def read_labels(path: Path) -> list[Label]:
    return [Label.model_validate_json(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def score_tags(tags: list[Tag], labels: list[Label]) -> EvalReport:
    """Micro precision and recall over (chunk, outcome) pairs, plus exact-set
    accuracy per chunk. A labelled chunk with no tag counts as predicted
    nothing; a tag with no label is ignored, not penalised."""
    by_id = {t.chunk: t for t in tags}
    by_suffix = {t.chunk.split(":", 1)[1]: t for t in tags if ":" in t.chunk}
    report = EvalReport(labelled=len(labels))
    seen: set[str] = set()
    for label in labels:
        tag = by_id.get(label.chunk) or by_suffix.get(label.chunk)
        predicted = set(tag.outcomes) if tag is not None and tag.error is None else set()
        expected = set(label.outcomes)
        if tag is not None:
            report.matched += 1
            seen.add(tag.chunk)
        report.true_positives += len(predicted & expected)
        report.predicted += len(predicted)
        report.expected += len(expected)
        if predicted == expected:
            report.exact += 1
        else:
            report.mismatches.append((label.chunk, sorted(expected), sorted(predicted)))
    report.unlabelled_chunks = len([t for t in tags if t.chunk not in seen])
    return report
