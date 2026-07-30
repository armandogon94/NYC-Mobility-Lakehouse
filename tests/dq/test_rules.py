"""All 14 predicates against a hand-labelled fixture.

Every row below has a known verdict written next to it. That is the whole point:
a data-quality rule that has never been shown a row it should reject is not a
rule, it is a comment. Each test asserts both directions: the rule fires on the
bad rows AND leaves the good ones alone, because a predicate that rejects
everything also "catches" every defect.
"""

from __future__ import annotations

import pytest

from cfg.schema import load_dq
from dq.rules import RULES, failure_expression, predicate

# One synthetic silver partition, service=yellow, year=2025, month=6.
# Column order matches UNIFIED_TRIP_SCHEMA.
FIXTURE = """
SELECT * FROM (VALUES
  -- (label, service, trip_id, pickup, dropoff, pu, do, miles, secs, base, tips,
  --  tolls, surch, cbd, total, driver_pay, pax)
  ('good_1','yellow','a',TIMESTAMP '2025-06-01 08:00:00',TIMESTAMP '2025-06-01 08:20:00',
   142,238,3.2,1200,15.0,3.0,0.0,4.0,0.75,22.75,NULL,1),
  ('good_2','yellow','b',TIMESTAMP '2025-06-15 12:00:00',TIMESTAMP '2025-06-15 12:10:00',
   1,265,1.0,600,8.0,1.0,0.0,2.0,0.0,11.0,NULL,2),
  ('ancient_ts','yellow','c',TIMESTAMP '2009-01-01 08:00:00',TIMESTAMP '2009-01-01 08:20:00',
   142,238,3.2,1200,15.0,3.0,0.0,4.0,0.0,22.0,NULL,1),
  ('null_pickup','yellow','d',NULL,TIMESTAMP '2025-06-01 08:20:00',
   142,238,3.2,1200,15.0,3.0,0.0,4.0,0.0,22.0,NULL,1),
  ('reversed_ts','yellow','e',TIMESTAMP '2025-06-01 09:00:00',TIMESTAMP '2025-06-01 08:00:00',
   142,238,3.2,-3600,15.0,3.0,0.0,4.0,0.0,22.0,NULL,1),
  ('zero_duration','yellow','f',TIMESTAMP '2025-06-01 09:00:00',TIMESTAMP '2025-06-01 09:00:00',
   142,238,0.0,0,15.0,3.0,0.0,4.0,0.0,22.0,NULL,1),
  ('negative_total','yellow','g',TIMESTAMP '2025-06-02 09:00:00',TIMESTAMP '2025-06-02 09:20:00',
   142,238,3.0,1200,-15.0,0.0,0.0,0.0,0.0,-15.0,NULL,1),
  ('zero_miles_paid','yellow','h',TIMESTAMP '2025-06-03 09:00:00',TIMESTAMP '2025-06-03 09:20:00',
   142,238,0.0,1200,15.0,0.0,0.0,0.0,0.0,15.0,NULL,1),
  ('unreconciled','yellow','i',TIMESTAMP '2025-06-04 09:00:00',TIMESTAMP '2025-06-04 09:20:00',
   142,238,3.0,1200,15.0,0.0,0.0,0.0,0.0,99.0,NULL,1),
  ('null_pax','yellow','j',TIMESTAMP '2025-06-05 09:00:00',TIMESTAMP '2025-06-05 09:20:00',
   142,238,3.0,1200,15.0,0.0,0.0,0.0,0.0,15.0,NULL,NULL),
  ('bad_pu_zone','yellow','k',TIMESTAMP '2025-06-06 09:00:00',TIMESTAMP '2025-06-06 09:20:00',
   999,238,3.0,1200,15.0,0.0,0.0,0.0,0.0,15.0,NULL,1),
  ('bad_do_zone','yellow','l',TIMESTAMP '2025-06-07 09:00:00',TIMESTAMP '2025-06-07 09:20:00',
   142,0,3.0,1200,15.0,0.0,0.0,0.0,0.0,15.0,NULL,1),
  ('too_long','yellow','m',TIMESTAMP '2025-06-08 09:00:00',TIMESTAMP '2025-06-09 10:00:00',
   142,238,3.0,90000,15.0,0.0,0.0,0.0,0.0,15.0,NULL,1),
  ('too_far','yellow','n',TIMESTAMP '2025-06-09 09:00:00',TIMESTAMP '2025-06-09 09:20:00',
   142,238,900.0,1200,15.0,0.0,0.0,0.0,0.0,15.0,NULL,1),
  ('early_cbd_fee','yellow','o',TIMESTAMP '2025-06-10 09:00:00',TIMESTAMP '2025-06-10 09:20:00',
   142,238,3.0,1200,15.0,0.0,0.0,0.0,0.0,15.0,NULL,1),
  ('invented_driver_pay','yellow','p',TIMESTAMP '2025-06-11 09:00:00',
   TIMESTAMP '2025-06-11 09:20:00',142,238,3.0,1200,15.0,0.0,0.0,0.0,0.0,15.0,99.0,1)
) AS t(label, service, trip_id, pickup_ts, dropoff_ts, pu_location_id, do_location_id,
       trip_miles, trip_seconds, base_fare, tips, tolls, surcharges, cbd_congestion_fee,
       total_amount, driver_pay, passenger_count)
"""

