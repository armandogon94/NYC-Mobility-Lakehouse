"""Partition definitions: monthly x service, as a MultiPartitionsDefinition.

The partition grain here is exactly the grain of ``meta._ingest_manifest``: one cell
per ``(service, year-month)``. That is deliberate: Dagster's partition set and the
manifest must agree, or the UI shows a backfill state that the pipeline does not
actually hold.
"""

from __future__ import annotations

from dagster import (
    MultiPartitionsDefinition,
    StaticPartitionsDefinition,
)

from cfg.schema import load_scope

_full_scope = load_scope("full")
monthly = StaticPartitionsDefinition([f"{month}-01" for month in _full_scope.months])
services = StaticPartitionsDefinition(["yellow", "green", "fhvhv"])

#: One cell per configured full-scope (service, month), with no future partitions.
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
