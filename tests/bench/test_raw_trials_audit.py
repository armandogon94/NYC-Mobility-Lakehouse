"""The published benchmark aggregate must remain auditable from a clone."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from bench.audit import validate_summary_raw_trials

REPO_ROOT = Path(__file__).resolve().parents[2]
SUMMARY = REPO_ROOT / "reports/benchmarks/summary.json"


def test_published_summary_matches_its_raw_trials():
    summary = json.loads(SUMMARY.read_text(encoding="utf-8"))

    validate_summary_raw_trials(summary, repo_root=REPO_ROOT)


def test_summary_cites_the_run_id_present_in_every_raw_trial():
    summary = json.loads(SUMMARY.read_text(encoding="utf-8"))
    raw_path = REPO_ROOT / summary["raw_trials"]
    trial_run_ids = {
        json.loads(line)["run_id"]
        for line in raw_path.read_text(encoding="utf-8").splitlines()
        if line
    }

    assert trial_run_ids == {summary["trials_run_id"]}
    assert summary["run_meta"]["run_id"] == summary["trials_run_id"]


def test_raw_trials_audit_rejects_a_stale_digest():
    summary = json.loads(SUMMARY.read_text(encoding="utf-8"))
    summary["raw_trials_sha256"] = "0" * 64

    with pytest.raises(ValueError, match="sha256"):
        validate_summary_raw_trials(summary, repo_root=REPO_ROOT)


def test_raw_trials_audit_rejects_a_hand_edited_cell_aggregate():
    summary = json.loads(SUMMARY.read_text(encoding="utf-8"))
    summary["cells"][0]["p50"] = 999999.0

    with pytest.raises(ValueError, match="p50 differs from raw trials"):
        validate_summary_raw_trials(summary, repo_root=REPO_ROOT)
