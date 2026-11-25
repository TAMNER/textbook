"""Exhibits: lifted out at ingest, nodes in the tree, described at compile;
formulas verified against sources; pictures in the feed and the package."""

import json
import re
import shutil
from pathlib import Path

import pytest

from textbook.apkg import export_apkg, inspect_apkg
from textbook.cardlist import compile_cards, read_cards_json
from textbook.cli import main
from textbook.compile import compile_unit, passages_for_unit
from textbook.feed import export_feed
from textbook.formulas import UNVERIFIED, find
from textbook.ingest import ingest
from textbook.lint import lint_vault
from textbook.model import CompileRequest, CompileResponse, Spend
from textbook.notes import parse_note
from textbook.render import render_formulas
from textbook.tag import tag_document
from textbook.taxonomy import read_taxonomy
from textbook.tree import DocumentTree, first_sentence
from textbook.model import TagRequest, TagResponse, Usage


class ArithmeticFake:
    """Tags the arithmetic reading by keyword: weights and drift to
    L3-SM-01d, rebalancing cost to L3-SM-01c, the rest unassigned."""

    def tag(self, request: TagRequest) -> TagResponse:
        text = request.text.lower()
        if any(k in text for k in ("weight", "drift", "growth jar", "exhibit 1")):
            return TagResponse((f"{UNIT}d",), False, "keyword", Usage(300, 30))
        if any(k in text for k in ("fee", "rebalanc", "exhibit 2", "rule")):
            return TagResponse((f"{UNIT}c",), False, "keyword", Usage(300, 30))
        return TagResponse((), True, "no keyword", Usage(300, 30))


LabelFake = ArithmeticFake

FIXTURES = Path(__file__).parent / "fixtures"
READINGS = FIXTURES / "readings"
UNIT = "L3-SM-01"
CANNED_PDF = {
    "structure": [
        {"title": "The Arithmetic of Two Jars", "node_id": "0000", "start_index": 1, "end_index": 1, "summary": "Title page."},
        {"title": "1. Weights", "node_id": "0001", "start_index": 2, "end_index": 2, "summary": "Weights and drift.",
         "nodes": [{"title": "1.1 The weight formula", "node_id": "0002", "start_index": 2, "end_index": 2, "summary": "The formula."},
                   {"title": "1.2 Drift after growth", "node_id": "0003", "start_index": 2, "end_index": 2, "summary": "Drift."}]},
        {"title": "2. Rebalancing cost", "node_id": "0004", "start_index": 3, "end_index": 3, "summary": "Fees."},
        {"title": "Summary", "node_id": "0005", "start_index": 4, "end_index": 4, "summary": "Summary."},
    ]
}


class FormulaFake:
    """Copies every passage formula into a Formulas section and describes
    every exhibit it is shown, the way a compiler with eyes would."""

    def compile(self, request: CompileRequest) -> CompileResponse:
        passages = re.findall(r"### Passage \S+\n.*?\n\n(.*?)\n(?=\n### |\n## )", request.prompt, re.DOTALL)
        plain = " ".join(first_sentence(p) for p in passages[:2]) or "Nothing filed."
        formulas = "\n\n".join(
            f"$$ {f.latex} $$" + (f" {UNVERIFIED}" if not f.verified else "") + "\n\nWhat the symbols mean."
            for p in passages for f in find(p) if f.display
        )
        exhibits = ""
        block = re.search(r"## Exhibits filed under this .*?\n(.*?)\n## Concept notes", request.prompt, re.DOTALL)
        if block:
            items = re.findall(r"^- (.+?) \(.*?\)\n\n(.*?)(?=\n- |\Z)", block.group(1), re.DOTALL | re.MULTILINE)
            exhibits = "\n\n".join(f"{text.strip()}\n\nIt shows {title.lower()}." for title, text in items)
        body = f"## In plain words\n\n{plain}\n\n## Key points\n\n- A point.\n"
        if formulas:
            body += f"\n## Formulas\n\n{formulas}\n"
        if exhibits:
            body += f"\n## Exhibits\n\n{exhibits}\n"
        body += "\n## Links\n\n## Cards\n"
        if any("w_{i}" in p for p in passages):
            # A card that quotes the weight formula, only where the passages carry it.
            body += "\n```card\ntype: calc\nQ: Weight of a jar worth $V_{i}$ out of a total of 11,400?\nA: $$ w_{i} = \\frac{V_{i}}{\\sum\\limits_{j}V_{j}} $$\n```\n"
        return CompileResponse(body=f"```markdown\n{body}```\n", cost_usd=0.05)


