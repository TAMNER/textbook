"""`textbook lint` walks a vault and refuses to be quiet about a bad note.

The fixture vault under tests/fixtures/vault is hand-written and invented;
nothing in it comes from any real curriculum. It must lint clean, and each
failure mode below is built on top of a copy of it in a temporary directory.
"""

import shutil
from pathlib import Path

import pytest

from textbook.cli import main
from textbook.lint import lint_vault

FIXTURE = Path(__file__).parent / "fixtures" / "vault"


@pytest.fixture
def vault(tmp_path):
    root = tmp_path / "vault"
    shutil.copytree(FIXTURE, root)
    return root


def outcome(root: Path, name: str = "L3-NAV-01a") -> Path:
    return root / "outcomes" / f"{name}.md"


def test_fixture_lints_clean():
    report = lint_vault(FIXTURE)
    assert report.problems == []
    assert dict(report.counts) == {"outcome": 3, "unit": 1, "concept": 1, "query": 1, "card": 5}


def test_cli_prints_counts_by_type_and_exits_zero(capsys):
    assert main(["lint", str(FIXTURE)]) == 0
    out = capsys.readouterr().out
    assert "outcome 3" in out and "unit 1" in out and "concept 1" in out and "card 5" in out


def test_sixth_link_fails_with_path_and_reason(vault, capsys):
    path = outcome(vault)  # already carries two links; four more makes six
    links = "\n".join(f"- [[Note {i}]] — see-also: because {i}" for i in range(4))
    path.write_text(path.read_text(encoding="utf-8").replace("## Links\n", f"## Links\n{links}\n"), encoding="utf-8")
    assert main(["lint", str(vault)]) == 1
    out = capsys.readouterr().out
    assert "INVALID  outcomes/L3-NAV-01a.md: 6 links" in out


def test_link_without_relation_fails(vault):
    path = outcome(vault)
    path.write_text(path.read_text(encoding="utf-8").replace("## Links\n", "## Links\n- [[Tidal stream]] — just because\n"), encoding="utf-8")
    (problem,) = lint_vault(vault).problems
    assert problem.path == path and "malformed link line" in problem.message


def test_unknown_note_type_fails(vault):
    path = outcome(vault)
    path.write_text(path.read_text(encoding="utf-8").replace("type: outcome", "type: atom"), encoding="utf-8")
    (problem,) = lint_vault(vault).problems
    assert "unknown note type 'atom'" in problem.message


def test_missing_required_section_fails(vault):
    path = outcome(vault)
    path.write_text(path.read_text(encoding="utf-8").replace("## Key points", "## Notes"), encoding="utf-8")
    (problem,) = lint_vault(vault).problems
    assert "unknown section" in problem.message and "Notes" in problem.message
    path.write_text(path.read_text(encoding="utf-8").replace("## Notes\n", ""), encoding="utf-8")
    (problem,) = lint_vault(vault).problems
    assert "missing required section(s): Key points" in problem.message


def test_malformed_card_block_fails_with_line(vault):
    path = outcome(vault)
    path.write_text(path.read_text(encoding="utf-8").replace("type: cloze", "type: riddle"), encoding="utf-8")
    (problem,) = lint_vault(vault).problems
    assert "unknown type 'riddle'" in problem.message and "card at line" in problem.message


def test_card_outside_cards_section_fails(vault):
    path = outcome(vault)
    path.write_text(path.read_text(encoding="utf-8").replace(
        "## Key points\n", "## Key points\n\n```card\ntype: basic\nQ: q\nA: a\n```\n"
    ), encoding="utf-8")
    (problem,) = lint_vault(vault).problems
    assert "outside the Cards section" in problem.message


def test_note_in_the_wrong_directory_fails(vault):
    src = outcome(vault, "L3-NAV-01c")
    src.rename(vault / "concepts" / "L3-NAV-01c.md")
    (problem,) = lint_vault(vault).problems
    assert "outcome note in concepts/" in problem.message


def test_id_named_note_must_be_named_by_its_id(vault):
    outcome(vault, "L3-NAV-01c").rename(outcome(vault, "departure-time"))
    (problem,) = lint_vault(vault).problems
    assert "named 'departure-time' but its id is 'L3-NAV-01c'" in problem.message


def test_names_every_offending_file_not_just_the_first(vault):
    outcome(vault, "L3-NAV-01a").write_text("no frontmatter\n", encoding="utf-8")
    outcome(vault, "L3-NAV-01b").write_text("---\ntype: outcome\n---\n", encoding="utf-8")
    assert {p.path.name for p in lint_vault(vault).problems} == {"L3-NAV-01a.md", "L3-NAV-01b.md"}


