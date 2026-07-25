"""Publication blockers that are cheap enough to prevent mechanically."""

from __future__ import annotations

import importlib.util
import json
import resource
from pathlib import Path
from types import ModuleType

import pytest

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
    assert "| — | — | — |" in silver_row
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
            }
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
            }
        ]
    }

    rendered = report.table5(artifact)

    assert "| — | — |" in rendered
    assert reason in rendered
    assert "None" not in rendered
    assert "0.0" not in rendered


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

    assert rendered == "fd8cd8f (DIRTY WORKING TREE — not reproducible from this commit)"


def test_run_meta_records_working_tree_state(monkeypatch):
    runmeta = load_script("lakehouse/runmeta.py")
    monkeypatch.setattr(runmeta, "git_dirty", lambda: True)

    meta = runmeta.run_meta("ci", "test")

    assert meta["git_dirty"] is True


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
