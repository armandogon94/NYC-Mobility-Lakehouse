"""Severity gating, quarantine accounting, and the generated dbt macro.

The load-bearing assertion is the accounting invariant. If
``count(clean) + count(quarantine) != count(silver)`` then rows went missing, and
the whole data-quality story collapses: a scorecard that reports on a set it has
silently shrunk is worse than no scorecard.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from cfg.schema import ScopeConfig, load_dq
from dq.engine import (
    error_predicate_sql,
    evaluate_scope,
    write_error_predicate_macro,
)
from dq.rules import RULES
from dq.severity import Breach, breaches, error_rules, rules_for, warn_rules
from lakehouse.layout import partition_file

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
COMMITTED_MACRO = REPO_ROOT / "dbt" / "macros" / "dq_error_predicate.sql"

SILVER_ROWS = """
SELECT * FROM (VALUES
  ('yellow','k1',TIMESTAMP '2025-06-01 08:00:00',TIMESTAMP '2025-06-01 08:20:00',
   142,238,3.2,1200,15.0,3.0,0.0,4.0,0.75,22.75,NULL::DOUBLE,1::BIGINT),
  ('yellow','k2',TIMESTAMP '2009-01-01 08:00:00',TIMESTAMP '2009-01-01 08:20:00',
   142,238,3.2,1200,15.0,3.0,0.0,4.0,0.0,22.0,NULL::DOUBLE,1::BIGINT),
  ('yellow','k3',TIMESTAMP '2025-06-01 09:00:00',TIMESTAMP '2025-06-01 08:00:00',
   142,238,3.2,-3600,15.0,3.0,0.0,4.0,0.0,22.0,NULL::DOUBLE,1::BIGINT),
  ('yellow','k4',TIMESTAMP '2025-06-02 09:00:00',TIMESTAMP '2025-06-02 09:20:00',
   999,238,3.0,1200,15.0,0.0,0.0,0.0,0.0,15.0,NULL::DOUBLE,1::BIGINT),
  ('yellow','k5',TIMESTAMP '2025-06-03 09:00:00',TIMESTAMP '2025-06-03 09:20:00',
   142,238,3.0,1200,-15.0,0.0,0.0,0.0,0.0,-15.0,NULL::DOUBLE,1::BIGINT)
) AS t(service, trip_id, pickup_ts, dropoff_ts, pu_location_id, do_location_id,
       trip_miles, trip_seconds, base_fare, tips, tolls, surcharges,
       cbd_congestion_fee, total_amount, driver_pay, passenger_count)