# The one row that needs a pre-effective-date CBD fee lives in its own fixture,
# because it must have a 2024 pickup and the main fixture is a 2025-06 partition.
EARLY_CBD_FIXTURE = """
SELECT 'yellow' AS service, TIMESTAMP '2024-06-01 09:00:00' AS pickup_ts,
       0.75 AS cbd_congestion_fee
"""


def failing_labels(con, rule_id: str, year: int = 2025, month: int = 6) -> set[str]:
    """Labels of fixture rows the rule rejects."""
    rows = con.execute(
        f"SELECT label FROM ({FIXTURE}) WHERE NOT coalesce(({predicate(rule_id, year, month)}), false)"
    ).fetchall()
    return {label for (label,) in rows}


# ── configuration and implementation must agree exactly ──────────────────────
def test_every_configured_rule_is_implemented():
    configured = {r.rule_id for r in load_dq().rules}
    assert configured == set(RULES), (
        "cfg/dq_rules.yaml and dq/rules.py disagree; a configured rule with no "
        "implementation is a check that silently never runs"
    )


def test_there_are_exactly_fourteen():
    assert len(RULES) == 14


# ── rule 1 ───────────────────────────────────────────────────────────────────
def test_pickup_ts_in_file_month_catches_ancient_and_null(con):
    assert failing_labels(con, "pickup_ts_in_file_month") == {"ancient_ts", "null_pickup"}


def test_pickup_ts_in_file_month_is_month_specific(con):
    # Same fixture, evaluated as if it were the 2025-07 partition: now every June
    # row is out of month. A rule that ignored the partition would return the same
    # answer for both, which is exactly the bug this catches.
    assert len(failing_labels(con, "pickup_ts_in_file_month", 2025, 7)) == 16


# ── rule 2 ───────────────────────────────────────────────────────────────────
def test_dropoff_after_pickup_catches_reversed_zero_and_null(con):
    assert failing_labels(con, "dropoff_after_pickup") == {
        "reversed_ts",
        "zero_duration",
        "null_pickup",
    }


# ── rule 3 ───────────────────────────────────────────────────────────────────
def test_total_amount_non_negative(con):
    assert failing_labels(con, "total_amount_non_negative") == {"negative_total"}


# ── rule 4 ───────────────────────────────────────────────────────────────────
def test_distance_positive_when_fare_positive(con):
    # zero_duration also has 0 miles and a positive fare, so it fails too.
    assert failing_labels(con, "distance_positive_when_fare_positive") == {
        "zero_miles_paid",
        "zero_duration",
    }


def test_zero_miles_with_zero_fare_is_not_a_failure(con):
    rows = con.execute(
        "SELECT count(*) FROM (SELECT 0.0 AS trip_miles, 0.0 AS total_amount) "
        f"WHERE NOT ({predicate('distance_positive_when_fare_positive', 2025, 6)})"
    ).fetchone()
    assert rows[0] == 0


# ── rule 5 ───────────────────────────────────────────────────────────────────
def test_fare_components_reconcile(con):
    assert failing_labels(con, "fare_components_reconcile") == {"unreconciled"}


def test_fare_reconciliation_tolerates_two_cents(con):
    rows = con.execute(
        "SELECT count(*) FROM (SELECT 10.0 AS base_fare, 0.0 AS tips, 0.0 AS tolls, "
        "0.0 AS surcharges, 0.0 AS cbd_congestion_fee, 10.02 AS total_amount) "
        f"WHERE NOT ({predicate('fare_components_reconcile', 2025, 6)})"
    ).fetchone()
    assert rows[0] == 0


def test_fare_reconciliation_rejects_three_cents(con):
    rows = con.execute(
        "SELECT count(*) FROM (SELECT 10.0 AS base_fare, 0.0 AS tips, 0.0 AS tolls, "
        "0.0 AS surcharges, 0.0 AS cbd_congestion_fee, 10.03 AS total_amount) "
        f"WHERE NOT ({predicate('fare_components_reconcile', 2025, 6)})"
    ).fetchone()
    assert rows[0] == 1


# ── rule 6 ───────────────────────────────────────────────────────────────────
def test_passenger_count_not_null(con):
    assert failing_labels(con, "passenger_count_not_null") == {"null_pax"}


# ── rules 7 and 8 ────────────────────────────────────────────────────────────
def test_pu_location_id_in_zone_dim(con):
    assert failing_labels(con, "pu_location_id_in_zone_dim") == {"bad_pu_zone"}


