"""`textbook taxonomy load`: an outline in, the schema and the skeleton out.

Every test runs a command over a temporary vault and asserts on the files
that result — what exists, what validates, what is unchanged.
"""

import hashlib
import shutil
from pathlib import Path

import pytest

from textbook.cli import main
from textbook.index import CONCEPTS_PATH, INDEX_PATH, level_shard_path, render_index
from textbook.layout import init_vault
from textbook.lint import lint_vault
from textbook.load import load_outline
from textbook.notes import parse_note
from textbook.outline import OutlineError
from textbook.outline_syllabus import LABELS as SUBJECT_LABELS
from textbook.outline_syllabus import SUBJECT
from textbook.taxonomy import TAXONOMY_PATH, TaxonomyError, read_taxonomy

FIXTURES = Path(__file__).parent / "fixtures"
SMOKE = FIXTURES / "smoke-outline.txt"
TINY = FIXTURES / "tiny-generic-outline.txt"
VAULT_FIXTURE = FIXTURES / "vault"
VAULT_OUTLINE = FIXTURES / "vault-outline.txt"


def snapshot(root: Path) -> dict[str, str]:
    """Every file under the vault with a hash of its bytes."""
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def _listing(path: Path) -> list[str]:
    """The catalogue lines of a generated file, without its header prose."""
    return [
        line for line in path.read_text(encoding="utf-8").splitlines()
        if line.startswith(("- ", "  - ", "    - "))
    ]


@pytest.fixture
def vault(tmp_path):
    root = tmp_path / "vault"
    init_vault(root)
    return root


@pytest.fixture
def loaded(vault):
    load_outline(vault, SMOKE, "syllabus")
    return vault


# --- the smoke outline -------------------------------------------------------


def test_load_writes_taxonomy_index_unit_and_outcome_notes(vault):
    result = load_outline(vault, SMOKE, "syllabus")
    assert (vault / TAXONOMY_PATH).is_file()
    assert (vault / INDEX_PATH).is_file()
    assert (vault / "units" / "L3-SM-01.md").is_file()
    outcomes = sorted(p.name for p in (vault / "outcomes").glob("*.md"))
    assert outcomes == ["L3-SM-01a.md", "L3-SM-01b.md", "L3-SM-01c.md", "L3-SM-01d.md"]
    assert len(result.created) == 5 and result.changed


def test_skeleton_outcome_note_is_empty_and_carries_the_taxonomy_facts(loaded):
    note = parse_note((loaded / "outcomes" / "L3-SM-01b.md").read_text(encoding="utf-8"))
    assert note.type == "outcome" and note.meta.status == "empty"
    assert note.meta.unit == "[[L3-SM-01]]" and note.meta.level == 3 and note.meta.year == 2027
    assert note.meta.pathway == "portfolio-management"
    assert note.meta.statement.startswith("explain why the size of the rainy-day jar")
    assert [s.title for s in note.sections] == ["In plain words", "Key points", "Links", "Cards", "Navigation"]
    assert note.links == [] and note.cards == []


def test_skeleton_unit_note_lists_its_outcomes_in_order(loaded):
    note = parse_note((loaded / "units" / "L3-SM-01.md").read_text(encoding="utf-8"))
    assert note.meta.outcomes == ["L3-SM-01a", "L3-SM-01b", "L3-SM-01c", "L3-SM-01d"]
    assert note.meta.title == "Allocating a Made-Up Portfolio" and note.meta.topic == "SM"
    assert note.meta.sources == []


def test_loaded_vault_lints_clean_with_every_outcome_empty(loaded):
    report = lint_vault(loaded)
    assert report.problems == []
    assert dict(report.counts) == {"outcome": 4, "unit": 1, "card": 0}
    (row,) = report.coverage
    assert row.unit_id == "L3-SM-01" and row.label == SUBJECT_LABELS.unit
    assert (row.counts["empty"], row.counts["draft"], row.counts["reviewed"], row.missing) == (4, 0, 0, 0)