def fake_runner(pdf, model):
    return CANNED_PDF


@pytest.fixture
def vault(tmp_path):
    root = tmp_path / "v"
    main(["init", str(root)])
    main(["taxonomy", "load", str(root), str(FIXTURES / "smoke-outline.txt"), "--format", "syllabus"])
    main(["index", str(root)])
    return root


def ingest_all(root: Path, *names: str) -> list[str]:
    ids = []
    for name in names:
        ids.append(ingest(root, READINGS / name, unit=UNIT, source="fixture", model="fake/model", runner=fake_runner).doc_id)
    return ids


# --- ingest --------------------------------------------------------------------


def test_epub_exhibits_reach_raw_and_the_tree(vault):
    (doc,) = ingest_all(vault, "jars-arithmetic.epub")
    tree = DocumentTree.read(vault / "_meta" / "trees" / f"{doc}.json")
    exhibits = [n for n in tree.walk() if n.kind == "exhibit"]
    assert [n.title[:9] for n in exhibits] == ["Exhibit 1", "Exhibit 2"]
    chart, table = exhibits
    assert chart.asset == f"raw/fixture/{doc}-exhibits/jars-drift.png" and (vault / chart.asset).stat().st_size > 1000
    assert table.asset is None and chart.start == chart.end and table.end > table.start
    text = (vault / tree.text).read_text(encoding="utf-8")
    assert f"![Exhibit 1: drift of the growth jar's weight over ten years of 20 percent returns]({chart.asset})" in text
    chunks = [json.loads(l) for l in (vault / "_meta" / "chunks" / f"{doc}.jsonl").read_text(encoding="utf-8").splitlines()]
    by_node = {c["node_id"]: c["text"] for c in chunks}
    assert by_node[chart.id].startswith("![Exhibit 1") and by_node[table.id].startswith("Table: Exhibit 2")
    assert "| Calendar | 10 | 4,200 | 21 |" in by_node[table.id]
    parent = next(n for n in tree.walk() if chart in n.nodes)
    assert "Exhibit 1 shows" in by_node[parent.id] and "![Exhibit" not in by_node[parent.id]
    assert lint_vault(vault).ok
    assert json.loads((vault / "raw" / "manifest.jsonl").read_text(encoding="utf-8").splitlines()[-1])["exhibits"] == 2


def test_pdf_images_become_page_exhibits(vault):
    (doc,) = ingest_all(vault, "jars-arithmetic.pdf")
    tree = DocumentTree.read(vault / "_meta" / "trees" / f"{doc}.json")
    (chart,) = [n for n in tree.walk() if n.kind == "exhibit"]
    assert chart.start == chart.end == 2 and chart.asset.endswith("page-2-image-1.png")
    assert (vault / chart.asset).is_file()
    assert "Image 1 on page 2" in chart.title
    assert lint_vault(vault).ok


def test_markdown_exhibits_and_tree_show(vault, capsys):
    (doc,) = ingest_all(vault, "jars-arithmetic.md")
    assert main(["tree", "show", str(vault), doc]) == 0
    out = capsys.readouterr().out
    assert "[exhibit] raw/fixture/" in out and "[exhibit] (table)" in out


# --- compile ------------------------------------------------------------------


def compiled(vault: Path, *names: str):
    ids = ingest_all(vault, *names)
    for doc in ids:
        tag_document(vault, doc, LabelFake(), spend=Spend(1.0, 2.0, 10.0))
    report = compile_unit(vault, UNIT, FormulaFake(), spend=Spend(5.0, 25.0, 5.0), note_budget_usd=1.0, commit=False)
    return ids, report


