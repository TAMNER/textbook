"""`textbook init` creates the empty skeleton and nothing else."""

from textbook.cli import main
from textbook.layout import OTHER_DIRS, TYPED_DIRS, init_vault
from textbook.lint import lint_vault


def test_init_creates_every_directory(tmp_path):
    root = tmp_path / "v"
    init_vault(root)
    for name in (*TYPED_DIRS.values(), *OTHER_DIRS):
        assert (root / name).is_dir()
    assert (root / "raw" / "README.md").exists()


def test_init_is_idempotent_and_leaves_notes_alone(tmp_path):
    root = tmp_path / "v"
    init_vault(root)
    (root / "concepts" / "Thing.md").write_text("---\ntype: concept\nlevels: [1]\n---\n\n## Level 1\n\nx\n", encoding="utf-8")
    assert init_vault(root) == []
    assert (root / "concepts" / "Thing.md").exists()


def test_empty_skeleton_lints_clean(tmp_path):
    root = tmp_path / "v"
    assert main(["init", str(root)]) == 0
    report = lint_vault(root)
    assert report.ok and sum(report.counts.values()) == 0


def test_init_gives_a_new_vault_its_guide_and_never_overwrites_one(tmp_path):
    """The guide is what a reading agent, and the study app's tutor, is given.
    A vault made by `init` has it; one that already has its own keeps it."""
    from textbook.layout import GUIDE, GUIDE_TEMPLATE

    root = tmp_path / "v"
    created = init_vault(root)
    guide = root / GUIDE
    assert guide in created and guide.read_text(encoding="utf-8") == GUIDE_TEMPLATE.read_text(encoding="utf-8")
    text = guide.read_text(encoding="utf-8")
    assert "## Answering a question" in text and "Rules you must not break" in text
    guide.write_text("my own rules\n", encoding="utf-8")
    assert init_vault(root) == [] and guide.read_text(encoding="utf-8") == "my own rules\n"


def test_the_guide_template_names_no_subject_and_no_private_file():
    from textbook.layout import GUIDE_TEMPLATE

    text = GUIDE_TEMPLATE.read_text(encoding="utf-8")
    for word in ("RUNBOOK", "docs/SPEC", ".cfa", "build Level"):
        assert word not in text, word
