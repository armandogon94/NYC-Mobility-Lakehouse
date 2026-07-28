"""Publication blockers that are cheap enough to prevent mechanically."""

from __future__ import annotations

import importlib.util
import json
import resource
import shutil
import subprocess
from pathlib import Path
from types import ModuleType

import pytest

from ingestion.landing import LandingResult, RunSummary
from ingestion.manifest import State

REPO_ROOT = Path(__file__).resolve().parent.parent


def load_script(name: str) -> ModuleType:
    """Load one repository-root or ``scripts/`` Python file as a module."""
    path = REPO_ROOT / name
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_lake_size_records_a_repository_relative_path():
    lake_size = load_script("scripts/lake_size.py")
    lake = REPO_ROOT / "data" / "lake"

    assert lake_size.repository_relative_path(lake) == Path("data/lake")


def test_table1_labels_catalogue_bytes_as_an_upper_bound():
    report = load_script("06_report.py")
    rendered = report.table1(
        scale=None,
        lake={"layers": {"catalogue": {"bytes": 1024}}},
        silver=None,
        marts={
            "wall_seconds": 1.0,
            "mart_rows": {"fct_trip": 1},
            "peak_rss_gb": 0.1,
        },
        dq=None,
    )

    assert "gold (DuckDB catalog file)" in rendered


def test_table1_does_not_publish_a_noop_scan_as_silver_build_throughput():
    report = load_script("06_report.py")
    rendered = report.table1(
        scale=None,
        lake={"layers": {"silver": {"partitions": 3, "bytes": 913091570}}},
        silver={
            "partitions_built": 0,
            "partitions_skipped": 3,
            "rows_out": 24240359,
            "wall_seconds": 0.368,
            "peak_rss_gb": 0.131,
            "results": [
                {"rows_out": 4322960, "skipped": True},
                {"rows_out": 49390, "skipped": True},
                {"rows_out": 19868009, "skipped": True},
            ],
        },
        marts=None,
        dq=None,
    )

    silver_row = next(line for line in rendered.splitlines() if line.startswith("| silver |"))
    assert "24,240,359" in silver_row
    assert "65.87 M rows/s" not in rendered
    silver_cells = [cell.strip() for cell in silver_row.strip("|").split("|")]
    assert silver_cells[-3:] == ["", "", ""]
    assert "built no partitions (all 3 were skipped as unchanged)" in rendered
    assert "02_build_silver.py --scope smoke --force" in rendered


@pytest.mark.parametrize("invalid_value", [0.0, 1.25])
def test_incrementality_schema_rejects_numeric_not_measured_fields(invalid_value):
    report = load_script("06_report.py")
    artifact = {
        "operations": [
            {
                "operation": "initial build (3 partitions)",
                "measurement_status": "not_measured",
                "not_measured_fields": ["wall_seconds", "peak_rss_gb"],
                "not_measured_reason": "this script did not execute the initial build",
                "partitions_touched": 3,
                "rows_written": 24240359,
                "wall_seconds": invalid_value,
                "peak_rss_gb": None,
                "row_count_after": 24240359,
                "idempotent": True,
            },
        ]
    }

    with pytest.raises(ValueError, match="wall_seconds.*not_measured"):
        report.validate_incrementality_artifact(artifact)


def test_table5_renders_null_measurements_and_surfaces_the_reason():
    report = load_script("06_report.py")
    reason = "the initial build was not executed by this measurement script"
    artifact = {
        "operations": [
            {
                "operation": "initial build (3 partitions)",
                "measurement_status": "not_measured",
                "not_measured_fields": ["wall_seconds", "peak_rss_gb"],
                "not_measured_reason": reason,
                "partitions_touched": 3,
                "rows_written": 24240359,
                "wall_seconds": None,
                "peak_rss_gb": None,
                "row_count_after": 24240359,
                "idempotent": True,
            },
            {
                "operation": "re-run 1, nothing changed upstream",
                "operation_type": "operation",
                "measurement_status": "measured",
                "partitions_touched": 0,
                "rows_written": 0,
                "wall_seconds": 0.1,
                "peak_rss_gb": 0.1,
                "row_count_after": 24240359,
                "all_partitions_skipped": True,
                "idempotent": True,
            },
            {
                "operation": "re-run 2, nothing changed upstream",
                "operation_type": "operation",
                "measurement_status": "measured",
                "partitions_touched": 0,
                "rows_written": 0,
                "wall_seconds": 0.1,
                "peak_rss_gb": 0.1,
                "row_count_after": 24240359,
                "all_partitions_skipped": True,
                "idempotent": True,
            },
        ]
    }

    rendered = report.table5(artifact)

    initial_row = next(line for line in rendered.splitlines() if line.startswith("| initial build"))
    initial_cells = [cell.strip() for cell in initial_row.strip("|").split("|")]
    assert initial_cells[3:5] == ["", ""]
    assert reason in rendered
    assert "None" not in rendered
    assert "0.0" not in rendered


