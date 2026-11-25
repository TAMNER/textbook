"""`textbook fanout`: run the build on many units at once.

The build is a fixed sequence per unit — split, ingest, tag, compile — over a
list of units that is known before anything starts. None of that needs
judgement, so none of it needs an agent: what it needs is a queue and a pool
of workers. The agents are already where the judgement is, one inside `textbook
tag` per chunk and one inside `textbook compile` per note.

Three decisions are worth knowing about, because they are what make this
safe rather than fast:

**The unit of work is the learning module, not the topic.** Nine topics
would be nine workers, and the run would end when the largest topic ended —
Fixed Income has nineteen modules where Portfolio Management has six, so a
third of the run would be one worker finishing alone. Ninety-odd modules
pulled from one queue keep every worker fed until the end.

**A worker owns a module from ingest to compile.** Not ingest-everything
then tag-everything: a phase ends at the pace of its slowest member, and
nothing may start the next phase until it does. Pipelined, one module's notes
are written while another is still being tagged.

**Every step is already idempotent, so failure is not special.** Ingest skips
a document it has seen, tag skips a chunk whose text hash it holds, compile
skips a note whose inputs have not changed. A worker that dies costs the step
in flight; the fix is to run the fan-out again.

What must not happen in parallel is handled elsewhere: concept notes are
queued by `compile --defer` and applied by one pass afterwards (`textbook/queue.py`),
the index is regenerated once at the end, and the two append-only records take
a lock (`textbook/locking.py`).
"""

from __future__ import annotations

import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from textbook.ingest import read_manifest
from textbook.taxonomy import Taxonomy

#: How a worker invokes the tooling: this interpreter, this package. Not the
#: console script, which may not be on a worker's PATH.
TOOL = [sys.executable, "-m", "textbook.cli"]

DEFAULT_TAG_CEILING = 10.0
DEFAULT_COMPILE_CEILING = 30.0


class FanoutError(ValueError):
    """A plan that must not be run."""


@dataclass(frozen=True)
class Step:
    name: str
    argv: list[str]


@dataclass
class Job:
    """One learning module's work, start to finish."""

    unit: str
    topic: str
    part: Path
    steps: list[Step] = field(default_factory=list)
    status: str = "pending"
    failed_step: str = ""
    seconds: float = 0.0


@dataclass
class FanoutReport:
    jobs: list[Job] = field(default_factory=list)
    workers: int = 1
    seconds: float = 0.0

    def count(self, status: str) -> int:
        return sum(1 for j in self.jobs if j.status == status)

    @property
    def ok(self) -> bool:
        return self.count("failed") == 0


# -- planning ----------------------------------------------------------------
#
# Pure: it reads the taxonomy and the parts on disk and returns argv. Nothing
# here runs anything, which is what makes the schedule testable without a
# model.

def plan(
    root: Path, taxonomy: Taxonomy, topics: list[str], *, level: int, parts_dir: Path,
    source: str, tag_ceiling: float = DEFAULT_TAG_CEILING,
    compile_ceiling: float = DEFAULT_COMPILE_CEILING, note_budget: float | None = None,
    force: bool = False,
) -> list[Job]:
    """One job per unit of the named topics, in the order the books teach
    them, each carrying the commands that build it."""
    jobs: list[Job] = []
    for code in topics:
        if taxonomy.topic(level, code) is None:
            raise FanoutError(f"topic {code!r} is not in the taxonomy at level {level}")
        for unit in sorted(taxonomy.units_in(level, code), key=lambda u: u.number):
            part = parts_dir / code / f"{unit.id}.pdf"
            steps = [
                Step("ingest", [*TOOL, "ingest", str(root), str(part), "--unit", unit.id, "--source", source]),
                Step("tag", [*TOOL, "tag", str(root), "@doc", "--ceiling", f"{tag_ceiling:g}"]),
                Step("compile", [
                    *TOOL, "compile", str(root), "--unit", unit.id,
                    "--ceiling", f"{compile_ceiling:g}", "--defer", "--no-commit",
                    *(["--note-budget", f"{note_budget:g}"] if note_budget else []),
                    *(["--force"] if force else []),
                ]),
            ]
            jobs.append(Job(unit=unit.id, topic=code, part=part, steps=steps))
    if not jobs:
        raise FanoutError("no units to build: name a topic that has learning modules")
    return jobs


def doc_id_for(root: Path, unit_id: str) -> str | None:
    """The document ingested for a unit, as the manifest records it. The id
    is a content hash, so it is not known until ingest has run — which is
    why `@doc` is a placeholder the runner fills in rather than a plan-time
    value."""
    found = [entry["doc_id"] for entry in read_manifest(root) if entry.get("unit") == unit_id]
    return found[-1] if found else None


# -- running -----------------------------------------------------------------

def run_jobs(
    root: Path, jobs: list[Job], *, workers: int, logs_dir: Path,
    runner=subprocess.run, on_event=None,
) -> FanoutReport:
    """Run every job, `workers` at a time. Each job is a chain: a step that
    fails stops its own job and no other, because a module that cannot be
    built is not a reason to stop building the other ninety."""
    report = FanoutReport(jobs=jobs, workers=workers)
    logs_dir.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()

    def announce(job: Job, message: str) -> None:
        if on_event is not None:
            on_event(job, message)

    def build(job: Job) -> Job:
        began = time.monotonic()
        job.status = "running"
        announce(job, "started")
        log = logs_dir / f"{job.unit}.log"
        with log.open("a", encoding="utf-8") as handle:
            for step in job.steps:
                argv = list(step.argv)
                if "@doc" in argv:
                    doc = doc_id_for(root, job.unit)
                    if doc is None:
                        job.status, job.failed_step = "failed", step.name
                        announce(job, f"{step.name}: nothing ingested for this unit")
                        break
                    argv[argv.index("@doc")] = doc
                handle.write(f"\n$ {' '.join(argv)}\n")
                handle.flush()
                result = runner(argv, capture_output=True, text=True, cwd=str(root))
                handle.write(result.stdout or "")
                handle.write(result.stderr or "")
                handle.flush()
                if result.returncode != 0:
                    job.status, job.failed_step = "failed", step.name
                    announce(job, f"{step.name} failed ({result.returncode}); see {log.name}")
                    break
            else:
                job.status = "done"
                announce(job, "done")
        job.seconds = time.monotonic() - began
        return job

    if workers <= 1:
        for job in jobs:
            build(job)
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(build, jobs))
    report.seconds = time.monotonic() - started
    return report