def test_the_root_index_is_levels_and_topics_and_points_at_the_shards(loaded):
    """The root is read on every question, so it carries no outcome line:
    a level, its topics, and where to go next."""
    lines = _listing(loaded / INDEX_PATH)
    assert lines[0].startswith("- Level 3 — Level III (2027) · empty 4")
    assert lines[0].endswith("→ [[index-L3]]")
    assert lines[1] == "  - Topic SM — Smoke Topic · 1 learning module(s) · empty 4 · draft 0 · reviewed 0"
    assert lines[2] == "- Concepts · 0 note(s) → [[index-concepts]]"
    assert "[[L3-SM-01a]]" not in (loaded / INDEX_PATH).read_text(encoding="utf-8")


def test_a_level_shard_is_topic_unit_outcome(loaded):
    lines = _listing(loaded / level_shard_path(3))
    assert lines[0] == "- Topic SM — Smoke Topic"
    assert lines[1].startswith("  - Learning module [[L3-SM-01]] — Allocating a Made-Up Portfolio")
    assert lines[2].startswith(f"    - {SUBJECT_LABELS.outcome} [[L3-SM-01a]] · empty · describe how")
    assert lines[5].startswith(f"    - {SUBJECT_LABELS.outcome} [[L3-SM-01d]] · empty ·")
    assert len(lines) == 6
    assert _listing(loaded / CONCEPTS_PATH) == ["- (none yet)"]


def test_a_second_level_gets_a_shard_of_its_own(loaded):
    """One shard per level: a question about one level never loads another's
    catalogue, which is the whole point of sharding."""
    more = loaded.parent / "level-one.txt"
    more.write_text(
        "year: 2024\nlevel: I\ntopic SM: Smoke Topic\n"
        "module 1: An Invented First-Level Module\na. one thing\n"
    , encoding="utf-8")
    load_outline(loaded, more, "syllabus")

    assert sorted(p.name for p in loaded.glob("index*.md")) == [
        "index-L1.md", "index-L3.md", "index-concepts.md", "index.md",
    ]
    first = (loaded / level_shard_path(1)).read_text(encoding="utf-8")
    third = (loaded / level_shard_path(3)).read_text(encoding="utf-8")
    assert "[[L1-SM-01a]]" in first and "[[L3-SM-01a]]" not in first
    assert "[[L3-SM-01a]]" in third and "[[L1-SM-01a]]" not in third
    root = _listing(loaded / INDEX_PATH)
    assert root[0].startswith("- Level 1 — Level I (2024)") and root[2].startswith("- Level 3")


def test_a_shard_whose_level_has_gone_is_removed(loaded):
    """A shard is generated and not a note: the never-delete rule protects a
    filename that is an identity, and this file's contents are derived."""
    assert (loaded / level_shard_path(3)).is_file()
    assert main(["taxonomy", "load", str(loaded), str(TINY), "--format", "generic", "--replace"]) == 0
    assert main(["index", str(loaded)]) == 0

    assert not (loaded / level_shard_path(3)).exists()
    assert (loaded / level_shard_path(1)).is_file()


def test_loading_the_same_outline_again_changes_nothing(loaded):
    before = snapshot(loaded)
    result = load_outline(loaded, SMOKE, "syllabus")
    assert not result.changed and result.created == []
    assert snapshot(loaded) == before


def test_a_second_load_never_touches_an_edited_note(loaded):
    path = loaded / "outcomes" / "L3-SM-01a.md"
    edited = path.read_text(encoding="utf-8").replace("status: empty", "status: draft").replace(
        "## In plain words\n", "## In plain words\n\nTwo jars.\n"
    ).replace("## Key points\n", "## Key points\n\n- One.\n")
    path.write_text(edited, encoding="utf-8")
    main(["index", str(loaded)])
    before = snapshot(loaded)
    load_outline(loaded, SMOKE, "syllabus")
    assert snapshot(loaded) == before
    assert "· draft ·" in (loaded / level_shard_path(3)).read_text(encoding="utf-8")


# --- the generic outline -----------------------------------------------------