def test_incrementality_schema_requires_two_consecutive_zero_write_reruns():
    report = load_script("06_report.py")
    artifact = {
        "operations": [
            {
                "operation": "re-run 1, nothing changed upstream",
                "operation_type": "operation",
                "measurement_status": "measured",
                "partitions_touched": 0,
                "rows_written": 0,
                "wall_seconds": 0.1,
                "peak_rss_gb": 0.1,
                "row_count_after": 3,
                "idempotent": True,
            }
        ]
    }

    with pytest.raises(ValueError, match="ordered, adjacent"):
        report.validate_incrementality_artifact(artifact)


@pytest.mark.parametrize("failing_rerun", [0, 1])
def test_incrementality_schema_rejects_nonzero_on_either_consecutive_rerun(failing_rerun):
    report = load_script("06_report.py")
    reruns = [
        {
            "operation": f"re-run {index}, nothing changed upstream",
            "operation_type": "operation",
            "measurement_status": "measured",
            "partitions_touched": 0,
            "rows_written": 0,
            "wall_seconds": 0.1,
            "peak_rss_gb": 0.1,
            "row_count_after": 3,
            "all_partitions_skipped": True,
            "idempotent": True,
        }
        for index in (1, 2)
    ]
    reruns[failing_rerun]["rows_written"] = 1
    reruns[failing_rerun]["idempotent"] = False

    with pytest.raises(ValueError, match="must touch and write zero"):
        report.validate_incrementality_artifact({"operations": reruns})


def test_incrementality_schema_rejects_reversed_consecutive_reruns():
    report = load_script("06_report.py")
    reruns = [
        {
            "operation": f"re-run {index}, nothing changed upstream",
            "operation_type": "operation",
            "measurement_status": "measured",
            "partitions_touched": 0,
            "rows_written": 0,
            "wall_seconds": 0.1,
            "peak_rss_gb": 0.1,
            "row_count_after": 3,
            "all_partitions_skipped": True,
            "idempotent": True,
        }
        for index in (2, 1)
    ]

    with pytest.raises(ValueError, match="ordered, adjacent"):
        report.validate_incrementality_artifact({"operations": reruns})


@pytest.mark.parametrize(
    "summary",
    [
        RunSummary(
            results=(LandingResult("yellow", 2025, 6, State.FAILED, 0, 0),),
        ),
        RunSummary(
            results=(LandingResult("yellow", 2025, 6, State.SKIPPED_UNCHANGED, 0, 0),),
            rate_limited=True,
        ),
        RunSummary(
            results=(LandingResult("yellow", 2025, 6, State.SKIPPED_UNCHANGED, 0, 0),),
            hit_file_cap=True,
        ),
        RunSummary(results=()),
    ],
)
def test_incrementality_measurement_rejects_incomplete_or_failed_zero_write_runs(summary):
    measure = load_script("scripts/measure_incrementality.py")

    assert measure._is_complete_no_change_rerun(summary, expected_partitions=1) is False


def test_incrementality_measurement_requires_every_partition_to_skip():
    measure = load_script("scripts/measure_incrementality.py")
    summary = RunSummary(
        results=(
            LandingResult("yellow", 2025, 6, State.SKIPPED_UNCHANGED, 0, 0),
            LandingResult("green", 2025, 6, State.SKIPPED_UNCHANGED, 0, 0),
        )
    )

    assert measure._is_complete_no_change_rerun(summary, expected_partitions=2) is True


def test_table6_never_labels_june_only_congestion_data_as_pre_post():
    report = load_script("06_report.py")
    findings = {
        "rows": [
            {
                "question": "Q2 what changed with the CBD congestion charge?",
                "metric": "share of trips carrying a nonzero CBD fee",
                "pre": "0.00% (the charge did not exist before 2025-01-05)",
                "post": "40.43% of 24,171,426",
                "delta": "9,772,321 trips",
                "delta_pct": None,
                "caveat": "legacy caveat",
            },
            {
                "question": "Q2 what changed with the CBD congestion charge?",
                "metric": "average total fare, CBD-charged vs not charged",
                "pre": "$26.99 (no CBD fee)",
                "post": "$43.67 (CBD fee charged)",
                "delta": "$+16.68",
                "delta_pct": 0.6177531237510281,
                "caveat": "legacy caveat",
            },
            {
                "question": "Q2 what changed with the CBD congestion charge?",
                "metric": "CBD fee revenue collected in the scope",
                "pre": "$0.00",
                "post": "$12,312,335.75",
                "delta": "$12,312,335.75",
                "delta_pct": None,
                "caveat": "legacy caveat",
            },
        ]
    }

    rendered = report.table6(findings)

    assert "Pre-period" not in rendered
    assert "Post-period" not in rendered
    assert "what changed" not in rendered
    assert "0.00% (the charge did not exist" not in rendered
    assert "$0.00" not in rendered
    assert "CBD-charged trips" in rendered
    assert "CBD-uncharged trips" in rendered
    for measured in (
        "40.43% of 24,171,426",
        "9,772,321 trips",
        "$26.99",
        "$43.67",
        "$+16.68",
        "+61.78%",
        "$12,312,335.75",
    ):
        assert measured in rendered
    assert "Only June 2025 is observed" in rendered
    assert "selection bias" in rendered


