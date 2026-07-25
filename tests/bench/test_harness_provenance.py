"""Benchmark trial field names must describe what was actually measured."""

from __future__ import annotations

from dataclasses import fields

from bench.harness import Trial


def test_trial_rss_is_named_as_a_cumulative_process_high_water_mark():
    names = {field.name for field in fields(Trial)}

    assert "process_peak_rss_gb_cumulative" in names
    assert "peak_rss_gb" not in names
    assert "git_dirty" in names
