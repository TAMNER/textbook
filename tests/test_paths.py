"""Vault-relative paths are POSIX, on every platform.

A vault is a git repository that moves between machines: the owner's Windows
PC, a remote Linux container, and Obsidian on either. Every path the tooling
writes *into content* — the tree's `text`, the manifest, the exhibit links
substituted into the extracted text, the `note` field of the canonical card
list — is read back somewhere other than where it was written, and Obsidian
resolves an image link by forward slash only. `str()` on a `WindowsPath`
yields backslashes, so the rule is `as_posix()` wherever a path becomes
content.

The value assertions below pass on Linux whether the rule is kept or not,
which is how the gap survived Phase 1: nothing ran on Windows until the first
session on the PC. They bite on the owner's machine and nowhere else, so the
last two tests here check the rule instead of the output and fail on every
platform.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path, PureWindowsPath

import pytest

from textbook.cardlist import compile_cards
from textbook.cli import main
from textbook.ingest import ingest, read_manifest
from textbook.tree import DocumentTree, tree_path

FIXTURES = Path(__file__).parent / "fixtures"
READINGS = FIXTURES / "readings"
UNIT = "L3-SM-01"


@pytest.fixture()
def vault(tmp_path):
    root = tmp_path / "v"
    main(["init", str(root)])
    main(["taxonomy", "load", str(root), str(FIXTURES / "smoke-outline.txt"), "--format", "syllabus"])
    main(["index", str(root)])
    return root


@pytest.fixture()
def ingested(vault):
    # Markdown, so the heading parser builds the tree and no model is needed.
    doc = ingest(vault, READINGS / "jars-arithmetic.md", unit=UNIT, source="fixture").doc_id
    return vault, doc


def assert_posix(value: str, what: str) -> None:
    assert "\\" not in value, f"{what} carries a backslash: {value!r}"


def test_the_tree_names_its_text_with_forward_slashes(ingested):
    vault, doc = ingested
    tree = DocumentTree.read(tree_path(vault, doc))
    assert_posix(tree.text, "tree.text")
    assert (vault / tree.text).exists(), "the recorded text path must resolve"


def test_the_manifest_records_forward_slashes(ingested):
    vault, doc = ingested
    (line,) = [entry for entry in read_manifest(vault) if entry["doc_id"] == doc]
    for key in ("original", "text"):
        assert_posix(line[key], f"manifest {key}")
        assert (vault / line[key]).exists(), f"manifest {key} must resolve"


def test_exhibit_links_in_the_extracted_text_are_posix(ingested):
    vault, doc = ingested
    text = (vault / "raw" / "fixture" / f"{doc}.text.md").read_text(encoding="utf-8")
    links = [line for line in text.splitlines() if line.lstrip().startswith("![")]
    assert links, "the fixture carries an exhibit image"
    for link in links:
        assert_posix(link, "exhibit link")


def test_exhibit_nodes_point_at_a_posix_asset(ingested):
    vault, doc = ingested
    tree = DocumentTree.read(tree_path(vault, doc))
    assets = [node.asset for node in tree.walk() if node.asset]
    assert assets, "the fixture carries an exhibit node"
    for asset in assets:
        assert_posix(asset, "exhibit asset")
        assert (vault / asset).exists(), f"{asset} must resolve"


def test_the_card_list_names_notes_with_forward_slashes(vault):
    note = vault / "outcomes" / "L3-SM-01a.md"
    note.write_text(
        note.read_text(encoding="utf-8").replace(
            "\n## Navigation\n", "\n```card\ntype: basic\nQ: What is a jar?\nA: A bucket with a name.\n```\n\n## Navigation\n"
        ),
        encoding="utf-8",
    )
    report = compile_cards(vault, write=True)
    assert not report.problems, report.problems
    cards = json.loads((vault / "_build" / "cards.json").read_text(encoding="utf-8"))
    assert cards, "the note carries a card"
    for card in cards:
        assert_posix(card["note"], "card note path")
        assert (vault / card["note"]).exists(), f"{card['note']} must resolve"


def test_as_posix_is_what_separates_the_two_spellings():
    """The rule, stated where no platform can make it vacuous."""
    windows = PureWindowsPath("raw") / "book" / "doc.text.md"
    assert str(windows) == r"raw\book\doc.text.md"
    assert windows.as_posix() == "raw/book/doc.text.md"


def test_every_relative_to_in_the_package_is_converted_with_as_posix():
    """Read the code, not its output, so a revert fails in a Linux container.

    Every `relative_to()` in the package is the start of a vault-relative path,
    and every vault-relative path the tooling produces ends up in content. The
    assertions above cannot catch a revert to `str()` where the separator is
    already a forward slash; this one can.
    """
    package = Path(__file__).resolve().parents[1] / "textbook"
    modules = sorted(package.glob("*.py"))
    assert modules, "the package must have modules to scan"
    offenders = []
    seen = 0
    for module in modules:
        tree = ast.parse(module.read_text(encoding="utf-8"), filename=str(module))
        wrapped = {
            id(node.func.value)
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "as_posix"
            and isinstance(node.func.value, ast.Call)
        }
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "relative_to"
            ):
                seen += 1
                if id(node) not in wrapped:
                    offenders.append(f"textbook/{module.name}:{node.lineno}")
    assert seen, "the scan must find the relative_to() calls it guards"
    assert not offenders, (
        "relative_to() without .as_posix() writes backslashes into content on "
        "Windows: " + ", ".join(offenders)
    )
