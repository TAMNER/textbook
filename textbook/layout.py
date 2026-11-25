"""Where things live in a vault, and how to create an empty one.

The vault root is passed in, never discovered from a global or the current
process. A run is one root, one model client, one spend ceiling — which is
what lets the same tooling later serve one vault per student without change.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

#: Note type → the directory that holds it. The names are the generic outcome
#: tree (outcomes, units, concepts); the display labels a subject uses for them
#: ("Learning Outcome Statement", "learning module") come from the loaded
#: taxonomy, never from here. Renaming a note type after notes exist is the one
#: refactor a filename-identity vault cannot do cheaply, so these are generic
#: from the first commit.
TYPED_DIRS: dict[str, str] = {
    "outcome": "outcomes",
    "unit": "units",
    "concept": "concepts",
    "query": "queries",
}

#: Directories an empty vault carries besides the typed ones. `raw` holds
#: originals and extracted text and is never written by an agent; `_meta` is
#: machine state; `_build` is compiled output and is gitignored. (`queries`,
#: where the query agent files answers, is typed: a filed answer carries a
#: contract so its references can be checked.)
OTHER_DIRS = ("raw", "_meta", "_build")

#: Prose that may sit inside a typed directory without being a note.
PROSE_FILES = frozenset({"README.md"})

#: The vault's own guide for reading agents, and the copy `init` starts it from.
GUIDE = "CLAUDE.md"
GUIDE_TEMPLATE = Path(__file__).parent / "templates" / "VAULT_GUIDE.md"

RAW_README = """\
# raw

Original source files and the text extracted from them. **Immutable.** No agent
writes here after ingest; nothing here is ever edited or deleted by tooling.

- Originals (PDF, ePub, DOCX) are gitignored: they are large and licensed.
- Extracted text and the manifest of hashes and provenance are committed, so
  the audit trail survives even where the originals do not.
"""


@dataclass(frozen=True)
class Vault:
    root: Path

    def dir_for(self, note_type: str) -> Path:
        return self.root / TYPED_DIRS[note_type]

    @property
    def typed_dirs(self) -> list[Path]:
        return [self.root / name for name in TYPED_DIRS.values()]

    def iter_notes(self):
        """Every typed note, in a stable order, with the directory it was found in."""
        for note_type, name in TYPED_DIRS.items():
            directory = self.root / name
            if not directory.is_dir():
                continue
            for path in sorted(directory.rglob("*.md")):
                if path.name not in PROSE_FILES:
                    yield note_type, path


def init_vault(root: Path) -> list[Path]:
    """Create the empty skeleton. Idempotent: existing files are left alone.

    Returns the paths created. Each directory gets a `.gitkeep` so the
    skeleton survives a commit; Obsidian does not show dotfiles, so the vault
    looks empty rather than littered. `_build` is gitignored whole and gets
    none: it is rebuilt output, and `init` is idempotent, so a fresh clone
    restores it by running `init` again.
    """
    created: list[Path] = []
    root.mkdir(parents=True, exist_ok=True)
    for name in (*TYPED_DIRS.values(), *OTHER_DIRS):
        directory = root / name
        directory.mkdir(exist_ok=True)
        keep = directory / ".gitkeep"
        if name != "_build" and not keep.exists():
            keep.write_text("")
            created.append(keep)
    readme = root / "raw" / "README.md"
    if not readme.exists():
        readme.write_text(RAW_README, encoding="utf-8")
        created.append(readme)
    # The guide a reading agent is given: how the vault is laid out, how a
    # question is answered from it, and the rules. The study app's tutor
    # takes it from here, so a vault without it has a tutor with no rules.
    guide = root / GUIDE
    if not guide.exists():
        guide.write_text(GUIDE_TEMPLATE.read_text(encoding="utf-8"), encoding="utf-8")
        created.append(guide)
    return created
