"""The 14 data-quality rules, as **pure SQL predicates**. Zero I/O.

This is the file that justifies the repo. "I cleaned the data" is a claim.
*"0.0041 % of 2025-03 yellow rows carry a pickup timestamp outside the file's
declared month, here is the predicate, here is the trend"* is evidence.

Keeping the predicates pure has three consequences that matter:

* they are unit-testable against a hand-labelled 50-row fixture, so the rules
  themselves are verified rather than assumed;
* they compose into one aggregate query per partition instead of 14 scans;
* nothing here can quietly delete a row, because nothing here executes anything.

Each predicate is written so that **TRUE means the row is good**. The engine
counts ``NOT (predicate)`` as failures, and NULL-safety is handled explicitly per
rule rather than left to SQL's three-valued logic: an unhandled NULL silently
becomes "not a failure", which is exactly how a data-quality report ends up
reporting zero problems.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Final

#: The date the Manhattan CBD congestion charge took effect.
CBD_EFFECTIVE_DATE: Final[str] = "2025-01-05"

#: TLC zone ids run 1..265 inclusive; 264 and 265 are the "unknown" sentinels and
#: are deliberately treated as VALID here. They are a legitimate upstream value,
#: not a data error, and counting them as failures would inflate the rate with
#: something the city documents.
MIN_ZONE_ID: Final[int] = 1
MAX_ZONE_ID: Final[int] = 265

#: A trip may not exceed 24 hours or fall below one second.
MIN_TRIP_SECONDS: Final[int] = 1
MAX_TRIP_SECONDS: Final[int] = 86_400

#: Beyond 500 miles the meter, not the driver, is at fault.
MAX_TRIP_MILES: Final[float] = 500.0

#: Fare components must reconcile to the total within two cents.
FARE_TOLERANCE: Final[float] = 0.02


@dataclass(frozen=True, slots=True)
class Rule:
    """One data-quality rule.

    Attributes
    ----------
    rule_id
        Matches an entry in ``cfg/dq_rules.yaml``.
    predicate
        Callable producing SQL that is TRUE for a **good** row. Takes the partition
        year and month, because rule 1 needs to know what month the file claims to
        be.
    grain
        ``row`` rules evaluate directly per row. ``window`` rules evaluate per
        row after the engine attaches a partition-level window value.
    """

    rule_id: str
    predicate: Callable[[int, int], str]
    grain: str = "row"


def _pickup_ts_in_file_month(year: int, month: int) -> str:
    """The trip was picked up in the month the file declares.

    The headline finding. The city's 2025 files contain trips timestamped
    2007-12, 2008-12 and 2009-01. A NULL pickup timestamp is also a failure: a
    trip with no start time cannot be in the right month.

    Parameters
    ----------
    year, month
        The partition's declared year and month.

    Returns
    -------
    str
        SQL predicate, TRUE for a good row.
    """
    return (
        f"pickup_ts IS NOT NULL AND date_trunc('month', pickup_ts) = make_date({year}, {month}, 1)"
    )


def _dropoff_after_pickup(_year: int, _month: int) -> str:
    """The trip ended after it started.

    Parameters
    ----------
    _year, _month
        Unused; present so every predicate has one signature.

    Returns
    -------
    str
        SQL predicate.
    """
    return "pickup_ts IS NOT NULL AND dropoff_ts IS NOT NULL AND dropoff_ts > pickup_ts"


def _total_amount_non_negative(_year: int, _month: int) -> str:
    """The total charged is not negative.

    Negative totals are real in this feed and are believed to be refunds or
    adjustments booked as trips. They are recorded, never deleted: silently
    dropping them biases every revenue metric upward.

    Parameters
    ----------
    _year, _month
        Unused.

    Returns
    -------
    str
        SQL predicate. NULL totals pass; that is rule 5's business, not this one.
    """
    return "total_amount IS NULL OR total_amount >= 0"


def _distance_positive_when_fare_positive(_year: int, _month: int) -> str:
    """A trip that charged money also went somewhere.

    Parameters
    ----------
    _year, _month
        Unused.

    Returns
    -------
    str
        SQL predicate.
    """
    return "NOT (coalesce(trip_miles, 0) = 0 AND coalesce(total_amount, 0) > 0)"


def _fare_components_reconcile(_year: int, _month: int) -> str:
    """Published components add up to the published total, to within two cents.

    fhvhv is excluded in ``cfg/dq_rules.yaml`` because its total is *derived* from
    exactly these components, which would make the rule tautological there.

    Parameters
    ----------
    _year, _month
        Unused.

    Returns
    -------
    str
        SQL predicate.
    """
    parts = (
        "coalesce(base_fare, 0) + coalesce(tips, 0) + coalesce(tolls, 0) "
        "+ coalesce(surcharges, 0) + coalesce(cbd_congestion_fee, 0)"
    )
    return f"total_amount IS NULL OR abs(({parts}) - total_amount) <= {FARE_TOLERANCE}"


def _passenger_count_not_null(_year: int, _month: int) -> str:
    """The street-hail services recorded how many people were in the vehicle.

    Parameters
    ----------
    _year, _month
        Unused.

    Returns
    -------
    str
        SQL predicate.
    """
    return "passenger_count IS NOT NULL"


def _pu_location_id_in_zone_dim(_year: int, _month: int) -> str:
    """The pickup zone id lies inside the TLC dimension's numeric id range.

    This is a range check, not a join. It does not prove that every integer in
    the interval is present in the loaded dimension.

    Parameters
    ----------
    _year, _month
        Unused.

    Returns
    -------
    str
        SQL predicate.
    """
    return f"pu_location_id BETWEEN {MIN_ZONE_ID} AND {MAX_ZONE_ID}"


def _do_location_id_in_zone_dim(_year: int, _month: int) -> str:
    """The dropoff zone id lies inside the TLC dimension's numeric id range.

    This is a range check, not a join. It does not prove that every integer in
    the interval is present in the loaded dimension.

    Parameters
    ----------
    _year, _month
        Unused.

    Returns
    -------
    str
        SQL predicate.
    """
    return f"do_location_id BETWEEN {MIN_ZONE_ID} AND {MAX_ZONE_ID}"


def _trip_duration_within_bounds(_year: int, _month: int) -> str:
    """Duration is between one second and 24 hours.

    Parameters
    ----------
    _year, _month
        Unused.

    Returns
    -------
    str
        SQL predicate.
    """
    return f"trip_seconds BETWEEN {MIN_TRIP_SECONDS} AND {MAX_TRIP_SECONDS}"


def _trip_miles_within_bounds(_year: int, _month: int) -> str:
    """Distance is under 500 miles.

    Parameters
    ----------
    _year, _month
        Unused.

    Returns
    -------
    str
        SQL predicate.
    """
    return f"trip_miles IS NOT NULL AND trip_miles >= 0 AND trip_miles < {MAX_TRIP_MILES}"


def _cbd_fee_only_after_effective_date(_year: int, _month: int) -> str:
    """No CBD congestion fee was charged before the charge existed.

    A nonzero fee on a pre-2025-01-05 trip means either a corrupt timestamp or a
    mis-booked fee, and either is worth knowing about.

    Parameters
    ----------
    _year, _month
        Unused.

    Returns
    -------
    str
        SQL predicate.
    """
    return (
        "cbd_congestion_fee IS NULL OR cbd_congestion_fee = 0 "
        f"OR pickup_ts >= DATE '{CBD_EFFECTIVE_DATE}'"
    )


def _service_value_in_enum(_year: int, _month: int) -> str:
    """The service label is one of the three known services.

    Parameters
    ----------
    _year, _month
        Unused.

    Returns
    -------
    str
        SQL predicate.
    """
    return "service IN ('yellow', 'green', 'fhvhv')"


def _null_by_construction_contract(_year: int, _month: int) -> str:
    """The conform layer did not invent a value the source does not publish.

    ``driver_pay`` must be NULL for yellow and green; ``passenger_count`` must be
    NULL for fhvhv. This is the assertion that the schema-drift handling is honest
    rather than merely tidy.

    Parameters
    ----------
    _year, _month
        Unused.

    Returns
    -------
    str
        SQL predicate.
    """
    return "CASE service WHEN 'fhvhv' THEN passenger_count IS NULL ELSE driver_pay IS NULL END"


def _trip_id_unique_within_partition(_year: int, _month: int) -> str:
    """Window-grain rule: no two rows share a conformed row fingerprint.

    Every row in a repeated fingerprint group fails. This lets the scorecard,
    quarantine table, and clean marts use the same boundary. A repeated
    fingerprint proves repeated conformed content, not a publisher-assigned
    duplicate identifier.

    Parameters
    ----------
    _year, _month
        Unused.

    Returns
    -------
    str
        SQL predicate, true only for a singleton fingerprint group.
    """
    return "_trip_id_group_size = 1"


#: Every rule, keyed by id. The order matches cfg/dq_rules.yaml, and
#: tests/dq/test_rules.py asserts the two agree exactly: a rule configured but
#: not implemented (or vice versa) is a silently missing check.
RULES: Final[dict[str, Rule]] = {
    "pickup_ts_in_file_month": Rule("pickup_ts_in_file_month", _pickup_ts_in_file_month),
    "dropoff_after_pickup": Rule("dropoff_after_pickup", _dropoff_after_pickup),
    "total_amount_non_negative": Rule("total_amount_non_negative", _total_amount_non_negative),
    "distance_positive_when_fare_positive": Rule(
        "distance_positive_when_fare_positive", _distance_positive_when_fare_positive
    ),
    "fare_components_reconcile": Rule("fare_components_reconcile", _fare_components_reconcile),
    "passenger_count_not_null": Rule("passenger_count_not_null", _passenger_count_not_null),
    "pu_location_id_in_zone_dim": Rule("pu_location_id_in_zone_dim", _pu_location_id_in_zone_dim),
    "do_location_id_in_zone_dim": Rule("do_location_id_in_zone_dim", _do_location_id_in_zone_dim),
    "trip_duration_within_bounds": Rule(
        "trip_duration_within_bounds", _trip_duration_within_bounds
    ),
    "trip_miles_within_bounds": Rule("trip_miles_within_bounds", _trip_miles_within_bounds),
    "cbd_fee_only_after_effective_date": Rule(
        "cbd_fee_only_after_effective_date", _cbd_fee_only_after_effective_date
    ),
    "service_value_in_enum": Rule("service_value_in_enum", _service_value_in_enum),
    "trip_id_unique_within_partition": Rule(
        "trip_id_unique_within_partition", _trip_id_unique_within_partition, grain="window"
    ),
    "null_by_construction_contract": Rule(
        "null_by_construction_contract", _null_by_construction_contract
    ),
}


def predicate(rule_id: str, year: int, month: int) -> str:
    """Return the SQL predicate for a rule at a given partition.

    Parameters
    ----------
    rule_id
        Rule identifier.
    year, month
        Partition keys, needed by ``pickup_ts_in_file_month``.

    Returns
    -------
    str
        SQL that is TRUE for a good row.

    Raises
    ------
    KeyError
        If the rule is not implemented.
    """
    if rule_id not in RULES:
        raise KeyError(
            f"no predicate implemented for rule {rule_id!r}. cfg/dq_rules.yaml and dq/rules.py "
            "must agree exactly: a configured rule with no implementation is a check that "
            "silently never runs."
        )
    return RULES[rule_id].predicate(year, month)


def failure_expression(rule_id: str, year: int, month: int) -> str:
    """Return an aggregate expression counting failing rows for a rule.

    Parameters
    ----------
    rule_id
        Rule identifier.
    year, month
        Partition keys.

    Returns
    -------
    str
        A SQL aggregate expression yielding the failure count for the partition.
    """
    rule = RULES[rule_id]
    # coalesce(): an unhandled NULL would evaluate to NULL and be counted as
    # "not a failure", which is precisely how a DQ report ends up reporting zero
    # problems on dirty data.
    return f"count(*) FILTER (WHERE NOT coalesce({rule.predicate(year, month)}, false))"