def test_dirty_git_sha_is_never_rendered_as_a_bare_commit():
    runmeta = load_script("lakehouse/runmeta.py")

    rendered = runmeta.format_git_provenance({"git_sha": "fd8cd8f", "git_dirty": True})

    assert rendered == "fd8cd8f (DIRTY WORKING TREE; not reproducible from this commit)"


def tracked_files() -> list[Path]:
    """Return every path Git tracks, read with the NUL-separated listing."""
    result = subprocess.run(
        ["git", "ls-files", "-z"],  # noqa: S607 - git from PATH, fixed argv, no shell
        cwd=REPO_ROOT,
        capture_output=True,
        check=True,
    )
    return [Path(path) for path in result.stdout.decode().split("\0") if path]


def test_tracked_text_contains_no_em_dash():
    """No tracked file may contain U+2014.

    The em dash is the single most recognisable machine-writing tell, so it is
    treated as a publication blocker rather than a style preference. Guarding the
    tracked tree rather than a list of documents is deliberate: the character has
    to be removed from the GENERATORS too, and a generator that reintroduces it
    fails here the moment its output is committed.
    """
    em_dash = chr(0x2014)
    offenders: dict[str, int] = {}
    for relative in tracked_files():
        try:
            text = (REPO_ROOT / relative).read_text()
        except UnicodeDecodeError:
            # Binary: the committed Parquet fixtures, the PNGs, the DuckDB-adjacent
            # blobs. There is no prose in them to police.
            continue
        except FileNotFoundError:
            # git still lists a deleted path until the deletion is staged. A file
            # that is not on disk carries no text, so there is nothing to check.
            continue
        count = text.count(em_dash)
        if count:
            offenders[str(relative)] = count

    assert offenders == {}, f"tracked text contains U+2014: {offenders}"


def test_tracked_json_contains_no_escaped_em_dash():
    """The JSON artifacts may not smuggle the em dash past the literal check.

    ``json.dump`` defaults to ``ensure_ascii=True``, so an em dash written into a
    report artifact is stored as the six characters ``\\u2014``. A grep for the
    glyph finds nothing, and the character reappears the moment 06_report.py
    renders that artifact into Markdown. Both reports/findings.json and
    reports/benchmarks/summary.json hid one this way.
    """
    escaped = "\\u" + "2014"
    offenders: dict[str, int] = {}
    for relative in tracked_files():
        if relative.suffix not in {".json", ".jsonl"}:
            continue
        try:
            text = (REPO_ROOT / relative).read_text()
        except (UnicodeDecodeError, FileNotFoundError):
            continue
        count = text.count(escaped)
        if count:
            offenders[str(relative)] = count

    assert offenders == {}, f"tracked JSON contains an escaped U+2014: {offenders}"


def test_run_meta_records_working_tree_state(monkeypatch):
    runmeta = load_script("lakehouse/runmeta.py")
    monkeypatch.setattr(runmeta, "git_dirty", lambda: True)

    meta = runmeta.run_meta("ci", "test")

    assert meta["git_dirty"] is True


@pytest.fixture
def isolated_publication_git_repo(tmp_path):
    """Create a committed fixture repository for real path-filtering checks."""
    publication = load_script("lakehouse/publication.py")
    repo = tmp_path / "repo"
    (repo / "ingestion").mkdir(parents=True)
    (repo / "ingestion" / "manifest.py").write_text("TERMINAL = True\n", encoding="utf-8")
    for document_path in publication.GENERATED_DOCUMENT_PATHS:
        path = repo / document_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("baseline\n", encoding="utf-8")

    git_executable = shutil.which("git")
    assert git_executable is not None
    subprocess.run([git_executable, "init", "--quiet"], cwd=repo, check=True)
    subprocess.run([git_executable, "add", "."], cwd=repo, check=True)
    subprocess.run(
        [
            git_executable,
            "-c",
            "user.name=Armando Gonzalez",
            "-c",
            "user.email=armandogon94@gmail.com",
            "commit",
            "--quiet",
            "-m",
            "test: establish fixture baseline",
        ],
        cwd=repo,
        check=True,
    )
    return repo


