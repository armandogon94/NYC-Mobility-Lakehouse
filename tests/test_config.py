"""Every file in cfg/ validates against cfg/schema.py.

A typo in a YAML file must fail here, in under a second, rather than forty
minutes into a 159-file backfill.
"""

from __future__ import annotations

import pytest

from cfg.schema import (
    SERVICES,
    load_bench,
    load_dq,
    load_scope,
    load_sources,
    month_range,
)

SCOPES = ("ci", "smoke", "dev", "full")


@pytest.mark.parametrize("name", SCOPES)
def test_every_scope_validates(name):
    scope = load_scope(name)
    assert scope.name == name
    assert scope.months
    assert scope.services


@pytest.mark.parametrize("name", SCOPES)
def test_remote_threads_never_exceed_two(name):
    # Threads are the CloudFront rate-limit dial, not the CPU dial (ADR-0003).
    assert load_scope(name).remote_threads <= 2


def test_scope_file_counts_match_the_documented_shape():
    assert load_scope("ci").n_files == 3
    assert load_scope("smoke").n_files == 3
    assert load_scope("dev").n_files == 36
    # 2022-01..2026-05 is 53 months across 3 services.
    assert load_scope("full").n_files == 159


def test_ci_scope_is_offline():
    assert load_scope("ci").source == "sample"


def test_full_scope_is_bounded_per_run():
    full = load_scope("full")
    assert full.max_files_per_run < full.n_files, (
        "SCOPE=full must be a sequence of bounded sessions, not one unbounded command"
    )
    assert full.http_sleep_s >= 5.0


def test_partitions_expand_to_service_year_month():
    smoke = load_scope("smoke")
    parts = smoke.partitions()
    assert len(parts) == smoke.n_files
    assert ("yellow", 2025, 6) in parts


def test_sources_cover_every_service():
    sources = load_sources()
    assert {s.service for s in sources.services} == set(SERVICES)
    for service in SERVICES:
        assert sources.by_service(service).filename_template


def test_source_drift_axes_are_spelled_out_not_normalised():
    sources = load_sources()
    # Axis 2: case drift. If someone "helpfully" lower-cases these, the yellow
    # airport fee silently becomes NULL and Table 6 quietly changes.
    assert sources.by_service("yellow").airport_fee_col == "Airport_fee"
    assert sources.by_service("fhvhv").airport_fee_col == "airport_fee"
    # Axis 3: cross-service timestamp naming.
    assert sources.by_service("yellow").pickup_col == "tpep_pickup_datetime"
    assert sources.by_service("green").pickup_col == "lpep_pickup_datetime"
    assert sources.by_service("fhvhv").pickup_col == "pickup_datetime"


def test_dropped_columns_always_carry_a_reason():
    for spec in load_sources().services:
        if spec.dropped_cols:
            assert spec.dropped_reason.strip(), f"{spec.service} drops columns with no reason"


def test_all_fourteen_dq_rules_present_and_unique():
    dq = load_dq()
    assert len(dq.rules) == 14
    assert len({r.rule_id for r in dq.rules}) == 14


def test_dq_rules_reference_only_known_services():
    for rule in load_dq().rules:
        assert set(rule.services) <= set(SERVICES)


def test_the_six_spec_mandated_rules_are_marked_as_such():
    origins = {r.rule_id: r.origin for r in load_dq().rules}
    assert sum(1 for o in origins.values() if o == "spec-mandated") == 6
    assert origins["pickup_ts_in_file_month"] == "spec-mandated"


def test_headline_dq_rule_is_error_severity():
    rule = load_dq().by_id("pickup_ts_in_file_month")
    assert rule.severity == "error"


def test_bench_protocol_meets_the_statistical_floor():
    bench = load_bench()
    assert bench.repeats >= 7, "p95 over fewer than 7 trials is not a p95 (AC-10)"
    assert bench.warmups >= 1
    assert bench.bootstrap_resamples >= 1000
    assert len(bench.queries) == 10
    assert len(bench.backends) == 4
    assert len(bench.ablations) == 6


def test_month_range_is_inclusive_and_zero_padded():
    assert month_range("2025-11", "2026-02") == ["2025-11", "2025-12", "2026-01", "2026-02"]
    assert month_range("2025-01", "2025-01") == ["2025-01"]


def test_month_range_rejects_reversed_bounds():
    with pytest.raises(ValueError, match="precedes"):
        month_range("2025-06", "2025-01")


def test_month_range_rejects_unpadded_month():
    with pytest.raises(ValueError, match="malformed"):
        month_range("2025-6", "2025-12")


def test_unknown_key_in_a_scope_is_rejected(tmp_path):
    (tmp_path / "scope_bogus.yaml").write_text(
        "name: bogus\ndescription: x\nservices: [yellow]\nmonths: ['2025-01']\nnope: 1\n",
        encoding="utf-8",
    )
    with pytest.raises(Exception, match="nope|extra"):
        load_scope("bogus", cfg_dir=tmp_path)


def test_unpadded_month_in_a_scope_is_rejected(tmp_path):
    (tmp_path / "scope_bogus.yaml").write_text(
        "name: bogus\ndescription: x\nservices: [yellow]\nmonths: ['2025-6']\n",
        encoding="utf-8",
    )
    with pytest.raises(Exception, match="zero-padded|YYYY-MM"):
        load_scope("bogus", cfg_dir=tmp_path)