def test_generic_outline_produces_the_same_shapes_with_its_own_labels(vault):
    load_outline(vault, TINY, "generic")
    assert sorted(p.name for p in (vault / "units").glob("*.md")) == ["L1-NAV-01.md", "L1-NAV-02.md"]
    assert sorted(p.name for p in (vault / "outcomes").glob("*.md")) == [
        "L1-NAV-01a.md", "L1-NAV-01b.md", "L1-NAV-02a.md"
    ]
    note = parse_note((vault / "outcomes" / "L1-NAV-02a.md").read_text(encoding="utf-8"))
    assert note.meta.status == "empty" and note.meta.year == 2026 and note.meta.pathway is None
    assert "- Course 1 — Day Skipper (2026)" in (vault / INDEX_PATH).read_text(encoding="utf-8")
    shard = (vault / level_shard_path(1)).read_text(encoding="utf-8")
    assert "- Section NAV — Navigation" in shard
    assert "  - Lesson [[L1-NAV-01]] — Tides" in shard
    assert "    - Objective [[L1-NAV-01a]] · empty · work out the height" in shard
    report = lint_vault(vault)
    assert report.ok and [r.label for r in report.coverage] == ["Lesson", "Lesson"]


def test_nothing_from_the_subject_loader_leaks_into_a_generic_vault(vault):
    load_outline(vault, TINY, "generic")
    texts = " ".join(p.read_text(encoding="utf-8") for p in vault.rglob("*") if p.is_file() and p.suffix in (".md", ".json"))
    assert "Learning module" not in texts and "pathway: portfolio" not in texts
    assert "Coastal navigation" in (vault / TAXONOMY_PATH).read_text(encoding="utf-8")


# --- refusals ----------------------------------------------------------------


def test_malformed_outline_fails_with_its_line_and_writes_nothing(vault, tmp_path, capsys):
    bad = tmp_path / "bad.txt"
    bad.write_text(SMOKE.read_text(encoding="utf-8").replace("c. contrast", "d. contrast"), encoding="utf-8")
    before = snapshot(vault)
    with pytest.raises(OutlineError) as excinfo:
        load_outline(vault, bad, "syllabus")
    assert excinfo.value.line_no == 11
    assert snapshot(vault) == before
    assert not (vault / TAXONOMY_PATH).exists() and not (vault / INDEX_PATH).exists()

    assert main(["taxonomy", "load", str(vault), str(bad)]) == 1
    err = capsys.readouterr().err
    assert f"{bad}:11:" in err and f"expected {SUBJECT_LABELS.outcome} c" in err and "Nothing was written" in err
    assert snapshot(vault) == before


def test_an_outline_for_another_subject_is_refused_unless_replacing(loaded, capsys):
    before = snapshot(loaded)
    with pytest.raises(TaxonomyError, match="use --replace"):
        load_outline(loaded, TINY, "generic")
    assert snapshot(loaded) == before
    assert main(["taxonomy", "load", str(loaded), str(TINY), "--format", "generic"]) == 1
    assert "refused" in capsys.readouterr().err

    assert main(["taxonomy", "load", str(loaded), str(TINY), "--format", "generic", "--replace"]) == 0
    assert read_taxonomy(loaded).subject == "Coastal navigation"
    # The old skeletons are never deleted; they are now outside the taxonomy,
    # and lint says so by id.
    messages = [p.message for p in lint_vault(loaded).problems]
    assert "outcome id 'L3-SM-01a' is not in the taxonomy" in messages
    assert "unit id 'L3-SM-01' is not in the taxonomy" in messages


def test_a_second_outline_of_the_same_subject_merges(loaded):
    more = loaded.parent / "more.txt"
    more.write_text(
        "year: 2027\nlevel: III\npathway: portfolio-management\ntopic SM: Smoke Topic\n"
        "module 2: A Second Invented Module\na. one thing\nb. another thing\n"
    , encoding="utf-8")
    result = load_outline(loaded, more, "syllabus")
    assert sorted(p.name for p in result.created) == ["L3-SM-02.md", "L3-SM-02a.md", "L3-SM-02b.md"]
    tax = read_taxonomy(loaded)
    assert sorted(tax.unit_ids()) == ["L3-SM-01", "L3-SM-02"] and len(tax.outcomes) == 6
    assert [r.unit_id for r in lint_vault(loaded).coverage] == ["L3-SM-01", "L3-SM-02"]