def test_compile_describes_each_exhibit_beside_its_link(vault):
    (doc,), report = compiled(vault, "jars-arithmetic.md")
    assert report.count("compiled") >= 1 and not any(r.missing_exhibits for r in report.results)
    notes = [parse_note(p.read_text(encoding="utf-8")) for p in sorted((vault / "outcomes").glob("*.md"))]
    sections = "\n".join(s.body for n in notes for s in n.sections if s.title == "Exhibits")
    assert sections, "at least one outcome received an exhibit"
    # `../`, because a note lives one level below the root and Obsidian
    # resolves an image link from the note's own folder, not from the vault.
    assert f"](../raw/fixture/{doc}-exhibits/jars-drift.png)" in sections
    assert "It shows exhibit 1" in sections
    assert "| Calendar | 10 | 4,200 | 21 |" in sections and "It shows exhibit 2" in sections
    assert lint_vault(vault).ok


def test_pdf_formulas_stay_unverified_until_the_parsed_source_arrives(vault, capsys):
    (pdf,), _ = compiled(vault, "jars-arithmetic.pdf")
    notes = {p.name: p.read_text(encoding="utf-8") for p in (vault / "outcomes").glob("*.md")}
    flagged = {name for name, text in notes.items() if UNVERIFIED in text}
    assert flagged, "formulas from a PDF text layer are marked"
    report = lint_vault(vault)
    assert report.ok and sum(n for _, n in report.unverified) >= 2
    assert main(["lint", str(vault)]) == 0
    assert "unverified formulas:" in capsys.readouterr().out

    ingest_all(vault, "jars-arithmetic.epub")
    for doc in [pdf] + [json.loads(l)["doc_id"] for l in (vault / "raw" / "manifest.jsonl").read_text(encoding="utf-8").splitlines()[1:]]:
        tag_document(vault, doc, LabelFake(), spend=Spend(1.0, 2.0, 10.0))
    compile_unit(vault, UNIT, FormulaFake(), spend=Spend(5.0, 25.0, 5.0), note_budget_usd=1.0, commit=False)
    notes = {p.name: p.read_text(encoding="utf-8") for p in (vault / "outcomes").glob("*.md")}
    still = {name: text.count(UNVERIFIED) for name, text in notes.items() if UNVERIFIED in text}
    assert not still, f"the ePub form clears the PDF flags: {still}"
    assert lint_vault(vault).unverified == []


def test_a_formula_the_passages_do_not_carry_is_marked(vault):
    class InventingFake(FormulaFake):
        def compile(self, request):
            response = super().compile(request)
            return CompileResponse(body=response.body.replace("## Links", "$$ E = mc^2 $$\n\n## Links"), cost_usd=0.05)

    ingest_all(vault, "jars-arithmetic.md")
    for line in (vault / "raw" / "manifest.jsonl").read_text(encoding="utf-8").splitlines():
        tag_document(vault, json.loads(line)["doc_id"], LabelFake(), spend=Spend(1.0, 2.0, 10.0))
    report = compile_unit(vault, UNIT, InventingFake(), spend=Spend(5.0, 25.0, 5.0), note_budget_usd=1.0, commit=False)
    assert all(r.unverified >= 1 for r in report.results if r.action == "compiled")
    text = next(p.read_text(encoding="utf-8") for p in (vault / "outcomes").glob("*.md") if "E = mc^2" in p.read_text(encoding="utf-8"))
    assert f"$$ E = mc^2 $$ {UNVERIFIED}" in text


def test_a_note_showing_an_image_that_does_not_exist_fails_lint(vault):
    compiled(vault, "jars-arithmetic.md")
    path = next(p for p in (vault / "outcomes").glob("*.md") if "jars-drift.png" in p.read_text(encoding="utf-8"))
    path.write_text(path.read_text(encoding="utf-8").replace("jars-drift.png", "gone.png"), encoding="utf-8")
    (problem,) = lint_vault(vault).problems
    assert "image link" in problem.message and "gone.png" in problem.message


# --- renderer, feed, package -------------------------------------------------------