def test_git_dirty_ignores_regenerated_publication_documents(isolated_publication_git_repo):
    publication = load_script("lakehouse/publication.py")
    runmeta = load_script("lakehouse/runmeta.py")
    for document_path in publication.GENERATED_DOCUMENT_PATHS:
        (isolated_publication_git_repo / document_path).write_text(
            "regenerated\n", encoding="utf-8"
        )

    assert runmeta.git_dirty(isolated_publication_git_repo) is False


def test_git_dirty_detects_a_modified_source_file(isolated_publication_git_repo):
    runmeta = load_script("lakehouse/runmeta.py")
    source = isolated_publication_git_repo / "ingestion" / "manifest.py"
    source.write_text("TERMINAL = False\n", encoding="utf-8")

    assert runmeta.git_dirty(isolated_publication_git_repo) is True


def test_benchmark_renderer_cites_the_trials_run_id_not_a_summary_id():
    report = load_script("06_report.py")
    rendered = report.table2(
        {
            "cells": [],
            "skipped_cells": [],
            "trials_run_id": "trials-run-id",
            "raw_trials": "reports/benchmarks/raw/trials.jsonl",
            "raw_trials_line_count": 7,
            "raw_trials_sha256": "a" * 64,
            "run_meta": {
                "run_id": "summary-run-id",
                "git_sha": "abc1234",
                "git_dirty": False,
            },
        }
    )

    assert "trials-run-id" in rendered
    assert "summary-run-id" not in rendered


def test_peak_rss_can_measure_waited_for_children(monkeypatch):
    runmeta = load_script("lakehouse/runmeta.py")
    requested = []

    class Usage:
        ru_maxrss = 1024**3

    def fake_getrusage(who):
        requested.append(who)
        return Usage()

    monkeypatch.setattr(runmeta.resource, "getrusage", fake_getrusage)
    monkeypatch.setattr(runmeta.platform, "system", lambda: "Darwin")

    assert runmeta.peak_rss_gb(resource.RUSAGE_CHILDREN) == 1.0
    assert requested == [resource.RUSAGE_CHILDREN]


def test_data_notice_reproduces_the_committed_sample_manifest():
    manifest = json.loads((REPO_ROOT / "data/sample/MANIFEST.json").read_text(encoding="utf-8"))
    notice = (REPO_ROOT / "DATA_NOTICE.md").read_text(encoding="utf-8")

    assert manifest["run_meta"]["generated_at"][:10] in notice
    for file_record in manifest["files"]:
        for field in ("source_partition", "source_url", "sha256"):
            assert str(file_record[field]) in notice
        assert f"{file_record['rows']:,}" in notice
        assert f"{file_record['bytes']:,}" in notice


def test_unverifiable_publication_claims_do_not_return():
    checked = "\n".join(
        (REPO_ROOT / path).read_text(encoding="utf-8")
        for path in (
            "06_report.py",
            "CHANGELOG.md",
            "dbt/models/marts/fct_trip.sql",
        )
    )

    assert "residual distribution is identical pre- and post-conform" not in checked
    assert "over 15 minutes" not in checked
    assert ">15 minutes" not in checked
    assert "16.6 s" not in checked


def test_every_tracked_python_location_is_a_declared_measurement_input():
    """`MEASUREMENT_INPUT_PATHS` is an allow-list, so it must not silently fall behind.

    `git_dirty` only inspects the paths named there. A new top-level package that
    nobody added to the list would therefore be invisible to provenance: you could
    change the code that produces a number and the run would still record
    `git_dirty: false`. This test makes adding a package and forgetting the list a
    test failure rather than a silent provenance hole.
    """
    import subprocess

    from lakehouse.runmeta import MEASUREMENT_INPUT_PATHS

    tracked = subprocess.run(
        ["git", "ls-files", "*.py"],  # noqa: S607 - git from PATH, fixed argv, no shell
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    covered = set(MEASUREMENT_INPUT_PATHS)
    uncovered = sorted(
        {
            path.split("/", 1)[0] if "/" in path else path
            for path in tracked
            if (path.split("/", 1)[0] if "/" in path else path) not in covered
            and not ("/" not in path and "*.py" in covered)
        }
    )
    assert not uncovered, (
        f"tracked Python lives in {uncovered}, which git_dirty does not inspect. "
        "Add it to MEASUREMENT_INPUT_PATHS in lakehouse/runmeta.py, or a change "
        "there will not mark a measurement's tree dirty."
    )