def test_a_second_level_of_another_year_loads_beside_the_first(loaded):
    """One vault, two levels, two vintages. The year belongs to the level
    because the books are bought a level at a time."""
    more = loaded.parent / "level-one.txt"
    more.write_text(
        "year: 2024\nlevel: I\ntopic SM: Smoke Topic\n"
        "module 1: An Invented First-Level Module\na. one thing\nb. another thing\n"
    , encoding="utf-8")
    before = {q: q.read_bytes() for q in sorted((loaded / "outcomes").glob("L3-*.md"))}

    result = load_outline(loaded, more, "syllabus")

    assert sorted(q.name for q in result.created) == ["L1-SM-01.md", "L1-SM-01a.md", "L1-SM-01b.md"]
    tax = read_taxonomy(loaded)
    assert (tax.year_of(3), tax.year_of(1)) == (2027, 2024)
    note = parse_note((loaded / "outcomes" / "L1-SM-01a.md").read_text(encoding="utf-8"))
    assert note.meta.year == 2024 and note.meta.level == 1
    assert {q: q.read_bytes() for q in sorted((loaded / "outcomes").glob("L3-*.md"))} == before
    assert not lint_vault(loaded).problems


def test_reloading_a_level_from_another_years_outline_is_refused(loaded, capsys):
    """Two vintages of one level would map ids across years, which is out of
    scope; two vintages of two levels would not."""
    other = loaded.parent / "next-year.txt"
    other.write_text(
        "year: 2028\nlevel: III\npathway: portfolio-management\ntopic SM: Smoke Topic\n"
        "module 2: A Second Invented Module\na. one thing\n"
    , encoding="utf-8")
    before = snapshot(loaded)

    assert main(["taxonomy", "load", str(loaded), str(other)]) == 1

    assert "2028" in capsys.readouterr().err and snapshot(loaded) == before


# --- lint over a loaded taxonomy ----------------------------------------------


def test_a_note_with_an_id_outside_the_taxonomy_fails_lint_naming_the_id(loaded):
    src = loaded / "outcomes" / "L3-SM-01a.md"
    text = src.read_text(encoding="utf-8").replace("L3-SM-01a", "L3-SM-01e")
    (loaded / "outcomes" / "L3-SM-01e.md").write_text(text, encoding="utf-8")
    (problem,) = lint_vault(loaded).problems
    assert problem.path.name == "L3-SM-01e.md"
    assert problem.message == "outcome id 'L3-SM-01e' is not in the taxonomy"


def test_a_note_in_a_vault_with_no_taxonomy_fails_lint(vault):
    shutil.copy(VAULT_FIXTURE / "outcomes" / "L3-NAV-01c.md", vault / "outcomes")
    (problem,) = lint_vault(vault).problems
    assert "no taxonomy is loaded" in problem.message and "L3-NAV-01c" in problem.message


def test_a_corrupt_taxonomy_file_is_a_lint_problem_not_a_crash(loaded):
    (loaded / TAXONOMY_PATH).write_text("{not json", encoding="utf-8")
    problems = lint_vault(loaded).problems
    assert problems[0].path.name == "taxonomy.json" and "unreadable" in problems[0].message


def test_lint_prints_coverage_per_unit_in_the_taxonomys_words(loaded, capsys):
    path = loaded / "outcomes" / "L3-SM-01b.md"
    path.write_text(path.read_text(encoding="utf-8").replace("status: empty", "status: reviewed").replace(
        "## In plain words\n", "## In plain words\n\nSoon means small.\n"
    ).replace("## Key points\n", "## Key points\n\n- Time horizon.\n"), encoding="utf-8")
    main(["index", str(loaded)])
    assert main(["lint", str(loaded)]) == 0
    out = capsys.readouterr().out
    assert f"coverage ({SUBJECT_LABELS.outcome} notes by status):" in out
    assert "Learning module L3-SM-01 — Allocating a Made-Up Portfolio: empty 3  draft 0  reviewed 1" in out


def test_coverage_counts_an_outcome_with_no_note_as_missing(loaded, capsys):
    (loaded / "outcomes" / "L3-SM-01d.md").unlink()
    main(["index", str(loaded)])
    (row,) = lint_vault(loaded).coverage
    assert row.counts["empty"] == 3 and row.missing == 1
    main(["lint", str(loaded)])
    assert "no note 1" in capsys.readouterr().out


