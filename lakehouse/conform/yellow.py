"""Conform yellow medallion taxi onto ``UNIFIED_TRIP_SCHEMA``.

Drift handled here, by name:

* ``tpep_pickup_datetime`` / ``tpep_dropoff_datetime`` → ``pickup_ts`` /
  ``dropoff_ts`` (axis 3, cross-service naming).
* ``Airport_fee`` with a **capital A** (axis 2, case drift). fhvhv spells the same
  concept ``airport_fee``. Lower-casing this away is how the yellow airport fee
  silently becomes zero.
* ``cbd_congestion_fee`` is absent from every file published before 2025 (axis 1),
  so it is referenced through :func:`~lakehouse.conform.unified.coalesced`.

Columns verified from the live Parquet footers on 2026-07-25: 20 columns in
``yellow_tripdata_2025-06.parquet``, 19 in ``yellow_tripdata_2023-06.parquet``.
"""

from __future__ import annotations

from typing import Final

from lakehouse.conform.unified import (
    assert_known_columns,
    assert_required_columns,
    build_select,
    coalesced,
)

SERVICE: Final[str] = "yellow"

#: Every column the conform layer has seen or expects. Anything outside this set
#: raises UnexpectedColumnError, naming the column.
KNOWN_COLUMNS: Final[frozenset[str]] = frozenset(
    {
        "VendorID",
        "tpep_pickup_datetime",
        "tpep_dropoff_datetime",
        "passenger_count",
        "trip_distance",
        "RatecodeID",
        "store_and_fwd_flag",
        "PULocationID",
        "DOLocationID",
        "payment_type",
        "fare_amount",
        "extra",
        "mta_tax",
        "tip_amount",
        "tolls_amount",
        "improvement_surcharge",
        "total_amount",
        "congestion_surcharge",
        "Airport_fee",
        "airport_fee",  # observed lower-cased in a handful of 2024 files
        "cbd_congestion_fee",  # 2025-01 onwards only
    }
)

#: Columns the mapping genuinely cannot work without.
REQUIRED_COLUMNS: Final[frozenset[str]] = frozenset(
    {
        "tpep_pickup_datetime",
        "tpep_dropoff_datetime",
        "PULocationID",
        "DOLocationID",
        "trip_distance",
        "fare_amount",
        "total_amount",
    }
)

#: Non-CBD surcharge components, summed into ``surcharges``.
_SURCHARGE_PARTS: Final[tuple[str, ...]] = (
    "extra",
    "mta_tax",
    "improvement_surcharge",
    "congestion_surcharge",
    "Airport_fee",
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
    parts: list[str] = []
    for name in _SURCHARGE_PARTS:
        if name in available:
            parts.append(f'coalesce("{name}", 0)')
        elif name == "Airport_fee" and "airport_fee" in available:
            # Case drift within yellow itself, observed in a few 2024 files.
            parts.append('coalesce("airport_fee", 0)')
    return " + ".join(parts) if parts else "0"


def select_expressions(available: frozenset[str]) -> dict[str, str]:
    """Map yellow's columns onto the unified schema.

    Parameters
    ----------
    available
        Column names present in the source file.

    Returns
    -------
    dict
        Unified column name to SQL expression, for every column except
        ``trip_id`` (which is derived from these).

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
        "service": "'yellow'",
        "pickup_ts": 'CAST("tpep_pickup_datetime" AS TIMESTAMP)',
        "dropoff_ts": 'CAST("tpep_dropoff_datetime" AS TIMESTAMP)',
        "pu_location_id": 'CAST("PULocationID" AS INTEGER)',
        "do_location_id": 'CAST("DOLocationID" AS INTEGER)',
        "trip_miles": 'CAST("trip_distance" AS DOUBLE)',
        "trip_seconds": (
            "CAST(date_diff('second', CAST(\"tpep_pickup_datetime\" AS TIMESTAMP), "
            'CAST("tpep_dropoff_datetime" AS TIMESTAMP)) AS BIGINT)'
        ),
        "base_fare": 'CAST("fare_amount" AS DOUBLE)',
        "tips": f"CAST({coalesced('tip_amount', available, '0')} AS DOUBLE)",
        "tolls": f"CAST({coalesced('tolls_amount', available, '0')} AS DOUBLE)",
        "surcharges": f"CAST({_surcharge_sum(available)} AS DOUBLE)",
        # Absent before 2025-01: NULL, never 0. A 0 would assert "no fee was
        # charged"; NULL correctly says "this feed vintage has no such concept".
        "cbd_congestion_fee": f"CAST({coalesced('cbd_congestion_fee', available)} AS DOUBLE)",
        "total_amount": 'CAST("total_amount" AS DOUBLE)',
        # Null by construction — yellow publishes no driver payout (DQ rule 14).
        "driver_pay": "CAST(NULL AS DOUBLE)",
        "passenger_count": f"CAST({coalesced('passenger_count', available)} AS BIGINT)",
    }


def conform_select(available: frozenset[str]) -> str:
    """Build yellow's inner projection.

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