def test_renderer_draws_formulas_without_tex(tmp_path):
    out = render_formulas([r"w_{i} = \frac{V_{i}}{\sum\limits_{j}V_{j}}", r"\sigma_p^2 = \sum_i w_i^2 \sigma_i^2"], tmp_path / "f.png")
    assert out.parsed and out.path.stat().st_size > 1000
    odd = render_formulas([r"\begin{matrix} a & b \end{matrix}"], tmp_path / "g.png")
    assert not odd.parsed and odd.path.is_file(), "unparseable LaTeX is drawn as source text, never dropped"


def test_feed_carries_an_image_and_the_latex_for_formula_and_exhibit_sides(vault, tmp_path):
    (doc,), _ = compiled(vault, "jars-arithmetic.md")
    # give one card an exhibit on its front
    note = next(p for p in (vault / "outcomes").glob("*.md") if "jars-drift.png" in p.read_text(encoding="utf-8"))
    note.write_text(note.read_text(encoding="utf-8").replace(
        "## Cards\n", f"## Cards\n\n```card\ntype: explain\nQ: What does this show? ![Exhibit 1](raw/fixture/{doc}-exhibits/jars-drift.png)\nA: Drift.\n```\n"), encoding="utf-8")
    assert compile_cards(vault).ok
    feed = export_feed(read_cards_json(vault), tmp_path / "feed", vault)
    assert feed.unparsed == [] and feed.missing_exhibits == []
    cards = json.loads(feed.path.read_text(encoding="utf-8"))
    calc = next(c for c in cards if c["type"] == "calc")
    assert calc["back_latex"].startswith("w_{i} = ") and calc["back_image"].startswith("media/formula-")
    assert calc["front_latex"] == "V_{i}" and calc["front_image"].startswith("media/formula-")
    exhibit = next(c for c in cards if c["type"] == "explain" and "Exhibit 1" in c["front"])
    assert exhibit["front_image"] == "media/jars-drift.png" and exhibit["back_image"] is None
    for c in cards:
        for side in ("front", "back"):
            if c[f"{side}_image"]:
                assert (tmp_path / "feed" / c[f"{side}_image"]).stat().st_size > 500
    assert not any(UNVERIFIED in (c["front"] + c["back"]) for c in cards)


def test_package_latex_by_default_and_images_on_the_switch(vault, tmp_path):
    (doc,), _ = compiled(vault, "jars-arithmetic.md")
    note = next(p for p in (vault / "outcomes").glob("*.md") if "jars-drift.png" in p.read_text(encoding="utf-8"))
    note.write_text(note.read_text(encoding="utf-8").replace(
        "## Cards\n", f"## Cards\n\n```card\ntype: explain\nQ: What does this show? ![Exhibit 1](raw/fixture/{doc}-exhibits/jars-drift.png)\nA: Drift.\n```\n"), encoding="utf-8")
    compile_cards(vault)
    cards = read_cards_json(vault)
    latex = export_apkg(cards, tmp_path / "latex.apkg", read_taxonomy(vault), root=vault)
    seen = inspect_apkg(latex.path)
    assert any("\\(V_{i}\\)" in f for f in seen["fields"]) and seen["media"] == ["jars-drift.png"]
    assert any('<img src="jars-drift.png">' in f for f in seen["fields"])
    images = export_apkg(cards, tmp_path / "images.apkg", read_taxonomy(vault), root=vault, images=True)
    seen = inspect_apkg(images.path)
    assert not any("\\(" in f or "\\[" in f for f in seen["fields"])
    assert any(m.startswith("formula-") for m in seen["media"]) and "jars-drift.png" in seen["media"]
    assert images.unparsed == []
    assert inspect_apkg(latex.path)["guids"] == seen["guids"]


def test_cli_export_feed_and_images(vault, tmp_path, capsys):
    compiled(vault, "jars-arithmetic.md")
    assert main(["cards", "compile", str(vault)]) == 0
    assert main(["cards", "export", str(vault), "--feed", str(tmp_path / "feed"), "--apkg", str(tmp_path / "w.apkg"), "--images"]) == 0
    out = capsys.readouterr().out
    assert "image(s)." in out and "with formulas as images" in out
    assert (tmp_path / "feed" / "cards.json").is_file()


