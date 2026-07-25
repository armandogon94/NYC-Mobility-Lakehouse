"""Conform green (boro) taxi onto ``UNIFIED_TRIP_SCHEMA``.

Drift handled here, by name:

* ``lpep_pickup_datetime`` / ``lpep_dropoff_datetime`` — the ``l`` prefix, not
  ``tpep``. Same concept, different spelling (axis 3).
* Green publishes **no airport fee column at all**, so ``surcharges`` sums one
  fewer component than yellow's. This is a genuine coverage difference, not a
  missing value, and pretending otherwise would make the two services look more
  comparable than they are.
* ``ehail_fee`` and ``trip_type`` are **dropped with a stated reason** (see
  ``cfg/sources.yaml``): both are green-only, so carrying them would add columns
  that are NULL for two of three services. Both survive untouched in bronze.
* ``cbd_congestion_fee`` is absent before 2025 (axis 1).

Columns verified from the live Parquet footer on 2026-07-25: 21 columns in
``green_tripdata_2025-06.parquet``.
"""

from __future__ import annotations

from typing import Final

from lakehouse.conform.unified import (
    assert_known_columns,
    assert_required_columns,
    build_select,
    coalesced,
)

SERVICE: Final[str] = "green"

KNOWN_COLUMNS: Final[frozenset[str]] = frozenset(
    {
        "VendorID",
        "lpep_pickup_datetime",
        "lpep_dropoff_datetime",
        "store_and_fwd_flag",
        "RatecodeID",
        "PULocationID",
        "DOLocationID",
        "passenger_count",
        "trip_distance",
        "fare_amount",
        "extra",
        "mta_tax",
        "tip_amount",
        "tolls_amount",
        "ehail_fee",  # DROPPED — reason in cfg/sources.yaml
        "improvement_surcharge",
        "total_amount",
        "payment_type",
        "trip_type",  # DROPPED — reason in cfg/sources.yaml
        "congestion_surcharge",
        "cbd_congestion_fee",  # 2025-01 onwards only
    }
)

REQUIRED_COLUMNS: Final[frozenset[str]] = frozenset(
    {
        "lpep_pickup_datetime",
        "lpep_dropoff_datetime",
        "PULocationID",
        "DOLocationID",
        "trip_distance",
        "fare_amount",
        "total_amount",
    }
)

#: Note the absence of an airport fee: green has no such column, in any vintage.
_SURCHARGE_PARTS: Final[tuple[str, ...]] = (
    "extra",
    "mta_tax",
    "improvement_surcharge",
    "congestion_surcharge",
)

#: Columns deliberately not carried into silver. Named here so the drop is
#: greppable and so tests/lakehouse/test_conform.py can assert it is intentional.
DROPPED_COLUMNS: Final[frozenset[str]] = frozenset({"ehail_fee", "trip_type"})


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


def select_expressions(available: frozenset[str]) -> dict[str, str]:
    """Map green's columns onto the unified schema.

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
        "service": "'green'",
        "pickup_ts": 'CAST("lpep_pickup_datetime" AS TIMESTAMP)',
        "dropoff_ts": 'CAST("lpep_dropoff_datetime" AS TIMESTAMP)',
        "pu_location_id": 'CAST("PULocationID" AS INTEGER)',
        "do_location_id": 'CAST("DOLocationID" AS INTEGER)',
        "trip_miles": 'CAST("trip_distance" AS DOUBLE)',
        "trip_seconds": (
            "CAST(date_diff('second', CAST(\"lpep_pickup_datetime\" AS TIMESTAMP), "
            'CAST("lpep_dropoff_datetime" AS TIMESTAMP)) AS BIGINT)'
        ),
        "base_fare": 'CAST("fare_amount" AS DOUBLE)',
        "tips": f"CAST({coalesced('tip_amount', available, '0')} AS DOUBLE)",
        "tolls": f"CAST({coalesced('tolls_amount', available, '0')} AS DOUBLE)",
        "surcharges": f"CAST({_surcharge_sum(available)} AS DOUBLE)",
        "cbd_congestion_fee": f"CAST({coalesced('cbd_congestion_fee', available)} AS DOUBLE)",
        "total_amount": 'CAST("total_amount" AS DOUBLE)',
        # Null by construction — green publishes no driver payout (DQ rule 14).
        "driver_pay": "CAST(NULL AS DOUBLE)",
        "passenger_count": f"CAST({coalesced('passenger_count', available)} AS BIGINT)",
    }


def conform_select(available: frozenset[str]) -> str:
    """Build green's inner projection.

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
