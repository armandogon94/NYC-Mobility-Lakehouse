"""Partition definitions: monthly x service, as a MultiPartitionsDefinition.

The partition grain here is exactly the grain of ``meta._ingest_manifest`` — one cell
per ``(service, year-month)``. That is deliberate: Dagster's partition set and the
manifest must agree, or the UI shows a backfill state that the pipeline does not
actually hold.
"""

from __future__ import annotations

from dagster import (
    MonthlyPartitionsDefinition,
    MultiPartitionsDefinition,
    StaticPartitionsDefinition,
)

#: Start of the widest scope the repository declares (cfg/scope_full.yaml).
FULL_START = "2022-01-01"

monthly = MonthlyPartitionsDefinition(start_date=FULL_START)
services = StaticPartitionsDefinition(["yellow", "green", "fhvhv"])

#: One cell per (service, month). 53 months x 3 services = the 159 files of the
#: `full` scope.
trip_partitions = MultiPartitionsDefinition({"month": monthly, "service": services})


def partition_key_to_triple(key: str) -> tuple[str, int, int]:
    """Decode a Dagster multi-partition key into ``(service, year, month)``.

    Parameters
    ----------
    key
        A ``MultiPartitionKey``, whose string form is ``"<month>|<service>"`` in
        alphabetical order of dimension name.

    Returns
    -------
    tuple of (str, int, int)
        Service, year and month.

    Raises
    ------
    ValueError
        If the key is not a two-dimension key of the expected shape.
    """
    parts = key.split("|")
    if len(parts) != 2:
        raise ValueError(f"expected a two-dimension partition key, got {key!r}")
    month_key, service = parts
    year_s, month_s, *_ = month_key.split("-")
    return service, int(year_s), int(month_s)
