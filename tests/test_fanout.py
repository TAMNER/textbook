"""`textbook fanout`: the schedule, tested without a model.

The runner is the deterministic edge of a non-deterministic build: it decides
what runs, in what order, and how many at once, and it decides that from the
taxonomy alone. So the tests inject a fake runner in place of
`subprocess.run` and assert on the commands it was asked to run, on what a
failure costs, and on what the pool actually overlaps.
"""

import json
from pathlib import Path
from threading import Lock

import pytest

from textbook.cli import main
from textbook.fanout import FanoutError, Job, plan, run_jobs
from textbook.locking import append_line
from textbook.taxonomy import read_taxonomy

FIXTURES = Path(__file__).parent / "fixtures"
OUTLINE = FIXTURES / "smoke-outline.txt"
UNIT = "L3-SM-01"


class FakeRunner:
    """Stands in for subprocess.run. Records every command, and can be told
    which step to fail."""

    def __init__(self, fail_on: str = "", concurrency_probe=None, root: Path | None = None):
        self.calls: list[list[str]] = []
        self.fail_on = fail_on
        self.lock = Lock()
        self.probe = concurrency_probe
        self.root = root

    def __call__(self, argv, capture_output=True, text=True, cwd=None):
        with self.lock:
            self.calls.append(list(argv))
        # A real ingest writes the manifest line the tag step's document id
        # is read back from, so the fake does too.
        if self.root is not None and "ingest" in argv and self.fail_on != "ingest":
            unit = argv[argv.index("--unit") + 1]
            append_line(
                self.root / "raw" / "manifest.jsonl",
                json.dumps({"doc_id": f"{unit.lower()}-0f0f0f0f", "unit": unit}) + "\n",
            )
        if self.probe is not None:
            self.probe(argv)

        class Result:
            returncode = 1 if self.fail_on and self.fail_on in argv else 0
            stdout = "fake stdout\n"
            stderr = ""

        return Result()


@pytest.fixture
def vault(tmp_path):
    root = tmp_path / "v"
    main(["init", str(root)])
    main(["taxonomy", "load", str(root), str(OUTLINE), "--format", "syllabus"])
    return root


@pytest.fixture
def wide(tmp_path):
    """A vault of eight invented modules: one is not enough to watch a
    queue drain or a pool overlap."""
    root = tmp_path / "w"
    main(["init", str(root)])
    outline = tmp_path / "eight.txt"
    lines = ["year: 2027", "level: III", "topic SM: Smoke Topic"]
    for number in range(1, 9):
        lines += [f"module {number}: Invented Module {number}", "a. do the invented thing"]
    outline.write_text("\n".join(lines) + "\n", encoding="utf-8")
    main(["taxonomy", "load", str(root), str(outline), "--format", "syllabus"])
    return root


def jobs_for(root: Path, count: int) -> list[Job]:
    jobs = plan(root, read_taxonomy(root), ["SM"], level=3, parts_dir=root / "p", source="inv")
    return jobs[:count]


# -- the plan ------------------------------------------------------------------

def test_a_job_per_unit_carrying_ingest_then_tag_then_compile(vault):
    taxonomy = read_taxonomy(vault)
    jobs = plan(vault, taxonomy, ["SM"], level=3, parts_dir=vault / "_build" / "parts", source="inv")

    assert [j.unit for j in jobs] == [UNIT]
    assert [s.name for s in jobs[0].steps] == ["ingest", "tag", "compile"]
    assert jobs[0].part == vault / "_build" / "parts" / "SM" / f"{UNIT}.pdf"


def test_the_compile_step_defers_its_concepts_and_does_not_commit(vault):
    """The two things a run may not do while others run beside it."""
    jobs = plan(vault, read_taxonomy(vault), ["SM"], level=3, parts_dir=vault / "p", source="inv")
    compile_step = next(s for s in jobs[0].steps if s.name == "compile")

    assert "--defer" in compile_step.argv and "--no-commit" in compile_step.argv


