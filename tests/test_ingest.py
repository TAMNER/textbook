"""`textbook ingest`, first half: capture, tree, chunks. Twice is once."""

import json
from pathlib import Path

import pytest

from textbook.cli import main
from textbook.ingest import IngestError, ingest, read_manifest
from textbook.lint import lint_vault

FIXTURES = Path(__file__).parent / "fixtures"
READINGS = FIXTURES / "readings"
MD = READINGS / "allocating-jars.md"
PDF = READINGS / "allocating-jars.pdf"
CANNED = json.loads((READINGS / "allocating-jars.pageindex.json").read_text(encoding="utf-8"))
UNIT = "L3-SM-01"


def fake_runner(pdf, model):
    assert pdf == PDF and model == "fake/model"
    return CANNED


@pytest.fixture
def vault(tmp_path):
    root = tmp_path / "v"
    assert main(["init", str(root)]) == 0
    assert main(["taxonomy", "load", str(root), str(FIXTURES / "smoke-outline.txt"), "--format", "syllabus"]) == 0
    return root


def files(root: Path) -> set[str]:
    return {str(p.relative_to(root)) for p in root.rglob("*") if p.is_file() and ".gitkeep" not in p.name}


def test_markdown_ingest_writes_raw_tree_chunks_and_manifest(vault, capsys):
    assert main(["ingest", str(vault), str(MD), "--unit", UNIT, "--source", "fixture"]) == 0
    out = capsys.readouterr().out
    (entry,) = read_manifest(vault)
    doc = entry["doc_id"]
    assert doc.startswith("allocating-jars-") and len(doc) == len("allocating-jars-") + 8
    assert entry["unit"] == UNIT and entry["source"] == "fixture" and entry["format"] == "markdown"
    assert entry["adapter"] == "headings" and entry["nodes"] == 14 and entry["chunks"] >= 14
    assert (vault / entry["original"]).read_bytes() == MD.read_bytes()
    assert (vault / entry["text"]).read_text(encoding="utf-8") == MD.read_text(encoding="utf-8")
    assert entry["original"] != entry["text"], "the original is never overwritten by its extracted text"
    assert (vault / "_meta" / "trees" / f"{doc}.json").is_file()
    assert (vault / "_meta" / "chunks" / f"{doc}.jsonl").is_file()
    assert f"{doc}: captured" in out


def test_ingesting_twice_writes_one_text_and_one_manifest_line(vault, capsys):
    main(["ingest", str(vault), str(MD), "--unit", UNIT, "--source", "fixture"])
    before = {p: (vault / p).read_bytes() for p in files(vault)}
    assert main(["ingest", str(vault), str(MD), "--unit", UNIT, "--source", "fixture"]) == 0
    assert "already ingested" in capsys.readouterr().out
    assert {p: (vault / p).read_bytes() for p in files(vault)} == before
    assert len(read_manifest(vault)) == 1
    assert len(list((vault / "raw" / "fixture").glob("*.text.md"))) == 1


def test_same_content_under_another_name_is_still_a_duplicate(vault, tmp_path):
    copy = tmp_path / "renamed.md"
    copy.write_bytes(MD.read_bytes())
    ingest(vault, MD, unit=UNIT, source="fixture")
    report = ingest(vault, copy, unit=UNIT, source="fixture")
    assert report.skipped and len(read_manifest(vault)) == 1


def test_pdf_ingest_through_the_injected_runner(vault):
    report = ingest(vault, PDF, unit=UNIT, source="fixture", model="fake/model", runner=fake_runner)
    assert not report.skipped and report.node_count == 14 and report.chunk_count >= 6
    tree = json.loads(report.tree.read_text(encoding="utf-8"))
    assert tree["adapter"] == "pageindex" and tree["range_kind"] == "page"
    assert (vault / "raw" / "fixture" / f"{report.doc_id}.pdf").read_bytes() == PDF.read_bytes()
    assert (vault / "raw" / "fixture" / f"{report.doc_id}.text.md").read_text(encoding="utf-8").startswith("<!-- page 1 -->")
    assert lint_vault(vault).ok


def test_pdf_without_a_model_is_refused(vault, capsys):
    assert main(["ingest", str(vault), str(PDF), "--unit", UNIT, "--source", "fixture"]) == 1
    assert "needs --model" in capsys.readouterr().err
    assert not (vault / "raw" / "manifest.jsonl").exists()