# -- Re-deciding the marks without a model ----------------------------------
#
# What counts as an unverified formula is a rule, and it has been amended
# twice. Without `reverify`, an amendment reaches the notes only by paying for
# a recompile, which spends a model's judgement to change a comment.


def test_reverify_after_a_compile_changes_nothing(vault):
    """Compile applies the current rule, so re-applying it is a no-op. This is
    the test that fails if the two ever decide the mark differently."""
    from textbook.compile import reverify_unit

    compiled(vault, "jars-arithmetic.md")
    report = reverify_unit(vault, UNIT)
    assert report.changed == []
    assert report.unchanged >= 1


def test_a_stale_mark_is_cleared_and_the_frontmatter_is_left_alone(vault):
    """The owner's `status: reviewed` must survive: re-deciding a comment is
    not a reason to make a studied note look unstudied."""
    from textbook.compile import reverify_unit
    from textbook.notes import parse_note

    compiled(vault, "jars-arithmetic.md")
    path = next(
        p for p in sorted((vault / "outcomes").glob("*.md")) if "$$" in p.read_text(encoding="utf-8")
    )
    text = path.read_text(encoding="utf-8")
    before = text.split("---")[1]
    # A mark left by an older, stricter rule on a formula the passages carry.
    note = parse_note(text)
    formula = next(f for f in find(note.body) if f.display and f.verified)
    stale = text.replace(
        text[text.index("$$", text.index(formula.latex) - 3):][: len(formula.latex) + 6],
        f"$$ {formula.latex} $$ {UNVERIFIED}",
        1,
    )
    path.write_text(stale, encoding="utf-8")
    assert UNVERIFIED in path.read_text(encoding="utf-8")

    report = reverify_unit(vault, UNIT)
    after = path.read_text(encoding="utf-8")
    assert (path.stem, 1, 0) in [(o, b, a) for o, b, a in report.changed]
    assert UNVERIFIED not in after
    assert after.split("---")[1] == before, "frontmatter byte for byte"


def test_swap_body_keeps_the_frontmatter_and_replaces_the_rest():
    from textbook.compile import swap_body

    text = "---\ntype: outcome\nstatus: reviewed\n---\n\nold body\n"
    out = swap_body(text, "new body")
    assert out == "---\ntype: outcome\nstatus: reviewed\n---\n\nnew body\n"


# -- An exhibit link has to resolve from the note ---------------------------
#
# Five modules were compiled with every exhibit link written from the vault
# root. Lint passed them, because lint resolved from the root too; Obsidian
# resolves from the note's own folder and printed the path as a missing-file
# message where each picture should have been. A validator that resolves a
# link differently from the reader is not checking the thing that matters.


def test_an_exhibit_link_is_repointed_at_the_file_from_the_note(vault):
    from textbook.compile import note_relative_images

    assert note_relative_images("![Exhibit 2](raw/book/d-exhibits/x.png)") == (
        "![Exhibit 2](../raw/book/d-exhibits/x.png)"
    )


def test_a_link_that_is_already_relative_is_left_alone():
    from textbook.compile import note_relative_images

    for already in ("![a](../raw/book/d/x.png)", "![a](https://example.com/x.png)", "![a](exhibits/x.png)"):
        assert note_relative_images(already) == already


def test_lint_refuses_a_link_that_resolves_only_from_the_vault_root(vault):
    """The exact shape of the bug: the file is there, the path is wrong."""
    compiled(vault, "jars-arithmetic.md")
    path = next(
        p for p in sorted((vault / "outcomes").glob("*.md")) if "](../raw/" in p.read_text(encoding="utf-8")
    )
    good = path.read_text(encoding="utf-8")
    assert lint_vault(vault).ok

    path.write_text(good.replace("](../raw/", "](raw/"), encoding="utf-8")
    report = lint_vault(vault)
    assert not report.ok
    assert any("does not resolve" in p.message for p in report.problems)
    assert any("from the vault root but not from the note" in p.message for p in report.problems)