def test_the_document_id_is_a_placeholder_until_ingest_has_run(vault):
    """A doc id is a content hash, so the plan cannot know it. The runner
    fills it in from the manifest between the steps."""
    jobs = plan(vault, read_taxonomy(vault), ["SM"], level=3, parts_dir=vault / "p", source="inv")
    assert "@doc" in next(s for s in jobs[0].steps if s.name == "tag").argv


def test_an_unknown_topic_is_refused_before_anything_runs(vault):
    with pytest.raises(FanoutError, match="not in the taxonomy"):
        plan(vault, read_taxonomy(vault), ["ZZ"], level=3, parts_dir=vault / "p", source="inv")


# -- the run -------------------------------------------------------------------

def test_every_job_runs_its_chain_in_order(wide):
    runner = FakeRunner(root=wide)
    jobs = jobs_for(wide, 3)

    report = run_jobs(wide, jobs, workers=1, logs_dir=wide / "_build" / "fanout", runner=runner)

    assert report.ok and report.count("done") == 3
    names = ["ingest" if "ingest" in c else "tag" if "tag" in c else "compile" for c in runner.calls]
    assert names == ["ingest", "tag", "compile"] * 3


def test_a_failed_step_stops_its_own_job_and_no_other(wide):
    """Ninety modules is a long run; one that cannot be built is not a reason
    to stop building the rest."""
    runner = FakeRunner(fail_on="tag", root=wide)
    jobs = jobs_for(wide, 3)

    report = run_jobs(wide, jobs, workers=1, logs_dir=wide / "_build" / "fanout", runner=runner)

    assert report.count("failed") == 3 and not report.ok
    assert all(j.failed_step == "tag" for j in report.jobs)
    # Three ingests and three tags; no compile ran after a failed tag.
    assert sum(1 for c in runner.calls if "compile" in c) == 0
    assert sum(1 for c in runner.calls if "ingest" in c) == 3


def test_a_failure_is_written_to_the_units_own_log(wide):
    runner = FakeRunner(fail_on="tag", root=wide)
    jobs = jobs_for(wide, 1)

    run_jobs(wide, jobs, workers=1, logs_dir=wide / "_build" / "fanout", runner=runner)

    log = (wide / "_build" / "fanout" / "L3-SM-01.log").read_text(encoding="utf-8")
    assert "fake stdout" in log and " ingest " in log


def test_workers_run_jobs_at_the_same_time(wide):
    """The point of the whole exercise: with four workers, four modules are
    in flight at once."""
    peak = 0
    live = 0
    lock = Lock()

    def probe(argv):
        nonlocal peak, live
        with lock:
            live += 1
            peak = max(peak, live)
        import time

        time.sleep(0.02)
        with lock:
            live -= 1

    runner = FakeRunner(concurrency_probe=probe, root=wide)
    jobs = jobs_for(wide, 8)

    report = run_jobs(wide, jobs, workers=4, logs_dir=wide / "_build" / "fanout", runner=runner)

    assert report.count("done") == 8
    assert peak > 1, "the pool ran one job at a time"


def test_dry_run_prints_the_plan_and_runs_nothing(vault, capsys):
    code = main([
        "fanout", str(vault), "--level", "3", "--topic", "SM", "--workers", "4", "--source", "inv", "--dry-run",
    ])

    out = capsys.readouterr().out
    assert code == 0
    assert "1 job(s) over 1 topic(s), 4 worker(s). Nothing was run." in out
    assert "ingest" in out and "--defer" in out
    assert not (vault / "_build" / "fanout").exists()


def test_a_missing_part_is_refused_before_any_worker_starts(vault, capsys):
    code = main(["fanout", str(vault), "--level", "3", "--topic", "SM", "--workers", "2", "--source", "inv"])

    assert code == 2
    assert "no part cut" in capsys.readouterr().err