"""


@pytest.fixture
def silver_lake(con, lake_root):
    """A one-partition silver lake with 5 rows: 1 clean, 3 ERROR-failing, 1 WARN-only."""
    path = partition_file(lake_root, "silver", "yellow", 2025, 6)
    path.parent.mkdir(parents=True, exist_ok=True)
    con.execute(f"COPY ({SILVER_ROWS}) TO '{path}' (FORMAT parquet)")
    return lake_root


@pytest.fixture
def scope():
    return ScopeConfig(
        name="ci",
        description="dq engine fixture",
        source="sample",
        services=("yellow",),
        months=("2025-06",),
        local_threads=2,
        http_sleep_s=0.0,
    )


# ── severity selection ───────────────────────────────────────────────────────
def test_error_and_warn_rules_partition_the_rule_set():
    config = load_dq()
    assert len(error_rules(config)) + len(warn_rules(config)) == len(config.rules)


def test_the_headline_rule_is_error_severity():
    assert load_dq().by_id("pickup_ts_in_file_month").severity == "error"


def test_fhvhv_is_excluded_from_fare_reconciliation():
    # Its total is DERIVED from exactly those components, so the rule would be
    # tautological; it would report a perfect 0% and mean nothing.
    ids = {r.rule_id for r in rules_for(load_dq(), "fhvhv")}
    assert "fare_components_reconcile" not in ids


def test_yellow_gets_the_fare_reconciliation_rule():
    ids = {r.rule_id for r in rules_for(load_dq(), "yellow")}
    assert "fare_components_reconcile" in ids


def test_breach_only_reported_above_threshold():
    config = load_dq()
    rows = [
        {
            "rule_id": "pickup_ts_in_file_month",
            "service": "yellow",
            "year": 2025,
            "month": 6,
            "fail_rate": 0.5,
        },
        {
            "rule_id": "dropoff_after_pickup",
            "service": "yellow",
            "year": 2025,
            "month": 6,
            "fail_rate": 0.0001,
        },
    ]
    found = breaches(rows, config)
    assert [b.rule_id for b in found] == ["pickup_ts_in_file_month"]


def test_error_breach_halts_but_warn_does_not():
    assert Breach("x", "yellow", 2025, 6, 0.5, 0.1, "error").halts_build is True
    assert Breach("x", "yellow", 2025, 6, 0.5, 0.1, "warn").halts_build is False


def test_breach_description_uses_four_decimal_places():
    # Several real rates are ~0.001-0.01 %. Two decimals renders them 0.00% and
    # deletes the finding rather than reporting it.
    text = Breach("r", "yellow", 2025, 3, 0.000041, 0.0, "error").describe()
    assert "0.0041%" in text


# ── the generated macro is the single source of truth ────────────────────────
def test_error_predicate_includes_the_window_grain_uniqueness_rule():
    sql = error_predicate_sql("yellow", load_dq(), 2025, 6)
    assert "_trip_id_group_size = 1" in sql


def test_error_predicate_includes_every_filterable_error_rule():
    config = load_dq()
    sql = error_predicate_sql("yellow", config, 2025, 6)
    expected = [
        r for r in error_rules(config, "yellow") if RULES[r.rule_id].grain in {"row", "window"}
    ]
    # Count the TOP-LEVEL conjunctions only: individual predicates contain their own
    # ANDs (e.g. "pickup_ts IS NOT NULL AND date_trunc(...) = ..."), so a naive
    # count of " AND " over-counts and the test would pass for the wrong reason.
    assert sql.count(") AND (") == len(expected) - 1


def test_committed_macro_is_current(tmp_path):
    # The macro is generated from dq/rules.py. If it drifts, the marts and the DQ
    # fact table stop agreeing on the quarantine boundary and the accounting
    # invariant becomes meaningless.
    regenerated = write_error_predicate_macro(load_dq(), tmp_path)
    assert COMMITTED_MACRO.exists(), "run `make dq` to generate dbt/macros/dq_error_predicate.sql"
    assert regenerated.read_text(encoding="utf-8") == COMMITTED_MACRO.read_text(encoding="utf-8"), (
        "dbt/macros/dq_error_predicate.sql is stale; regenerate with `make dq`"
    )


def test_generated_macro_is_partition_agnostic(tmp_path):
    text = write_error_predicate_macro(load_dq(), tmp_path).read_text(encoding="utf-8")
    assert "make_date(year, month, 1)" in text
    assert "9999" not in text, "the placeholder year must be replaced by the hive columns"


def test_generated_macro_covers_all_three_services(tmp_path):
    text = write_error_predicate_macro(load_dq(), tmp_path).read_text(encoding="utf-8")
    for service in ("yellow", "green", "fhvhv"):
        assert f"WHEN '{service}'" in text
    assert "ELSE false" in text, "an unknown service must quarantine, not pass silently"


# ── evaluation and the accounting invariant ──────────────────────────────────
def test_evaluate_scope_writes_one_fact_per_applicable_rule(con, silver_lake, scope, tmp_path):
    summary = evaluate_scope(con, scope, load_dq(), lake_root=silver_lake, dbt_dir=tmp_path)
    expected = len(rules_for(load_dq(), "yellow"))
    assert summary["cells"] == expected
    assert summary["rows_checked"] == 5


def test_facts_land_in_the_fact_table(con, silver_lake, scope, tmp_path):
    summary = evaluate_scope(con, scope, load_dq(), lake_root=silver_lake, dbt_dir=tmp_path)
    rows = con.execute(
        "SELECT count(*) FROM gold.fct_data_quality WHERE run_id = ?", [summary["run_id"]]
    ).fetchone()
    assert rows[0] == summary["cells"]


def test_fact_table_records_the_git_sha(con, silver_lake, scope, tmp_path):
    summary = evaluate_scope(con, scope, load_dq(), lake_root=silver_lake, dbt_dir=tmp_path)
    shas = con.execute(
        "SELECT DISTINCT git_sha FROM gold.fct_data_quality WHERE run_id = ?",
        [summary["run_id"]],
    ).fetchall()
    assert shas == [(summary["git_sha"],)]


def test_error_failing_rows_are_quarantined_not_deleted(con, silver_lake, scope, tmp_path):
    evaluate_scope(con, scope, load_dq(), lake_root=silver_lake, dbt_dir=tmp_path)
    quarantined = con.execute(
        "SELECT trip_id, failed_rules FROM gold.quarantine_trip ORDER BY trip_id"
    ).fetchall()
    ids = [t for t, _ in quarantined]
    assert ids == ["k2", "k3", "k4"]
    reasons = dict(quarantined)
    assert "pickup_ts_in_file_month" in reasons["k2"]
    assert "dropoff_after_pickup" in reasons["k3"]
    assert "pu_location_id_in_zone_dim" in reasons["k4"]


def test_warn_only_rows_stay_out_of_quarantine(con, silver_lake, scope, tmp_path):
    # k5 has a negative total, which is WARN. It must remain in the mart: a
    # negative total is a real refund, and deleting it biases revenue upward.
    evaluate_scope(con, scope, load_dq(), lake_root=silver_lake, dbt_dir=tmp_path)
    ids = [t for (t,) in con.execute("SELECT trip_id FROM gold.quarantine_trip").fetchall()]
    assert "k5" not in ids


def test_accounting_invariant_holds(con, silver_lake, scope, tmp_path):
    # count(clean) + count(quarantine) == count(silver). Nothing may vanish.
    evaluate_scope(con, scope, load_dq(), lake_root=silver_lake, dbt_dir=tmp_path)
    path = partition_file(silver_lake, "silver", "yellow", 2025, 6)
    silver = con.execute(f"SELECT count(*) FROM read_parquet('{path}')").fetchone()[0]
    quarantine = con.execute("SELECT count(*) FROM gold.quarantine_trip").fetchone()[0]
    keep = error_predicate_sql("yellow", load_dq(), 2025, 6)
    clean = con.execute(
        "SELECT count(*) FROM ("
        f"SELECT *, count(*) OVER (PARTITION BY trip_id) AS _trip_id_group_size "
        f"FROM read_parquet('{path}')"
        f") WHERE coalesce(({keep}), false)"
    ).fetchone()[0]
    assert clean + quarantine == silver == 5


def test_re_evaluating_does_not_duplicate_quarantine_rows(con, silver_lake, scope, tmp_path):
    evaluate_scope(con, scope, load_dq(), lake_root=silver_lake, dbt_dir=tmp_path)
    first = con.execute("SELECT count(*) FROM gold.quarantine_trip").fetchone()[0]
    evaluate_scope(con, scope, load_dq(), lake_root=silver_lake, dbt_dir=tmp_path)
    second = con.execute("SELECT count(*) FROM gold.quarantine_trip").fetchone()[0]
    assert first == second, "quarantine must be replaced per partition, not appended"


def test_both_rows_in_a_repeated_fingerprint_group_are_quarantined(
    con, silver_lake, scope, tmp_path
):
    path = partition_file(silver_lake, "silver", "yellow", 2025, 6)
    duplicate_rows = """
    SELECT * FROM (VALUES
      ('yellow','repeat',TIMESTAMP '2025-06-01 08:00:00',
       TIMESTAMP '2025-06-01 08:20:00',142,238,3.2,1200,15.0,3.0,0.0,4.0,
       0.75,22.75,NULL::DOUBLE,1::BIGINT),
      ('yellow','repeat',TIMESTAMP '2025-06-01 08:00:00',
       TIMESTAMP '2025-06-01 08:20:00',142,238,3.2,1200,15.0,3.0,0.0,4.0,
       0.75,22.75,NULL::DOUBLE,1::BIGINT)
    ) AS t(service, trip_id, pickup_ts, dropoff_ts, pu_location_id, do_location_id,
           trip_miles, trip_seconds, base_fare, tips, tolls, surcharges,
           cbd_congestion_fee, total_amount, driver_pay, passenger_count)
    """
    con.execute(f"COPY ({duplicate_rows}) TO '{path}' (FORMAT parquet)")

    summary = evaluate_scope(con, scope, load_dq(), lake_root=silver_lake, dbt_dir=tmp_path)
    duplicate_fact = next(
        fact for fact in summary["facts"] if fact["rule_id"] == "trip_id_unique_within_partition"
    )
    quarantined = con.execute(
        "SELECT trip_id, failed_rules FROM gold.quarantine_trip ORDER BY quarantined_at"
    ).fetchall()

    assert duplicate_fact["rows_failed"] == 2
    assert quarantined == [
        ("repeat", "trip_id_unique_within_partition"),
        ("repeat", "trip_id_unique_within_partition"),
    ]


def test_missing_partition_is_skipped_not_fatal(con, lake_root, scope, tmp_path):
    summary = evaluate_scope(con, scope, load_dq(), lake_root=lake_root, dbt_dir=tmp_path)
    assert summary["partitions_evaluated"] == 0
    assert summary["cells"] == 0