def test_stale_index_fails_lint_and_cfa_index_repairs_it(loaded, capsys):
    path = loaded / "outcomes" / "L3-SM-01a.md"
    path.write_text(path.read_text(encoding="utf-8").replace("status: empty", "status: draft").replace(
        "## In plain words\n", "## In plain words\n\nTwo jars.\n"
    ).replace("## Key points\n", "## Key points\n\n- One.\n"), encoding="utf-8")
    # The status moved, so the root's tally moved with it, and lint names
    # every file that has drifted rather than the first.
    assert sorted(p.path.name for p in lint_vault(loaded).problems) == ["index-L3.md", "index.md"]
    assert all("stale" in p.message for p in lint_vault(loaded).problems)
    assert main(["lint", str(loaded)]) == 1

    assert main(["index", str(loaded)]) == 0
    assert "regenerated" in capsys.readouterr().out
    assert lint_vault(loaded).ok
    assert main(["index", str(loaded)]) == 0
    assert "already current" in capsys.readouterr().out


def test_editing_a_notes_prose_makes_only_its_own_shard_stale(loaded):
    """The root carries counts and no summaries, so prose that does not move
    a status does not move the root."""
    path = loaded / "outcomes" / "L3-SM-01a.md"
    path.write_text(path.read_text(encoding="utf-8").replace(
        "## In plain words\n", "## In plain words\n\nTwo jars.\n"
    ), encoding="utf-8")

    (problem,) = lint_vault(loaded).problems

    assert problem.path.name == "index-L3.md"
    assert main(["index", str(loaded)]) == 0 and lint_vault(loaded).ok


def test_hand_edited_index_fails_lint(loaded):
    index = loaded / INDEX_PATH
    index.write_text(index.read_text(encoding="utf-8") + "  - [[My own line]] · levels 3\n", encoding="utf-8")
    (problem,) = lint_vault(loaded).problems
    assert problem.path.name == "index.md"


def test_missing_index_fails_lint(loaded):
    (loaded / INDEX_PATH).unlink()
    (problem,) = lint_vault(loaded).problems
    assert problem.path.name == "index.md"


def test_index_is_rendered_from_frontmatter_not_from_the_taxonomy_alone(loaded):
    unit = loaded / "units" / "L3-SM-01.md"
    unit.write_text(unit.read_text(encoding="utf-8").replace("title: Allocating a Made-Up Portfolio", "title: Jars"), encoding="utf-8")
    files = render_index(loaded, read_taxonomy(loaded))
    assert "[[L3-SM-01]] — Jars" in files[level_shard_path(3)]


# --- the fixture vault -------------------------------------------------------


def test_fixture_vault_is_what_its_outline_loads_to(tmp_path):
    """The hand-written fixture vault carries the taxonomy and index its
    outline produces; loading that outline into a copy changes nothing."""
    root = tmp_path / "vault"
    shutil.copytree(VAULT_FIXTURE, root)
    before = snapshot(root)
    result = load_outline(root, VAULT_OUTLINE, "generic")
    assert not result.changed
    assert snapshot(root) == before


def test_cli_end_to_end(vault, capsys):
    assert main(["taxonomy", "load", str(vault), str(SMOKE)]) == 0
    out = capsys.readouterr().out
    assert "created outcomes/L3-SM-01a.md" in out
    assert "5 note(s) created; index regenerated." in out
    assert main(["taxonomy", "load", str(vault), str(SMOKE)]) == 0
    assert "Nothing changed" in capsys.readouterr().out
    assert main(["lint", str(vault)]) == 0
    assert main(["index", str(vault / "nowhere")]) == 2
    assert main(["taxonomy", "load", str(vault), str(vault / "missing.txt")]) == 2


def test_two_vaults_in_one_process(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    init_vault(a)
    init_vault(b)
    load_outline(a, SMOKE, "syllabus")
    load_outline(b, TINY, "generic")
    assert read_taxonomy(a).subject == SUBJECT and read_taxonomy(b).subject == "Coastal navigation"
    assert lint_vault(a).ok and lint_vault(b).ok
