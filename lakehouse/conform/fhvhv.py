"""Conform high-volume for-hire vehicles (Uber/Lyft) onto ``UNIFIED_TRIP_SCHEMA``.

This is the service that makes the unified schema worth having. It is the largest
by far — 19,868,009 rows in 2025-06 alone, measured — and it agrees with the two
street-hail services on almost no column name:

* ``pickup_datetime`` / ``dropoff_datetime`` — bare, neither ``tpep`` nor ``lpep``.
* ``trip_miles`` rather than ``trip_distance``; ``trip_time`` is **already in
  seconds**, so unlike yellow and green there is no timestamp arithmetic.
* ``base_passenger_fare`` rather than ``fare_amount``; ``tips`` rather than
  ``tip_amount``; ``tolls`` rather than ``tolls_amount``.
* ``airport_fee`` in **lower case** — drift axis 2, the mirror of yellow's
  ``Airport_fee``.
* **There is no ``total_amount`` column.** It is derived here from the published
  components, and the derivation is stated in ``data/README.md`` so nobody mistakes
  it for a published figure. DQ rule 5 (fare reconciliation) deliberately excludes
  fhvhv for exactly this reason: the rule would be tautological.
* ``driver_pay`` exists only here; ``passenger_count`` does not exist at all.
  Both are asserted by DQ rule 14.

Ten dispatch-lifecycle and flag columns are dropped with a stated reason in
``cfg/sources.yaml``; all ten survive untouched in bronze.

Columns verified from the live Parquet footer on 2026-07-25: 25 columns in
``fhvhv_tripdata_2025-06.parquet``.
"""

from __future__ import annotations

from typing import Final

from lakehouse.conform.unified import (
    assert_known_columns,
    assert_required_columns,
    build_select,
    coalesced,
)

SERVICE: Final[str] = "fhvhv"

KNOWN_COLUMNS: Final[frozenset[str]] = frozenset(
    {
        "hvfhs_license_num",
        "dispatching_base_num",
        "originating_base_num",
        "request_datetime",
        "on_scene_datetime",
        "pickup_datetime",
        "dropoff_datetime",
        "PULocationID",
        "DOLocationID",
        "trip_miles",
        "trip_time",
        "base_passenger_fare",
        "tolls",
        "bcf",
        "sales_tax",
        "congestion_surcharge",
        "airport_fee",  # lower case — drift axis 2
        "tips",
        "driver_pay",
        "shared_request_flag",
        "shared_match_flag",
        "access_a_ride_flag",
        "wav_request_flag",
        "wav_match_flag",
        "cbd_congestion_fee",  # 2025-01 onwards only
    }
)

REQUIRED_COLUMNS: Final[frozenset[str]] = frozenset(
    {
        "pickup_datetime",
        "dropoff_datetime",
        "PULocationID",
        "DOLocationID",
        "trip_miles",
        "base_passenger_fare",
    }
)

#: fhvhv's non-CBD surcharge components. `bcf` is the Black Car Fund levy and
#: `sales_tax` the NY State sales tax; neither has a yellow/green analogue, which
#: is why the unified column is a SUM rather than a set of named columns.
_SURCHARGE_PARTS: Final[tuple[str, ...]] = (
    "bcf",
    "sales_tax",
    "congestion_surcharge",
    "airport_fee",
)

DROPPED_COLUMNS: Final[frozenset[str]] = frozenset(
    {
        "hvfhs_license_num",
        "dispatching_base_num",
        "originating_base_num",
        "request_datetime",
        "on_scene_datetime",
        "shared_request_flag",
        "shared_match_flag",
        "access_a_ride_flag",
        "wav_request_flag",
        "wav_match_flag",
    }
)


def _surcharge_sum(available: frozenset[str]) -> str:
    """Sum whichever surcharge components this file vintage actually has.

    Parameters
    ----------
    available
        Column names present in the source file.

    Returns
    -------
    str
        A SQL expression summing the present components with NULLs treated as 0.
    """
    parts = [f'coalesce("{name}", 0)' for name in _SURCHARGE_PARTS if name in available]
    return " + ".join(parts) if parts else "0"


def _derived_total(available: frozenset[str]) -> str:
    """Derive ``total_amount``, which fhvhv does not publish.

    The derivation is base fare + tolls + every surcharge + tips + the CBD fee.
    It is arithmetic over published components, not an estimate — but it *is* a
    derivation, and the README and ``data/README.md`` both say so.

    Parameters
    ----------
    available
        Column names present in the source file.

    Returns
    -------
    str
        A SQL expression for the total charged.
    """
    components = [
        'coalesce("base_passenger_fare", 0)',
        f"coalesce({coalesced('tolls', available, '0')}, 0)",
        _surcharge_sum(available),
        f"coalesce({coalesced('tips', available, '0')}, 0)",
        f"coalesce({coalesced('cbd_congestion_fee', available, '0')}, 0)",
    ]
    return " + ".join(components)


def select_expressions(available: frozenset[str]) -> dict[str, str]:
    """Map fhvhv's columns onto the unified schema.

    Parameters
    ----------
    available
        Column names present in the source file.

    Returns
    -------
    dict
        Unified column name to SQL expression, excluding ``trip_id``.

    Raises
    ------
    UnexpectedColumnError
        If the source carries a column this module does not know.
    MissingRequiredColumnError
        If a required column is absent.
    """
    assert_known_columns(SERVICE, available, KNOWN_COLUMNS)
    assert_required_columns(SERVICE, available, REQUIRED_COLUMNS)
    return {
        "service": "'fhvhv'",
        "pickup_ts": 'CAST("pickup_datetime" AS TIMESTAMP)',
        "dropoff_ts": 'CAST("dropoff_datetime" AS TIMESTAMP)',
        "pu_location_id": 'CAST("PULocationID" AS INTEGER)',
        "do_location_id": 'CAST("DOLocationID" AS INTEGER)',
        "trip_miles": 'CAST("trip_miles" AS DOUBLE)',
        # trip_time is already seconds — no timestamp arithmetic, unlike yellow/green.
        "trip_seconds": f"CAST({coalesced('trip_time', available)} AS BIGINT)",
        "base_fare": 'CAST("base_passenger_fare" AS DOUBLE)',
        "tips": f"CAST({coalesced('tips', available, '0')} AS DOUBLE)",
        "tolls": f"CAST({coalesced('tolls', available, '0')} AS DOUBLE)",
        "surcharges": f"CAST({_surcharge_sum(available)} AS DOUBLE)",
        "cbd_congestion_fee": f"CAST({coalesced('cbd_congestion_fee', available)} AS DOUBLE)",
        # DERIVED, not published. See _derived_total and data/README.md.
        "total_amount": f"CAST({_derived_total(available)} AS DOUBLE)",
        "driver_pay": f"CAST({coalesced('driver_pay', available)} AS DOUBLE)",
        # Null by construction — fhvhv publishes no passenger count (DQ rule 14).
        "passenger_count": "CAST(NULL AS BIGINT)",
    }


def conform_select(available: frozenset[str]) -> str:
    """Build fhvhv's inner projection.

    Parameters
    ----------
    available
        Column names present in the source file.

    Returns
    -------
    str
        A select list in frozen schema order.
    """
    return build_select(SERVICE, select_expressions(available))
