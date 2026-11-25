"""The product boundary: tooling that ships, content that does not.

Two checks. The package must not know which subject it serves — only the
subject's own outline loader may say the subject's words — and the
tooling directory must be invisible to Obsidian and to default ripgrep, so a
consuming agent grepping the vault sees notes and only notes.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

TOOLING = Path(__file__).resolve().parents[1]
VAULT_ROOT = TOOLING.parent

#: The subject-specific words the tooling package must not contain. Only the
#: outline loader for that subject, and its tests, may use them.
SUBJECT_WORDS = re.compile(r"\b(LOS|CFA)\b")

#: Files allowed to say the words: the loader, its tests, and this test.
ALLOWED = {
    "outline_syllabus.py",
    "test_outline_syllabus.py",
    "test_outline_epub.py",
    Path(__file__).name,
}


def test_package_is_subject_agnostic():
    hits = []
    for path in [*(TOOLING / "textbook").rglob("*.py"), *(TOOLING / "tests").rglob("*.py")]:
        if path.name in ALLOWED:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if SUBJECT_WORDS.search(line):
                hits.append(f"{path.relative_to(TOOLING)}:{number}: {line.strip()}")
    assert hits == []


def test_note_types_and_directories_are_generic():
    from textbook.layout import TYPED_DIRS
    from textbook.notes import OUTCOME_SECTIONS

    assert set(TYPED_DIRS) == {"outcome", "unit", "concept", "query"}
    assert set(TYPED_DIRS.values()) == {"outcomes", "units", "concepts", "queries"}
    assert not any(SUBJECT_WORDS.search(s) for s in OUTCOME_SECTIONS)


#: The tooling may live inside a vault, in a hidden directory, or stand alone
#: as its own repository. The two tests below are about the first case only.
IN_A_VAULT = (VAULT_ROOT / "_meta").is_dir()
inside_a_vault = pytest.mark.skipif(not IN_A_VAULT, reason="the tooling is not kept inside a vault here")


@inside_a_vault
def test_tooling_directory_is_hidden():
    assert TOOLING.name.startswith("."), "Obsidian and ripgrep both skip dot-directories"


@inside_a_vault
@pytest.mark.skipif(shutil.which("rg") is None, reason="ripgrep not installed")
def test_default_ripgrep_from_the_vault_root_sees_no_tooling():
    listed = subprocess.run(
        ["rg", "--files"], cwd=VAULT_ROOT, capture_output=True, text=True, check=True
    ).stdout.splitlines()
    assert listed, "rg --files returned nothing"
    leaked = [p for p in listed if p.startswith(TOOLING.name) or p.startswith("_build/")]
    assert leaked == []
