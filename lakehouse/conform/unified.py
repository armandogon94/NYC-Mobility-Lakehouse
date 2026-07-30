"""``UNIFIED_TRIP_SCHEMA``: the frozen 16-column spine, and the drift contract.

Three services publish 19, 20, 21 and 25 columns depending on service and year.
This module is where that becomes one shape. It is **pure**: expression builders
and validation, zero I/O, so the whole contract is unit-testable against a
50-row fixture rather than against a gigabyte of Parquet.

The contract has two halves, and the second is the one that matters:

1. Every service maps onto the same 16 columns, in the same order, with the same
   types.
2. **An unexpected upstream column fails loudly and by name.** A conform layer
   that silently ignores a new column is worse than no conform layer, because it
   converts a schema change into a quiet omission that nobody notices until a
   metric moves. :class:`UnexpectedColumnError` names the column, the service,
   and what to do about it.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Final

#: The three lineage columns bronze adds. Known, expected, and deliberately not
#: propagated into silver: silver's job is one shape, and provenance for a silver
#: row is its hive path plus the manifest.
LINEAGE_COLUMNS: Final[frozenset[str]] = frozenset({"_source_file", "_ingested_at", "_source_etag"})

#: Hive partition keys, materialised by DuckDB from the directory names.
HIVE_COLUMNS: Final[frozenset[str]] = frozenset({"service", "year", "month"})


@dataclass(frozen=True, slots=True)
class Column:
    """One column of the unified schema.

    Attributes
    ----------
    name
        Column name in silver.
    sql_type
        DuckDB type. Frozen: a widening here silently changes every downstream
        aggregate, so it is a deliberate, reviewable edit.
    description
        What the column means, in units. Rendered into ``data/README.md``.
    nullable
        Whether NULL is legal.
    null_by_construction
        Services for which this column is *always* NULL because the upstream feed
        has no such field. DQ rule 14 asserts exactly this, so the conform layer
        cannot invent a value.
    """

    name: str
    sql_type: str
    description: str
    nullable: bool = True
    null_by_construction: tuple[str, ...] = ()


UNIFIED_TRIP_SCHEMA: Final[tuple[Column, ...]] = (
    Column(
        "service", "VARCHAR", "source service: yellow | green | fhvhv (DQ rule 12)", nullable=False
    ),
    Column(
        "trip_id",
        "VARCHAR",
        "md5 fingerprint of every conformed business field. Deterministic across "
        "re-runs and not a row number. A repeated value proves repeated conformed "
        "content, not that the publisher assigned the same source identifier twice "
        "(DQ rule 13).",
        nullable=False,
    ),
    Column(
        "pickup_ts",
        "TIMESTAMP",
        "trip start, local NYC wall clock exactly as published, never normalised to UTC, "
        "because the feed does not say which offset applied",
    ),
    Column(
        "dropoff_ts",
        "TIMESTAMP",
        "trip end, same clock and same non-normalisation as pickup_ts",
    ),
    Column("pu_location_id", "INTEGER", "TLC pickup zone id, expected in 1-265 (DQ rule 7)"),
    Column("do_location_id", "INTEGER", "TLC dropoff zone id, expected in 1-265 (DQ rule 8)"),
    Column("trip_miles", "DOUBLE", "distance travelled, in statute miles as metered"),
    Column(
        "trip_seconds",
        "BIGINT",
        "duration in seconds: derived from the timestamps for yellow/green, taken from "
        "fhvhv's published trip_time, which is already in seconds",
    ),
    Column("base_fare", "DOUBLE", "metered or quoted fare in USD, before extras"),
    Column("tips", "DOUBLE", "tip in USD; card tips only, cash tips are not captured upstream"),
    Column("tolls", "DOUBLE", "bridge and tunnel tolls passed through, in USD"),
    Column(
        "surcharges",
        "DOUBLE",
        "sum of every non-CBD surcharge in USD: extra, mta_tax, improvement_surcharge, "
        "congestion_surcharge and the airport fee for yellow/green; bcf, sales_tax, "
        "congestion_surcharge and airport_fee for fhvhv",
    ),
    Column(
        "cbd_congestion_fee",
        "DOUBLE",
        "Manhattan CBD congestion charge in USD, effective 2025-01-05. NULL for any file "
        "published before 2025 because the column does not exist there; this is drift "
        "axis 1 and the reason union_by_name=true is mandatory",
    ),
    Column(
        "total_amount",
        "DOUBLE",
        "total charged in USD. Published directly by yellow/green; DERIVED for fhvhv, "
        "which has no total_amount column",
    ),
    Column(
        "driver_pay",
        "DOUBLE",
        "driver payout in USD, published by fhvhv only and NULL by construction elsewhere",
        null_by_construction=("yellow", "green"),
    ),
    Column(
        "passenger_count",
        "BIGINT",
        "passengers as entered by the driver; fhvhv does not publish it",
        null_by_construction=("fhvhv",),
    ),
)

#: Column names in order. The order is part of the contract, not an accident:
#: ``tests/lakehouse/test_conform.py`` asserts it exactly.
UNIFIED_COLUMN_NAMES: Final[tuple[str, ...]] = tuple(c.name for c in UNIFIED_TRIP_SCHEMA)

UNIFIED_TYPES: Final[MappingProxyType[str, str]] = MappingProxyType(
    {c.name: c.sql_type for c in UNIFIED_TRIP_SCHEMA}
)

#: Every conformed business field contributes to the deterministic row fingerprint.
#: Omitting a field would turn distinct rows into false duplicate reports.
TRIP_ID_KEY: Final[tuple[str, ...]] = tuple(
    name for name in UNIFIED_COLUMN_NAMES if name != "trip_id"
)


class UnexpectedColumnError(ValueError):
    """Raised when an upstream file carries a column the conform layer does not know.

    This is deliberately loud. The alternative, ignoring the column, turns an
    upstream schema change into a silent omission, which is the exact failure mode
    the repo's data-quality story exists to rule out.
    """


class MissingRequiredColumnError(ValueError):
    """Raised when an upstream file is missing a column the mapping needs."""


def assert_known_columns(
    service: str, available: set[str] | frozenset[str], known: frozenset[str]
) -> None:
    """Fail by name if the source carries an unknown column.

    Parameters
    ----------
    service
        Service being conformed, used in the message.
    available
        Column names actually present in the source.
    known
        Column names the conform module knows how to handle.

    Raises
    ------
    UnexpectedColumnError
        Naming every unexpected column, so the message is actionable without
        opening a Parquet file.
    """
    unexpected = sorted(set(available) - known - LINEAGE_COLUMNS - HIVE_COLUMNS)
    if unexpected:
        raise UnexpectedColumnError(
            f"{service}: upstream added {len(unexpected)} column(s) the conform layer does not "
            f"know: {unexpected}. This is a schema-drift event, not a transient error. Decide "
            f"explicitly whether each column belongs in UNIFIED_TRIP_SCHEMA or in the "
            f"dropped_cols list of cfg/sources.yaml (with a reason), then re-run. Silently "
            f"ignoring it is not an option; bronze already holds the data."
        )


def assert_required_columns(
    service: str, available: set[str] | frozenset[str], required: frozenset[str]
) -> None:
    """Fail by name if the source is missing a column the mapping needs.

    Parameters
    ----------
    service
        Service being conformed.
    available
        Column names present.
    required
        Column names the mapping cannot work without.

    Raises
    ------
    MissingRequiredColumnError
        Naming every missing column.
    """
    missing = sorted(required - set(available))
    if missing:
        raise MissingRequiredColumnError(
            f"{service}: source is missing required column(s) {missing}. "
            f"Present: {sorted(available)}"
        )


def coalesced(column: str, available: set[str] | frozenset[str], default: str = "NULL") -> str:
    """Build a reference to a column that may not exist in this vintage of the feed.

    This one function is drift axis 1. ``cbd_congestion_fee`` exists in 2025+ files
    only, so any expression touching it must degrade to a literal rather than fail
    when reading a 2024 file.

    Parameters
    ----------
    column
        Source column name.
    available
        Column names present in this file.
    default
        SQL literal to substitute when the column is absent.

    Returns
    -------
    str
        Either a quoted identifier or the default literal.
    """
    return f'"{column}"' if column in available else default


def trip_id_expression() -> str:
    """Build the deterministic surrogate-key expression.

    Deterministic is the operative word: ingesting the same file twice must produce
    the same ``trip_id``, or the idempotency claim in Table 5 is false. That rules
    out ``row_number()`` and ``uuid()``.

    Returns
    -------
    str
        An ``md5(...)`` expression over :data:`TRIP_ID_KEY`.
    """
    parts = " || '|' || ".join(f"coalesce(CAST({c} AS VARCHAR), '')" for c in TRIP_ID_KEY)
    return f"md5({parts})"


def build_select(service: str, expressions: dict[str, str]) -> str:
    """Assemble the final projection in frozen schema order.

    Parameters
    ----------
    service
        Service being conformed, used in error messages.
    expressions
        Mapping of unified column name to SQL expression. Must cover every column
        in :data:`UNIFIED_COLUMN_NAMES` except ``trip_id``, which is derived here
        from the already-conformed columns.

    Returns
    -------
    str
        A comma-separated select list, one line per column, in schema order.

    Raises
    ------
    ValueError
        If a column is missing from ``expressions`` or an unknown one is supplied.
    """
    supplied = set(expressions)
    expected = set(UNIFIED_COLUMN_NAMES) - {"trip_id"}
    if supplied != expected:
        raise ValueError(
            f"{service}: conform expressions must cover exactly {sorted(expected)}; "
            f"missing {sorted(expected - supplied)}, unexpected {sorted(supplied - expected)}"
        )

    inner_lines = [
        f"    {expressions[name]} AS {name}" for name in UNIFIED_COLUMN_NAMES if name != "trip_id"
    ]
    return ",\n".join(inner_lines)


def wrap_with_trip_id(inner_select: str, source: str) -> str:
    """Wrap a conformed projection so ``trip_id`` is computed from conformed values.

    Computing the fingerprint from the conformed columns rather than raw names
    keeps it stable across source-column renames while retaining every unified
    business value.

    Parameters
    ----------
    inner_select
        Output of :func:`build_select`.
    source
        SQL ``FROM`` clause body, e.g. ``read_parquet('...')``.

    Returns
    -------
    str
        A complete SELECT producing exactly :data:`UNIFIED_COLUMN_NAMES`, in order.
    """
    outer = ",\n".join(
        f"    {trip_id_expression()} AS trip_id" if name == "trip_id" else f"    {name}"
        for name in UNIFIED_COLUMN_NAMES
    )
    return f"SELECT\n{outer}\nFROM (\n  SELECT\n{inner_select}\n  FROM {source}\n)"