def test_readme_inside_a_typed_directory_is_prose(vault):
    (vault / "outcomes" / "README.md").write_text("# outcomes\n\nProse.\n", encoding="utf-8")
    assert lint_vault(vault).problems == []


def test_tooling_and_raw_are_not_linted_but_queries_are(vault):
    (vault / ".cfa").mkdir()
    (vault / ".cfa" / "bad.md").write_text("---\ntype: outcome\n---\n", encoding="utf-8")
    (vault / "raw" / "bad.md").write_text("---\ntype: outcome\n---\n", encoding="utf-8")
    assert lint_vault(vault).problems == []
    (vault / "queries" / "answer.md").write_text("# An answer\n\nProse without the query contract.\n", encoding="utf-8")
    (problem,) = lint_vault(vault).problems
    assert problem.path.name == "answer.md" and "no frontmatter" in problem.message


def test_two_vaults_in_one_process(vault, tmp_path):
    """The root is a parameter, never a global: linting one vault must not
    colour the next."""
    other = tmp_path / "other"
    shutil.copytree(FIXTURE, other)
    outcome(other).write_text("broken\n", encoding="utf-8")
    assert lint_vault(vault).ok
    assert not lint_vault(other).ok
    assert lint_vault(vault).ok
    assert main(["lint", str(other)]) == 1 and main(["lint", str(vault)]) == 0


def test_warnings_do_not_fail_lint(vault, capsys):
    path = outcome(vault)
    path.write_text(path.read_text(encoding="utf-8").replace("## Links\n", "## Links\n- [[Other]] — rhymes-with: no\n"), encoding="utf-8")
    assert main(["lint", str(vault)]) == 0
    assert "rhymes-with" in capsys.readouterr().out


def test_missing_vault_is_a_usage_error(tmp_path):
    assert main(["lint", str(tmp_path / "nowhere")]) == 2


# --- orphans and dangling links ------------------------------------------------


def test_fixture_has_no_orphans_or_dangling_links():
    report = lint_vault(FIXTURE)
    assert report.dangling == [] and report.orphans == []


def test_dangling_links_are_listed_with_their_note(vault, capsys):
    path = outcome(vault, "L3-NAV-01c")
    text = path.read_text(encoding="utf-8").replace("## Links\n", "## Links\n- [[Leeway]] — see-also: not written yet\n")
    text = text.replace("## In plain words\n", "## In plain words\n\nSee [[Set and drift]].\n")
    path.write_text(text, encoding="utf-8")
    main(["index", str(vault)])  # the body changed, so the index's summary line did too
    report = lint_vault(vault)
    assert report.problems == []
    assert report.dangling == [(path, "Leeway"), (path, "Set and drift")]
    assert main(["lint", str(vault)]) == 0
    out = capsys.readouterr().out
    assert "warning  outcomes/L3-NAV-01c.md: dangling link [[Leeway]]: no such note" in out
    assert "links: 2 dangling  0 orphan concept(s)" in out


def test_orphan_concepts_are_listed(vault, capsys):
    orphan = vault / "concepts" / "Leeway.md"
    orphan.write_text("---\ntype: concept\nlevels: [3]\n---\n\n## Level 3\n\nNobody links here.\n\n## Links\n", encoding="utf-8")
    report = lint_vault(vault)
    assert report.orphans == [orphan]
    assert (vault / "concepts" / "Tidal stream.md") not in report.orphans  # linked from an outcome
    main(["lint", str(vault)])
    out = capsys.readouterr().out
    assert "warning  concepts/Leeway.md: orphan concept: no note links to it" in out
    assert "1 orphan concept(s)" in out


def test_a_link_to_an_invalid_note_is_not_dangling(vault):
    (vault / "concepts" / "Tidal stream.md").write_text("---\ntype: concept\nlevels: []\n---\n", encoding="utf-8")
    report = lint_vault(vault)
    assert any("Tidal stream" in str(p.path) for p in report.problems)
    assert report.dangling == []


def test_a_link_to_itself_does_not_rescue_an_orphan(vault):
    orphan = vault / "concepts" / "Leeway.md"
    orphan.write_text(
        "---\ntype: concept\nlevels: [3]\n---\n\n## Level 3\n\nSee [[Leeway]].\n\n## Links\n"
    , encoding="utf-8")
    assert lint_vault(vault).orphans == [orphan]