def test_pageindex_page_past_the_end_is_clipped_with_a_warning(vault):
    over = json.loads(json.dumps(CANNED))
    over["structure"][-1]["end_index"] = 9
    report = ingest(vault, PDF, unit=UNIT, source="fixture", model="m", runner=lambda p, m: over)
    assert report.warnings and "clipped" in report.warnings[0]
    assert json.loads(report.tree.read_text(encoding="utf-8"))["nodes"][-1]["end"] == 6


@pytest.mark.parametrize(
    "kwargs, reason",
    [
        (dict(unit="L3-SM-09", source="fixture"), "not in the taxonomy"),
        (dict(unit=UNIT, source="Second Notes"), "short lower-case token"),
    ],
)
def test_bad_arguments_are_refused_before_anything_is_written(vault, kwargs, reason):
    before = files(vault)
    with pytest.raises(IngestError, match=reason):
        ingest(vault, MD, **kwargs)
    assert files(vault) == before


def test_unsupported_format_is_refused(vault, tmp_path):
    odd = tmp_path / "r.xyz"
    odd.write_text("x", encoding="utf-8")
    with pytest.raises(IngestError, match="unsupported format"):
        ingest(vault, odd, unit=UNIT, source="fixture")


def test_vault_without_taxonomy_is_refused(tmp_path):
    root = tmp_path / "v"
    main(["init", str(root)])
    with pytest.raises(IngestError, match="no taxonomy"):
        ingest(root, MD, unit=UNIT, source="fixture")


def test_tree_show_prints_sections_and_a_node(vault, capsys):
    report = ingest(vault, MD, unit=UNIT, source="fixture")
    assert main(["tree", "show", str(vault), report.doc_id]) == 0
    out = capsys.readouterr().out
    assert "0001  Allocating a Made-Up Portfolio  [l.1-" in out
    assert "0007  2.2 Uncertainty about the horizon" in out
    assert main(["tree", "show", str(vault), report.doc_id, "0007"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("0007  2.2 Uncertainty about the horizon  [lines ")
    assert "When she does not know when the money will be needed" in out
    assert main(["tree", "show", str(vault), report.doc_id, "9999"]) == 1
    assert main(["tree", "show", str(vault), "nope"]) == 1


def test_lint_validates_trees_and_chunks(vault, capsys):
    report = ingest(vault, MD, unit=UNIT, source="fixture")
    assert main(["lint", str(vault)]) == 0
    out = capsys.readouterr().out
    assert "raw: tree 1  chunk" in out
    tree = json.loads(report.tree.read_text(encoding="utf-8"))
    tree["nodes"][0]["nodes"][0]["end"] = 10_000
    report.tree.write_text(json.dumps(tree), encoding="utf-8")
    (problem,) = lint_vault(vault).problems
    assert problem.path == report.tree and "outside its parent" in problem.message


def test_lint_reports_a_tree_whose_text_or_unit_is_missing(vault):
    report = ingest(vault, MD, unit=UNIT, source="fixture")
    report.text.unlink()
    problems = lint_vault(vault).problems
    assert any("does not exist under raw" in p.message for p in problems)


def test_lint_reports_a_chunk_naming_a_node_the_tree_lacks(vault):
    report = ingest(vault, MD, unit=UNIT, source="fixture")
    lines = report.chunks.read_text(encoding="utf-8").splitlines()
    lines[0] = lines[0].replace('"node_id": "0001"', '"node_id": "0099"')
    report.chunks.write_text("\n".join(lines) + "\n", encoding="utf-8")
    (problem,) = lint_vault(vault).problems
    assert "which the tree lacks" in problem.message


def test_lint_reports_a_bad_manifest_line(vault):
    ingest(vault, MD, unit=UNIT, source="fixture")
    with (vault / "raw" / "manifest.jsonl").open("a", encoding="utf-8") as handle:
        handle.write("not json\n")
    (problem,) = lint_vault(vault).problems
    assert "line 2: not a manifest entry" in problem.message


def test_markdown_original_is_kept_verbatim_beside_the_tidied_text(vault, tmp_path):
    messy = tmp_path / "messy.md"
    messy.write_bytes(b"# T\r\n\r\n\r\n\r\nBody  \r\n")
    report = ingest(vault, messy, unit=UNIT, source="fixture")
    assert report.original.read_bytes() == messy.read_bytes()
    assert report.text.read_text(encoding="utf-8") == "# T\n\nBody\n"
