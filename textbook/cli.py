"""The command line. argparse, no framework. Every command takes the vault root."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from textbook.layout import TYPED_DIRS, init_vault
from textbook.lint import lint_vault
from textbook.outline import FORMATS, OutlineError
from textbook.taxonomy import TaxonomyError


def _add_vault(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "vault", nargs="?", default=".", type=Path,
        help="vault root (default: the current directory)",
    )


def _init(args: argparse.Namespace) -> int:
    created = init_vault(args.vault)
    for path in created:
        print(f"created {_rel(path, args.vault)}")
    print(f"Vault skeleton at {args.vault.resolve()} ({len(created)} file(s) created).")
    return 0


def _lint(args: argparse.Namespace) -> int:
    root: Path = args.vault
    if not root.is_dir():
        print(f"not a directory: {root}", file=sys.stderr)
        return 2
    report = lint_vault(root)

    for warning in report.warnings:
        print(f"warning  {_rel(warning.path, root)}: {warning.message}")
    for problem in report.problems:
        print(f"INVALID  {_rel(problem.path, root)}: {problem.message}")

    counts = "  ".join(
        f"{name} {report.counts[name]}" for name in (*TYPED_DIRS, "card")
    )
    print(f"notes: {counts}")
    if report.counts["tree"]:
        print(f"raw: tree {report.counts['tree']}  chunk {report.counts['chunk']}  tag {report.counts['tag']}")
    if report.dangling or report.orphans:
        print(f"links: {len(report.dangling)} dangling  {len(report.orphans)} orphan concept(s)")
    if report.taxonomy is not None:
        print(f"coverage ({report.taxonomy.labels.outcome} notes by status):")
        for row in report.coverage:
            print(f"  {row.line()}")
    if report.unverified:
        total = sum(n for _, n in report.unverified)
        print(f"unverified formulas: {total} in {len(report.unverified)} note(s)")
        for path, n in report.unverified:
            print(f"  {_rel(path, root)}: {n}")
    if report.problems:
        print(f"{len(report.problems)} invalid note(s).")
        return 1
    print(f"All notes valid.{f' {len(report.warnings)} warning(s).' if report.warnings else ''}")
    return 0


def _taxonomy_load(args: argparse.Namespace) -> int:
    from textbook.load import load_outline

    root: Path = args.vault
    if not root.is_dir():
        print(f"not a directory: {root}", file=sys.stderr)
        return 2
    try:
        result = load_outline(root, args.outline, args.format, replace=args.replace)
    except OutlineError as exc:
        print(f"{args.outline}:{exc.line_no}: {exc.message}", file=sys.stderr)
        print("Nothing was written.", file=sys.stderr)
        return 1
    except TaxonomyError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        print("Nothing was written.", file=sys.stderr)
        return 1
    except FileNotFoundError as exc:
        print(f"no such outline: {exc.filename}", file=sys.stderr)
        return 2

    tax = result.taxonomy
    for path in result.created:
        print(f"created {_rel(path, root)}")
    print(
        f"taxonomy: {tax.subject} — {len(tax.levels)} {tax.labels.level.lower()}(s) "
        f"({', '.join(f'{lv.title} {lv.year}' for lv in sorted(tax.levels, key=lambda x: x.number))}), "
        f"{len(tax.units)} {tax.labels.unit.lower()}(s), {len(tax.outcomes)} {tax.labels.outcome}(s)"
    )
    if result.changed:
        print(f"{len(result.created)} note(s) created; index {'regenerated' if result.index_changed else 'unchanged'}.")
    else:
        print("Nothing changed: the vault already holds this outline.")
    return 0


def _index(args: argparse.Namespace) -> int:
    from textbook.index import INDEX_PATH, write_index
    from textbook.taxonomy import read_taxonomy

    root: Path = args.vault
    if not root.is_dir():
        print(f"not a directory: {root}", file=sys.stderr)
        return 2
    taxonomy = read_taxonomy(root)
    if taxonomy is None:
        print("no taxonomy loaded; run `textbook taxonomy load` first", file=sys.stderr)
        return 1
    changed = write_index(root, taxonomy)
    for path in changed:
        print(f"{path} regenerated")
    if not changed:
        print(f"{INDEX_PATH} and its shards are already current.")
    return 0


def _fanout(args: argparse.Namespace) -> int:
    from textbook.fanout import FanoutError, plan, run_jobs
    from textbook.outline_syllabus import read_volume_pdf
    from textbook.taxonomy import read_taxonomy

    root: Path = args.vault
    if not root.is_dir():
        print(f"not a directory: {root}", file=sys.stderr)
        return 2
    taxonomy = read_taxonomy(root)
    if taxonomy is None:
        print("no taxonomy loaded: run `textbook taxonomy load` first", file=sys.stderr)
        return 2

    level = args.level
    topics = [t.upper() for t in (args.topic or [])] or [t.code for t in taxonomy.topics_in(level)]
    parts = args.parts or root / "_build" / "parts"

    # Cutting the volumes is deterministic, needs no model, and takes
    # seconds, so it happens once up front rather than inside a worker.
    if args.volume and not args.no_split:
        by_code: dict[str, list[Path]] = {}
        for volume in args.volume:
            try:
                for held in read_volume_pdf(volume):
                    topic = next(
                        (t for t in taxonomy.topics_in(level) if t.title == held.topic_title), None
                    )
                    if topic is not None:
                        by_code.setdefault(topic.code, []).append(volume)
            except Exception as exc:  # a volume that cannot be read names itself
                print(f"cannot read {volume}: {exc}", file=sys.stderr)
                return 2
        for code in topics:
            if code not in by_code:
                print(f"no volume given holds topic {code}", file=sys.stderr)
                return 2
            out = parts / code
            done = sorted(out.glob("*.pdf"))
            wanted = len(taxonomy.units_in(level, code))
            if len(done) == wanted:
                print(f"{code}: {wanted} part(s) already cut")
                continue
            argv = ["split", str(root), *[str(v) for v in by_code[code]],
                    "--topic", code, "--level", str(level), "--out", str(out)]
            if main(argv) != 0:
                return 2

    try:
        jobs = plan(
            root, taxonomy, topics, level=level, parts_dir=parts, source=args.source,
            tag_ceiling=args.tag_ceiling, compile_ceiling=args.compile_ceiling,
            note_budget=args.note_budget, force=args.force,
        )
    except FanoutError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2

    missing = [j.unit for j in jobs if not j.part.is_file()]
    if missing and not args.dry_run:
        print(
            f"no part cut for {len(missing)} {taxonomy.labels.unit.lower()}(s): "
            f"{', '.join(missing[:5])}{'...' if len(missing) > 5 else ''}. "
            "Pass --volume so they can be cut, or cut them with `textbook split`.",
            file=sys.stderr,
        )
        return 2

    if args.dry_run:
        for job in jobs:
            print(f"{job.unit}  {job.part}")
            for step in job.steps:
                print(f"    {step.name:<8} {' '.join(step.argv[2:])}")
        print(f"{len(jobs)} job(s) over {len(topics)} topic(s), {args.workers} worker(s). Nothing was run.")
        return 0

    done = 0
    total = len(jobs)

    def event(job, message: str) -> None:
        nonlocal done
        if message in ("done",) or message.startswith(("ingest", "tag", "compile")):
            done += 1
        print(f"[{done:>3}/{total}] {job.unit:<12} {message}", flush=True)

    report = run_jobs(
        root, jobs, workers=args.workers, logs_dir=root / "_build" / "fanout", on_event=event,
    )
    print(
        f"{report.count('done')} of {total} unit(s) built in {report.seconds / 60:.1f} min "
        f"on {args.workers} worker(s); {report.count('failed')} failed."
    )
    for job in report.jobs:
        if job.status == "failed":
            print(f"failed  {job.unit} at {job.failed_step} (_build/fanout/{job.unit}.log)", file=sys.stderr)

    if args.no_finish:
        print("Not finished: run `textbook concepts apply`, `textbook index`, `textbook cards compile`, `textbook lint`.")
        return 0 if report.ok else 1

    print("--- draining the concept queue and regenerating ---")
    for argv in (["concepts", "apply", str(root)], ["index", str(root)], ["cards", "compile", str(root)]):
        if main(argv) != 0:
            return 1
    lint_code = main(["lint", str(root)])
    if lint_code == 0 and not args.no_commit:
        from textbook.compile import commit_vault

        if commit_vault(root, f"Compile {', '.join(topics)}: {report.count('done')} learning module(s)"):
            print("committed.")
    return 0 if report.ok and lint_code == 0 else 1


def _cards_compile(args: argparse.Namespace) -> int:
    from textbook.cardlist import CARDS_JSON, compile_cards

    root: Path = args.vault
    if not root.is_dir():
        print(f"not a directory: {root}", file=sys.stderr)
        return 2
    report = compile_cards(root)
    for problem in report.problems:
        print(f"INVALID  {_rel(problem.path, root)}: {problem.message}")
    if report.problems:
        print(f"{len(report.problems)} problem(s); nothing was written.")
        return 1
    for path, card_id in report.assigned:
        print(f"assigned {card_id} in {_rel(path, root)}")
    print(f"{len(report.cards)} card(s) in {CARDS_JSON.as_posix()}{'' if report.json_changed else ' (unchanged)'}.")
    return 0


def _serve(args: argparse.Namespace) -> int:
    from textbook.taxonomy import read_taxonomy

    root: Path = args.vault
    if not root.is_dir():
        print(f"not a directory: {root}", file=sys.stderr)
        return 2
    if read_taxonomy(root) is None:
        print("no taxonomy loaded; run `textbook taxonomy load` first", file=sys.stderr)
        return 2

    import threading
    import webbrowser

    import uvicorn

    from textbook.study.app import create_app

    url = f"http://127.0.0.1:{args.port}/"
    print(f"Study is at {url}  (Ctrl+C to stop)")
    if not args.no_open:
        # A moment's grace so the server is listening when the browser asks.
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    uvicorn.run(create_app(root), host="127.0.0.1", port=args.port, log_level="warning")
    return 0


def _cards_export(args: argparse.Namespace) -> int:
    from textbook.apkg import export_apkg
    from textbook.cardlist import CardListError, read_cards_json
    from textbook.taxonomy import read_taxonomy

    root: Path = args.vault
    if not root.is_dir():
        print(f"not a directory: {root}", file=sys.stderr)
        return 2
    try:
        cards = read_cards_json(root)
    except CardListError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    if args.apkg is None and args.feed is None:
        print("nothing to export: pass --apkg <file> and/or --feed <dir>", file=sys.stderr)
        return 2
    if args.apkg is not None:
        report = export_apkg(cards, args.apkg, read_taxonomy(root), root=root, images=args.images)
        for name in report.decks:
            print(f"deck {name}")
        media = f", {len(report.media)} media file(s)" if report.media else ""
        print(f"{report.notes} note(s) written to {report.path}{media}"
              f"{' with formulas as images' if args.images else ''}.")
        for side in report.unparsed:
            print(f"warning  {side}: formula drawn as source text (mathtext could not parse it)")
    if args.feed is not None:
        from textbook.feed import export_feed

        feed = export_feed(cards, args.feed, root)
        print(f"{feed.cards} card(s) written to {feed.path} with {feed.images} image(s).")
        for side in feed.unparsed:
            print(f"warning  {side}: formula drawn as source text (mathtext could not parse it)")
        for missing in feed.missing_exhibits:
            print(f"warning  {missing}: exhibit file not found")
    return 0


def _log_append(args: argparse.Namespace) -> int:
    from textbook.log import append_log

    root: Path = args.vault
    if not root.is_dir():
        print(f"not a directory: {root}", file=sys.stderr)
        return 2
    path = append_log(root, args.operation, args.subject, args.line or [])
    print(f"appended to {_rel(path, root)}: {args.operation} {args.subject}")
    return 0


def _rel(path: Path, root: Path) -> str:
    """A path as the vault names it: relative to the root and POSIX, so the
    output reads the same on Windows as it does in the container."""
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _ingest(args: argparse.Namespace) -> int:
    from textbook.ingest import IngestError, ingest

    root: Path = args.vault
    if not root.is_dir():
        print(f"not a directory: {root}", file=sys.stderr)
        return 2
    try:
        report = ingest(root, args.file, unit=args.unit, source=args.source, model=args.model,
                        max_tokens=args.chunk_tokens)
    except IngestError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        print("Nothing was written.", file=sys.stderr)
        return 1
    if report.skipped:
        print(f"already ingested as {report.doc_id} (sha256 {report.sha256[:12]}); nothing written")
        return 0
    for warning in report.warnings:
        print(f"warning  {warning}")
    print(f"captured  {_rel(report.original, root)}")
    print(f"text      {_rel(report.text, root)}")
    print(f"tree      {_rel(report.tree, root)}  ({report.node_count} nodes)")
    print(f"chunks    {_rel(report.chunks, root)}  ({report.chunk_count} chunks, at most {args.chunk_tokens} tokens each)")
    print(f"{report.doc_id}: captured. Tagging and compiling are later stages.")
    return 0


def _tree_show(args: argparse.Namespace) -> int:
    from textbook.tree import DocumentTree, node_text, render_tree, tree_path

    root: Path = args.vault
    path = tree_path(root, args.doc)
    if not path.is_file():
        print(f"no tree for {args.doc!r}: expected {_rel(path, root)}", file=sys.stderr)
        return 1
    tree = DocumentTree.read(path)
    if args.node is None:
        print(render_tree(tree), end="")
        return 0
    node = tree.node(args.node)
    if node is None:
        print(f"no node {args.node!r} in {args.doc}", file=sys.stderr)
        return 1
    text = (root / tree.text).read_text(encoding="utf-8")
    unit = "pages" if tree.range_kind == "page" else "lines"
    print(f"{node.id}  {node.title}  [{unit} {node.start}-{node.end}]")
    print(node_text(tree, node, text))
    return 0


def _tag(args: argparse.Namespace) -> int:
    from textbook.model import AgentTagClient, AnthropicTagClient, Spend, prices_for
    from textbook.tag import TagError, tag_document

    root: Path = args.vault
    try:
        price_in, price_out = prices_for(args.model, args.price_in, args.price_out)
    except ValueError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    spend = Spend(ceiling_usd=args.ceiling, price_in=price_in, price_out=price_out)
    try:
        # `agent` goes through the Claude CLI and so through the owner's
        # subscription; `api` needs ANTHROPIC_API_KEY and buys a closed enum.
        if args.via == "agent":
            client = AgentTagClient(model=args.model, effort=args.effort)
        else:
            client = AnthropicTagClient(model=args.model, effort=args.effort)
        report = tag_document(root, args.doc, client, spend=spend, retag=args.retag)
    except TagError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        print("Nothing was written.", file=sys.stderr)
        return 1
    return _print_tag_report(report, root)


def _print_tag_report(report, root: Path) -> int:
    from textbook.taxonomy import read_taxonomy

    taxonomy = read_taxonomy(root)
    label = taxonomy.labels.outcome if taxonomy else "outcome"
    for tag in report.tags:
        if tag.error:
            print(f"REJECTED {tag.chunk}: {tag.error}")
    print(f"chunks by {label}:")
    unit = taxonomy.unit(report.unit) if taxonomy else None
    for oid in (unit.outcomes if unit else sorted(report.per_outcome)):
        print(f"  {oid}: {report.per_outcome[oid]}")
    print(f"  unassigned: {report.unassigned}")
    if report.rejected:
        print(f"  rejected: {report.rejected}")
    spend = report.spend
    print(
        f"{report.tagged} chunk(s) tagged, {report.skipped} unchanged and skipped; "
        f"{spend.calls} call(s), ${spend.spent_usd:.4f} of ${spend.ceiling_usd:.2f}."
    )
    if report.stopped:
        print(f"STOPPED  {report.stopped}", file=sys.stderr)
        return 1
    if report.rejected:
        print(f"{report.rejected} chunk(s) rejected; retag with --retag after fixing the prompt or model.")
        return 1
    return 0


def _eval_tagging(args: argparse.Namespace) -> int:
    from textbook.tag import read_labels, read_tags, score_tags, tags_path

    root: Path = args.vault
    path = tags_path(root, args.doc)
    if not path.is_file():
        print(f"no tags for {args.doc!r}: run `textbook tag` first", file=sys.stderr)
        return 1
    if not args.labels.is_file():
        print(f"no such labels file: {args.labels}", file=sys.stderr)
        return 2
    report = score_tags(read_tags(path), read_labels(args.labels))
    for chunk, expected, predicted in report.mismatches:
        print(f"MISMATCH {chunk}: expected {expected or 'unassigned'}, got {predicted or 'unassigned'}")
    print(f"labelled {report.labelled}  matched {report.matched}  exact {report.exact}")
    print(f"precision {report.precision:.3f}  recall {report.recall:.3f}  "
          f"(tp {report.true_positives}, predicted {report.predicted}, expected {report.expected})")
    if report.unlabelled_chunks:
        print(f"{report.unlabelled_chunks} tagged chunk(s) have no label and were not scored.")
    return 0


def _compile(args: argparse.Namespace) -> int:
    from textbook.compile import CompileError, compile_unit
    from textbook.model import AgentCompiler, Spend, prices_for

    root: Path = args.vault
    try:
        price_in, price_out = prices_for(args.model, args.price_in, args.price_out)
    except ValueError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    spend = Spend(ceiling_usd=args.ceiling, price_in=price_in, price_out=price_out)
    try:
        compiler = AgentCompiler(root, model=args.model, effort=args.effort)
        report = compile_unit(
            root, args.unit, compiler, spend=spend, note_budget_usd=args.note_budget,
            outcome_ids=args.outcome or None, force=args.force, commit=not args.no_commit,
            defer=args.defer,
        )
    except CompileError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        print("Nothing was written.", file=sys.stderr)
        return 1
    return _print_compile_report(report)


def _essays_draft(args: argparse.Namespace) -> int:
    from textbook.essays import EssayError, draft_unit
    from textbook.model import AgentCompiler, Spend, prices_for

    root: Path = args.vault
    try:
        price_in, price_out = prices_for(args.model, args.price_in, args.price_out)
    except ValueError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    spend = Spend(ceiling_usd=args.ceiling, price_in=price_in, price_out=price_out)
    try:
        compiler = AgentCompiler(root, model=args.model, effort=args.effort)
        report = draft_unit(
            root, args.unit, compiler, spend=spend, note_budget_usd=args.note_budget,
            outcome_ids=args.outcome or None, per_outcome=args.per_outcome,
            only_reviewed=args.only_reviewed, commit=not args.no_commit,
        )
    except EssayError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        print("Nothing was written.", file=sys.stderr)
        return 1
    for oid in report.written:
        print(f"{'written':<10} {oid}: {report.counts[oid]} essay card(s)")
    for oid, reason in report.skipped:
        print(f"{'skipped':<10} {oid}: {reason}")
    for problem in report.problems:
        print(f"problem    {problem.path}: {problem.message}", file=sys.stderr)
    print(
        f"{len(report.written)} note(s) written, {sum(report.counts.values())} card(s); "
        f"${spend.spent_usd:.4f} of ${spend.ceiling_usd:.2f} over {spend.calls} call(s); "
        f"{'committed' if report.committed else 'not committed'}."
    )
    if report.stopped:
        print(f"STOPPED  {report.stopped}", file=sys.stderr)
        return 1
    return 1 if report.problems else 0


def _concepts_apply(args: argparse.Namespace) -> int:
    from textbook.log import append_log
    from textbook.queue import apply_queue, read_queue

    root: Path = args.vault
    if not root.is_dir():
        print(f"not a directory: {root}", file=sys.stderr)
        return 2
    pending = len(read_queue(root))
    report = apply_queue(root, max_new_concepts=args.max_new_concepts)
    for title in report.created:
        print(f"created   concepts/{title}.md")
    for title in report.appended:
        print(f"appended  concepts/{title}.md")
    for note in report.linked:
        print(f"relinked  {note}")
    for title in report.over_cap:
        print(f"over cap  {title} (not created; raise --max-new-concepts to keep it)")
    for path in report.unreadable:
        print(f"unreadable {path.name}: left in the queue", file=sys.stderr)
    for subject, reason in report.refused:
        print(f"refused   {subject}: {reason}", file=sys.stderr)
    print(
        f"{report.drained} of {pending} queued entr(ies) drained; "
        f"{len(report.created)} concept(s) created, {len(report.appended)} appended, "
        f"{len(report.linked)} note(s) relinked."
    )
    if report.changed or report.refused:
        append_log(root, "concepts-apply", f"{report.drained} entries", [
            f"created: {', '.join(report.created) or 'none'}",
            f"appended: {', '.join(report.appended) or 'none'}",
            f"relinked: {', '.join(report.linked) or 'none'}",
            *([f"over cap: {', '.join(report.over_cap)}"] if report.over_cap else []),
            *([f"refused {s}: {r}" for s, r in report.refused]),
        ])
    return 1 if report.refused or report.unreadable else 0


def _print_compile_report(report) -> int:
    for r in report.results:
        line = f"{r.action:<10} {r.outcome_id}"
        if r.reason:
            line += f": {r.reason}"
        if r.dropped_links:
            line += f"  (dropped links to missing notes: {', '.join(r.dropped_links)})"
        print(line)
    spend = report.spend
    print(
        f"{report.count('compiled')} compiled, {report.count('unchanged')} unchanged, "
        f"{report.count('no-chunks')} without chunks, {report.count('refused')} refused; "
        f"${spend.spent_usd:.4f} of ${spend.ceiling_usd:.2f} over {spend.calls} call(s)."
    )
    print(f"unit note {'updated' if report.unit_note_changed else 'unchanged'}; "
          f"index {'regenerated' if report.index_changed else 'unchanged'}; "
          f"{'committed' if report.committed else 'not committed'}.")
    queued = [r for r in report.results if any(c.endswith("(queued)") for c in r.concepts)]
    if queued:
        print(f"{len(queued)} note(s) queued concept proposals; drain with `textbook concepts apply`.")
    if report.stopped:
        print(f"STOPPED  {report.stopped}", file=sys.stderr)
        return 1
    return 1 if report.count("refused") else 0


def _outline_from_epub(args: argparse.Namespace) -> int:
    from textbook.outline_syllabus import EpubOutlineError, from_epub

    codes: dict[str, str] = {}
    for raw in args.topic or []:
        name, sep, code = raw.rpartition("=")
        if not sep:
            if len(args.files) != 1:
                print(
                    f"--topic {raw} names no file: with more than one ePub write "
                    "--topic <filename>=<CODE>",
                    file=sys.stderr,
                )
                return 2
            name, code = args.files[0].name, raw
        codes[name] = code

    try:
        text = from_epub(args.files, codes=codes)
    except EpubOutlineError as exc:
        print(f"{exc.path}: {exc.message}", file=sys.stderr)
        return 1
    except FileNotFoundError as exc:
        print(f"no such file: {exc.filename}", file=sys.stderr)
        return 2
    except ValueError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1

    if args.out:
        args.out.write_text(text, encoding="utf-8")
        print(f"wrote {args.out}", file=sys.stderr)
    else:
        sys.stdout.write(text)

    # The codes are the one thing here nobody can check against the book, so
    # they are reported on stderr whether or not stdout was redirected.
    print("topic codes proposed (check before loading, they become filenames):", file=sys.stderr)
    for line in _topic_lines(text):
        print(f"  {line}", file=sys.stderr)
    return 0


def _outline_from_pdf(args: argparse.Namespace) -> int:
    from textbook.outline_syllabus import EpubOutlineError, from_pdf

    codes: dict[str, str] = {}
    for raw in args.topic or []:
        name, sep, code = raw.rpartition("=")
        if not sep:
            print(
                f"--topic {raw} names no topic: write --topic \"<topic title>=<CODE>\" or "
                "--topic <PROPOSED>=<CODE>. A PDF volume holds several topics, so a "
                "bare code would not say which.",
                file=sys.stderr,
            )
            return 2
        codes[name] = code

    try:
        text = from_pdf(args.files, codes=codes)
    except EpubOutlineError as exc:
        print(f"{exc.path}: {exc.message}", file=sys.stderr)
        return 1
    except FileNotFoundError as exc:
        print(f"no such file: {exc.filename}", file=sys.stderr)
        return 2
    except ValueError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1

    if args.out:
        args.out.write_text(text, encoding="utf-8")
        print(f"wrote {args.out}", file=sys.stderr)
    else:
        sys.stdout.write(text)

    print("topic codes proposed (check before loading, they become filenames):", file=sys.stderr)
    for line in _topic_lines(text):
        print(f"  {line}", file=sys.stderr)
    _warn_about_codes(text, args.vault)
    return 0


def _warn_about_codes(outline: str, vault: Path | None) -> None:
    """Say which proposed codes a vault already uses for something else.

    A code is level-scoped in the taxonomy and ids are level-prefixed, so a
    collision costs the tooling nothing; it costs the reader, who sees the
    code in a filename and in a card's unit field with no level beside it.
    Reusing a code for the same subject at another level is right and is not
    warned about — only reusing one for a different subject.
    """
    if vault is None:
        return
    from textbook.taxonomy import read_taxonomy

    taxonomy = read_taxonomy(vault)
    if taxonomy is None:
        return
    held = {(t.code, t.title) for t in taxonomy.topics}
    codes = {code: title for code, title in (
        (line[len("topic "):].split(":", 1)[0].strip(), line.split(":", 1)[1].strip())
        for line in _topic_lines(outline)
    )}
    for code, title in codes.items():
        clashing = sorted({t for c, t in held if c == code and t != title})
        if clashing:
            print(
                f"  warning: {code} is already {' and '.join(repr(t) for t in clashing)} in this "
                f"vault, and is proposed here for {title!r}. Give one of them another code with "
                "--topic before loading: a note is never renamed.",
                file=sys.stderr,
            )


def _topic_lines(outline: str) -> list[str]:
    return [line.strip() for line in outline.splitlines() if line.strip().startswith("topic ")]


def _split(args: argparse.Namespace) -> int:
    from textbook.outline_syllabus import EpubOutlineError, split_volume, split_volume_pdf
    from textbook.taxonomy import read_taxonomy

    root: Path = args.vault
    if not root.is_dir():
        print(f"not a directory: {root}", file=sys.stderr)
        return 2
    taxonomy = read_taxonomy(root)
    if taxonomy is None:
        print("no taxonomy loaded: run `textbook taxonomy load` first", file=sys.stderr)
        return 2

    code = args.topic.upper()
    # A code is level-scoped, and the same one properly means the same subject
    # at two levels, so which level is being cut has to be said once a vault
    # holds more than one.
    levels = sorted({u.level for u in taxonomy.units if u.topic == code})
    if not levels:
        print(f"no {taxonomy.labels.unit.lower()} of topic {code} in the taxonomy", file=sys.stderr)
        return 2
    if args.level is None and len(levels) > 1:
        print(
            f"topic {code} is at level {' and '.join(str(n) for n in levels)}: "
            "name one with --level",
            file=sys.stderr,
        )
        return 2
    level = args.level if args.level is not None else levels[0]
    units = sorted(
        (u for u in taxonomy.units if u.topic == code and u.level == level), key=lambda u: u.number
    )
    if not units:
        print(
            f"no {taxonomy.labels.unit.lower()} of topic {code} at level {level} in the taxonomy",
            file=sys.stderr,
        )
        return 2

    out = args.out or root / "_build" / "parts" / code
    pdfs = [f for f in args.file if f.suffix.lower() == ".pdf"]
    if pdfs and len(pdfs) != len(args.file):
        print("give either PDFs or one ePub, not both", file=sys.stderr)
        return 2
    if not pdfs and len(args.file) != 1:
        print("only PDFs may be given several at a time; an ePub volume holds one topic", file=sys.stderr)
        return 2
    try:
        # Naming the parts from the taxonomy rather than counting them off by
        # hand is what makes a mismatch loud: if the book and the loaded
        # outline disagree on how many modules a topic has, nothing is written.
        # A volume that holds several topics -- every PDF one does -- is cut
        # for the one named, so the count compared is that topic's.
        if pdfs:
            # By title, not by code: a code the owner corrected in the outline
            # is no longer the one this book's title would propose.
            topic = taxonomy.topic(level, code)
            written = split_volume_pdf(
                pdfs, out, topic=topic.title if topic else code,
                names=[u.id for u in units],
            )
        else:
            written = split_volume(args.file[0], out, names=[u.id for u in units])
    except EpubOutlineError as exc:
        print(f"{exc.path}: {exc.message}", file=sys.stderr)
        return 1
    except FileNotFoundError as exc:
        print(f"no such file: {exc.filename}", file=sys.stderr)
        return 2

    by_id = {u.id: u for u in units}
    for path in written:
        unit = by_id[path.stem]
        print(f"{path} — {unit.id}: {unit.title}")
    print(f"{len(written)} part(s); ingest each against its own {taxonomy.labels.unit.lower()}.")
    return 0


def _reverify(args: argparse.Namespace) -> int:
    from textbook.compile import reverify_unit
    from textbook.index import write_index
    from textbook.taxonomy import read_taxonomy

    root: Path = args.vault
    if not root.is_dir():
        print(f"not a directory: {root}", file=sys.stderr)
        return 2
    taxonomy = read_taxonomy(root)
    if taxonomy is None:
        print("no taxonomy loaded: run `textbook taxonomy load` first", file=sys.stderr)
        return 2

    units = [u.id for u in taxonomy.units] if not args.unit else list(args.unit)
    unknown = [u for u in units if taxonomy.unit(u) is None]
    if unknown:
        print(f"not in the taxonomy: {', '.join(unknown)}", file=sys.stderr)
        return 2

    before = after = touched = unchanged = 0
    for unit_id in units:
        report = reverify_unit(root, unit_id)
        unchanged += report.unchanged
        for outcome_id, was, now in report.changed:
            print(f"{outcome_id}: {was} -> {now} unverified")
        touched += len(report.changed)
        before += report.before
        after += report.after
    if touched:
        write_index(root, taxonomy)
    print(
        f"{touched} note(s) rewritten, {unchanged} unchanged; "
        f"marks {before} -> {after}. No model was called."
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="textbook", description="Tooling for an outcome-spine wiki. The vault root is always a parameter."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    init = sub.add_parser("init", help="create an empty vault skeleton")
    _add_vault(init)
    init.set_defaults(func=_init)

    lint = sub.add_parser("lint", help="validate every note against the contracts")
    _add_vault(lint)
    lint.set_defaults(func=_lint)

    taxonomy = sub.add_parser("taxonomy", help="the outcome tree the vault is tagged against")
    taxonomy_sub = taxonomy.add_subparsers(dest="taxonomy_command", required=True)
    load = taxonomy_sub.add_parser(
        "load", help="load a plain-text outline: taxonomy, index, and skeleton notes"
    )
    _add_vault(load)
    load.add_argument("outline", type=Path, help="the outline file")
    load.add_argument(
        "--format", choices=FORMATS, default=FORMATS[0],
        help=f"outline format (default: {FORMATS[0]})",
    )
    load.add_argument(
        "--replace", action="store_true",
        help="start the taxonomy over from this outline instead of merging into it",
    )
    load.set_defaults(func=_taxonomy_load)

    # The only command that takes no vault: it reads a book and writes text,
    # so there is nothing for a vault root to point at. `taxonomy load` stays
    # the one way into a vault, with the owner reading the outline in between.
    outline = sub.add_parser("outline", help="make an outline file to hand to `taxonomy load`")
    outline_sub = outline.add_subparsers(dest="outline_command", required=True)
    from_epub = outline_sub.add_parser(
        "from-epub", help="read the year, level, modules, and outcomes out of the subject's own ePub"
    )
    from_epub.add_argument("files", nargs="+", type=Path, help="curriculum ePub(s), in the order to file them")
    from_epub.add_argument(
        "--topic", action="append", metavar="[FILE=]CODE",
        help="name a topic code instead of proposing one; repeat per file when more than one is given",
    )
    from_epub.add_argument("-o", "--out", type=Path, default=None, help="write here instead of stdout")
    from_epub.set_defaults(func=_outline_from_epub)

    from_pdf = outline_sub.add_parser(
        "from-pdf",
        help="read the year, level, topics, modules, and outcomes out of the subject's own PDFs",
    )
    from_pdf.add_argument("files", nargs="+", type=Path, help="curriculum PDF(s), in the order to file them")
    from_pdf.add_argument(
        "--topic", action="append",
        help='override a proposed topic code: --topic "<topic title>=<CODE>", repeatable. '
             "One PDF volume holds several topics, so the code is named by topic, not by file.",
    )
    from_pdf.add_argument(
        "--vault", type=Path, default=None,
        help="a vault to check the proposed codes against, so a code already meaning "
             "something else there is flagged before it becomes a filename",
    )
    from_pdf.add_argument("-o", "--out", type=Path, default=None, help="write here instead of stdout")
    from_pdf.set_defaults(func=_outline_from_pdf)

    split = sub.add_parser(
        "split", help="cut a volume into one file per unit, so each can be ingested on its own"
    )
    _add_vault(split)
    split.add_argument(
        "file", nargs="+", type=Path,
        help="the volume to cut up; several PDFs when the topic is carried across them",
    )
    split.add_argument("--topic", required=True, help="topic code the volume covers, e.g. AA")
    split.add_argument(
        "--level", type=int, default=None,
        help="which level's topic, when the same code is at more than one",
    )
    split.add_argument(
        "--out", type=Path, default=None, help="where to write the parts (default: _build/parts/<TOPIC>)"
    )
    split.set_defaults(func=_split)

    rv = sub.add_parser(
        "reverify", help="re-decide which formulas are unverified, without calling a model"
    )
    _add_vault(rv)
    rv.add_argument(
        "--unit", action="append",
        help="only this unit; repeatable. Default: every unit in the taxonomy",
    )
    rv.set_defaults(func=_reverify)

    index = sub.add_parser("index", help="regenerate index.md from the taxonomy and note frontmatter")
    _add_vault(index)
    index.set_defaults(func=_index)

    ingest = sub.add_parser("ingest", help="capture a document into raw and build its tree and chunks")
    _add_vault(ingest)
    ingest.add_argument("file", type=Path, help="PDF, ePub, HTML, DOCX, or Markdown")
    ingest.add_argument("--unit", required=True, help="unit id the document is a reading for")
    ingest.add_argument("--source", required=True, help="short token naming the source, e.g. the publisher")
    ingest.add_argument("--model", default=None,
                        help="LiteLLM model name for PageIndex (PDFs only), e.g. anthropic/<model-id>")
    ingest.add_argument("--chunk-tokens", type=int, default=1200, help="token bound per chunk (default 1200)")
    ingest.set_defaults(func=_ingest)

    tree = sub.add_parser("tree", help="inspect a document tree")
    tree_sub = tree.add_subparsers(dest="tree_command", required=True)
    show = tree_sub.add_parser("show", help="print a document's tree, or one node's text")
    _add_vault(show)
    show.add_argument("doc", help="document id, as listed in raw/manifest.jsonl")
    show.add_argument("node", nargs="?", default=None, help="node id to print the text of")
    show.set_defaults(func=_tree_show)

    from textbook.model import DEFAULT_TAG_EFFORT, DEFAULT_TAG_MODEL

    tag = sub.add_parser("tag", help="tag a document's chunks with the outcomes they teach")
    _add_vault(tag)
    tag.add_argument("doc", help="document id, as listed in raw/manifest.jsonl")
    tag.add_argument("--model", default=DEFAULT_TAG_MODEL, help=f"model id (default {DEFAULT_TAG_MODEL})")
    tag.add_argument("--effort", default=DEFAULT_TAG_EFFORT, choices=["low", "medium", "high", "xhigh", "max"])
    tag.add_argument("--ceiling", type=float, required=True, help="hard spend ceiling for this run, in USD")
    tag.add_argument("--price-in", type=float, default=None, help="USD per million input tokens, for a model not in the price table")
    tag.add_argument("--price-out", type=float, default=None, help="USD per million output tokens")
    tag.add_argument("--retag", action="store_true", help="send every chunk again, ignoring existing tags")
    tag.add_argument(
        "--via", default="agent", choices=["agent", "api"],
        help="agent: the Claude CLI, on your subscription (default); api: the Anthropic SDK, needs ANTHROPIC_API_KEY",
    )
    tag.set_defaults(func=_tag)

    from textbook.compile import DEFAULT_MAX_NEW_CONCEPTS
    from textbook.fanout import DEFAULT_COMPILE_CEILING, DEFAULT_TAG_CEILING
    from textbook.model import DEFAULT_COMPILE_EFFORT, DEFAULT_COMPILE_MODEL, DEFAULT_NOTE_BUDGET_USD

    comp = sub.add_parser("compile", help="write outcome notes for a unit from its tagged chunks")
    _add_vault(comp)
    comp.add_argument("--unit", required=True, help="unit id to compile")
    comp.add_argument("--outcome", action="append", help="compile only this outcome id (repeatable)")
    comp.add_argument("--ceiling", type=float, required=True, help="hard spend ceiling for this run, in USD")
    comp.add_argument("--note-budget", type=float, default=DEFAULT_NOTE_BUDGET_USD, help=f"cap per note (default {DEFAULT_NOTE_BUDGET_USD})")
    comp.add_argument("--model", default=DEFAULT_COMPILE_MODEL, help=f"model id (default {DEFAULT_COMPILE_MODEL})")
    comp.add_argument("--effort", default=DEFAULT_COMPILE_EFFORT, choices=["low", "medium", "high", "xhigh", "max"])
    comp.add_argument("--price-in", type=float, default=None, help="USD per million input tokens, for a model not in the price table")
    comp.add_argument("--price-out", type=float, default=None)
    comp.add_argument("--force", action="store_true", help="recompile notes whose inputs have not changed")
    comp.add_argument("--no-commit", action="store_true", help="leave the run uncommitted")
    comp.add_argument(
        "--defer", action="store_true",
        help="queue concept proposals instead of applying them, and leave the index "
             "and the commit alone: what a run does when others run beside it",
    )
    comp.set_defaults(func=_compile)

    essays = sub.add_parser("essays", help="essay cards: timed constructed responses marked against a rubric")
    essays_sub = essays.add_subparsers(dest="essays_command", required=True)
    ed = essays_sub.add_parser(
        "draft", help="have a model draft essay cards into a unit's outcome notes (spends model budget)"
    )
    _add_vault(ed)
    ed.add_argument("--unit", required=True, help="unit id whose outcome notes get essay cards")
    ed.add_argument("--outcome", action="append", help="draft only for this outcome id (repeatable)")
    ed.add_argument("--ceiling", type=float, required=True, help="hard spend ceiling for this run, in USD")
    ed.add_argument("--per-outcome", type=int, default=2, help="most essay cards to add to one note (default 2)")
    ed.add_argument("--only-reviewed", action="store_true", help="only notes the owner has marked reviewed")
    ed.add_argument("--note-budget", type=float, default=DEFAULT_NOTE_BUDGET_USD, help=f"cap per note (default {DEFAULT_NOTE_BUDGET_USD})")
    ed.add_argument("--model", default=DEFAULT_COMPILE_MODEL, help=f"model id (default {DEFAULT_COMPILE_MODEL})")
    ed.add_argument("--effort", default=DEFAULT_COMPILE_EFFORT, choices=["low", "medium", "high", "xhigh", "max"])
    ed.add_argument("--price-in", type=float, default=None, help="USD per million input tokens, for a model not in the price table")
    ed.add_argument("--price-out", type=float, default=None)
    ed.add_argument("--no-commit", action="store_true", help="leave the run uncommitted")
    ed.set_defaults(func=_essays_draft)

    concepts = sub.add_parser("concepts", help="the notes that cut across units, and the deferred queue")
    concepts_sub = concepts.add_subparsers(dest="concepts_command", required=True)
    ca = concepts_sub.add_parser(
        "apply", help="drain the concept queue a deferred compile run left, and restore its links"
    )
    _add_vault(ca)
    ca.add_argument(
        "--max-new-concepts", type=int, default=DEFAULT_MAX_NEW_CONCEPTS,
        help=f"cap on new concept notes across the whole queue (default {DEFAULT_MAX_NEW_CONCEPTS})",
    )
    ca.set_defaults(func=_concepts_apply)

    fan = sub.add_parser(
        "fanout", help="build many learning modules at once: ingest, tag and compile, N at a time"
    )
    _add_vault(fan)
    fan.add_argument("--level", type=int, required=True, help="which level's topics to build")
    fan.add_argument("--topic", action="append", help="topic code to build (repeatable; default every topic of the level)")
    fan.add_argument("--volume", action="append", type=Path, help="a curriculum volume to cut the parts from (repeatable)")
    fan.add_argument("--workers", type=int, default=4, help="how many learning modules to build at once (default 4)")
    fan.add_argument("--source", required=True, help="short token naming the source, e.g. the publisher")
    fan.add_argument("--tag-ceiling", type=float, default=DEFAULT_TAG_CEILING, help=f"spend ceiling per tag run (default {DEFAULT_TAG_CEILING})")
    fan.add_argument("--compile-ceiling", type=float, default=DEFAULT_COMPILE_CEILING, help=f"spend ceiling per compile run (default {DEFAULT_COMPILE_CEILING})")
    fan.add_argument("--note-budget", type=float, default=None, help="cap per note, passed to compile")
    fan.add_argument("--parts", type=Path, default=None, help="where the cut parts live (default _build/parts)")
    fan.add_argument("--force", action="store_true", help="recompile notes whose inputs have not changed")
    fan.add_argument("--no-split", action="store_true", help="use the parts already cut, do not cut any")
    fan.add_argument("--no-finish", action="store_true", help="stop after the parallel part; drain and regenerate by hand")
    fan.add_argument("--no-commit", action="store_true", help="leave the finished run uncommitted")
    fan.add_argument("--dry-run", action="store_true", help="print the plan and run nothing")
    fan.set_defaults(func=_fanout)

    cards = sub.add_parser("cards", help="the canonical card list and its adapters")
    cards_sub = cards.add_subparsers(dest="cards_command", required=True)
    cc = cards_sub.add_parser("compile", help="assign ids to every card block and emit _build/cards.json")
    _add_vault(cc)
    cc.set_defaults(func=_cards_compile)
    ce = cards_sub.add_parser("export", help="write the card list as an Anki package")
    _add_vault(ce)
    ce.add_argument("--apkg", type=Path, default=None, help="path of the .apkg to write")
    ce.add_argument("--images", action="store_true",
                    help="in the package, formulas as rendered images instead of LaTeX (for AnkiWeb)")
    ce.add_argument("--feed", type=Path, default=None,
                    help="directory for the quiz-bot feed: cards.json plus media/ with an image per formula or exhibit side")
    ce.set_defaults(func=_cards_export)

    serve = sub.add_parser("serve", help="open the study app on this machine (127.0.0.1 only)")
    _add_vault(serve)
    serve.add_argument("--port", type=int, default=8765, help="port to listen on (default: 8765)")
    serve.add_argument("--no-open", action="store_true", help="do not open the browser")
    serve.set_defaults(func=_serve)

    log = sub.add_parser("log", help="the append-only record of what was done to the vault")
    log_sub = log.add_subparsers(dest="log_command", required=True)
    la = log_sub.add_parser("append", help="add one entry with a grep-able header")
    _add_vault(la)
    la.add_argument("operation", help="what was done, e.g. query")
    la.add_argument("subject", help="what it was done to, e.g. the query note's stem")
    la.add_argument("--line", action="append", help="a body line (repeatable)")
    la.set_defaults(func=_log_append)

    ev = sub.add_parser("eval", help="score a model stage against a hand-labelled set")
    ev_sub = ev.add_subparsers(dest="eval_command", required=True)
    tagging = ev_sub.add_parser("tagging", help="precision and recall of a document's tags against labels")
    _add_vault(tagging)
    tagging.add_argument("doc", help="document id")
    tagging.add_argument("--labels", type=Path, required=True, help="jsonl of {chunk, outcomes} labels")
    tagging.set_defaults(func=_eval_tagging)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