def test_do_location_id_in_zone_dim(con):
    assert failing_labels(con, "do_location_id_in_zone_dim") == {"bad_do_zone"}


def test_zone_265_is_valid_not_a_failure(con):
    # 264/265 are the TLC's documented "unknown" sentinels. Counting them as
    # errors would inflate the rate with something the city publishes on purpose.
    assert "good_2" not in failing_labels(con, "do_location_id_in_zone_dim")


# ── rules 9 and 10 ───────────────────────────────────────────────────────────
def test_trip_duration_within_bounds(con):
    assert failing_labels(con, "trip_duration_within_bounds") == {
        "reversed_ts",
        "zero_duration",
        "too_long",
    }


def test_trip_miles_within_bounds(con):
    assert failing_labels(con, "trip_miles_within_bounds") == {"too_far"}


# ── rule 11 ──────────────────────────────────────────────────────────────────
def test_cbd_fee_before_effective_date_is_caught(con):
    rows = con.execute(
        f"SELECT count(*) FROM ({EARLY_CBD_FIXTURE}) "
        f"WHERE NOT coalesce(({predicate('cbd_fee_only_after_effective_date', 2024, 6)}), false)"
    ).fetchone()
    assert rows[0] == 1


def test_zero_cbd_fee_before_effective_date_is_fine(con):
    rows = con.execute(
        "SELECT count(*) FROM (SELECT TIMESTAMP '2024-06-01' AS pickup_ts, "
        "0.0 AS cbd_congestion_fee) "
        f"WHERE NOT coalesce(({predicate('cbd_fee_only_after_effective_date', 2024, 6)}), false)"
    ).fetchone()
    assert rows[0] == 0


def test_cbd_fee_after_effective_date_is_fine(con):
    assert failing_labels(con, "cbd_fee_only_after_effective_date") == set()


# ── rule 12 ──────────────────────────────────────────────────────────────────
def test_service_value_in_enum_passes_known_services(con):
    assert failing_labels(con, "service_value_in_enum") == set()


def test_service_value_in_enum_rejects_an_unknown_service(con):
    rows = con.execute(
        "SELECT count(*) FROM (SELECT 'purple' AS service) "
        f"WHERE NOT ({predicate('service_value_in_enum', 2025, 6)})"
    ).fetchone()
    assert rows[0] == 1


# ── rule 13 (window grain) ───────────────────────────────────────────────────
def test_trip_id_uniqueness_is_a_window_grain_rule():
    assert RULES["trip_id_unique_within_partition"].grain == "window"


def test_duplicate_trip_ids_are_counted(con):
    rows = con.execute(
        "WITH grouped AS ("
        "SELECT *, count(*) OVER (PARTITION BY trip_id) AS _trip_id_group_size "
        "FROM (SELECT 'x' AS trip_id UNION ALL SELECT 'x' UNION ALL SELECT 'y')"
        ") SELECT "
        + failure_expression("trip_id_unique_within_partition", 2025, 6)
        + " FROM grouped"
    ).fetchone()
    assert rows[0] == 2, "both rows in the repeated fingerprint group must fail"


def test_unique_trip_ids_report_zero(con):
    rows = con.execute(
        "WITH grouped AS ("
        "SELECT *, count(*) OVER (PARTITION BY trip_id) AS _trip_id_group_size "
        "FROM (SELECT 'x' AS trip_id UNION ALL SELECT 'y')"
        ") SELECT "
        + failure_expression("trip_id_unique_within_partition", 2025, 6)
        + " FROM grouped"
    ).fetchone()
    assert rows[0] == 0


# ── rule 14 ──────────────────────────────────────────────────────────────────
def test_null_by_construction_catches_invented_driver_pay(con):
    assert failing_labels(con, "null_by_construction_contract") == {"invented_driver_pay"}


def test_null_by_construction_catches_invented_passenger_count(con):
    rows = con.execute(
        "SELECT count(*) FROM (SELECT 'fhvhv' AS service, 3 AS passenger_count, "
        "NULL::DOUBLE AS driver_pay) "
        f"WHERE NOT coalesce(({predicate('null_by_construction_contract', 2025, 6)}), false)"
    ).fetchone()
    assert rows[0] == 1


# ── NULL handling: the way a DQ report quietly reports zero problems ─────────
@pytest.mark.parametrize("rule_id", sorted(r for r in RULES if RULES[r].grain == "row"))
def test_failure_expression_counts_nulls_as_failures_not_passes(con, rule_id):
    # An unhandled NULL predicate evaluates to NULL, and `count(*) FILTER (WHERE NULL)`
    # counts nothing. Every row-grain rule must coalesce to false.
    assert "coalesce(" in failure_expression(rule_id, 2025, 6)


def test_unknown_rule_id_raises_with_an_actionable_message():
    with pytest.raises(KeyError, match="silently never runs"):
        predicate("no_such_rule", 2025, 6)
