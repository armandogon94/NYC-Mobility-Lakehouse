"""Bronze and silver assets — @asset wrappers over the CLI's own functions.

Each asset calls **exactly** the function the corresponding numbered stage calls.
There is no second implementation of landing or conforming here, and that is the
whole design: ``make all`` works with this package deleted, and
``tests/test_architecture.py`` proves it.
"""

# NOTE: no `from __future__ import annotations` in this module, deliberately.
# Dagster validates the `context` parameter's annotation by comparing the resolved
# CLASS, and PEP 563 string annotations make that check fail with
# "Cannot annotate `context` parameter with type AssetExecutionContext" — which reads
# as though the annotation were wrong when it is in fact correct but stringified.

from dagster import AssetExecutionContext, MetadataValue, Output, asset

from ingestion.landing import land_scope
from lakehouse.layout import partition_file
from lakehouse.session import session
from lakehouse.silver import build_partition
from orchestration.partitions import partition_key_to_triple, trip_partitions
from orchestration.resources import LakehouseResource


@asset(partitions_def=trip_partitions, group_name="bronze", compute_kind="duckdb")
def bronze_partition(context: AssetExecutionContext, lakehouse: LakehouseResource) -> Output[int]:
    """Land one ``(service, month)`` partition into bronze.

    Parameters
    ----------
    context
        Dagster execution context; supplies the partition key.
    lakehouse
        Resolved configuration.

    Returns
    -------
    Output[int]
        Rows landed, with the manifest state attached as metadata so a reviewer can
        see SKIPPED_UNCHANGED in the UI rather than inferring it.
    """
    service, year, month = partition_key_to_triple(context.partition_key)
    settings = lakehouse.settings
    scope = lakehouse.scope.model_copy(
        update={"services": (service,), "months": (f"{year}-{month:02d}",)}
    )
    with session(
        settings.db_path,
        profile="remote" if scope.source == "remote" else "local",
        memory_limit=settings.duckdb_memory_limit,
        threads=scope.remote_threads if scope.source == "remote" else scope.local_threads,
    ) as con:
        summary = land_scope(
            con,
            scope,
            lakehouse.sources,
            lake_root=settings.lake_path,
            sample_dir=settings.sample_dir,
        )
    result = summary.results[0] if summary.results else None
    rows = summary.rows_written
    return Output(
        rows,
        metadata={
            "rows_written": rows,
            "state": str(result.state) if result else "no-op",
            "skipped_reason": (result.skipped_reason or "") if result else "",
            "rate_limited": summary.rate_limited,
        },
    )


@asset(
    partitions_def=trip_partitions,
    group_name="silver",
    compute_kind="duckdb",
    deps=[bronze_partition],
)
def silver_partition(context: AssetExecutionContext, lakehouse: LakehouseResource) -> Output[int]:
    """Conform one bronze partition onto ``UNIFIED_TRIP_SCHEMA``.

    Parameters
    ----------
    context
        Dagster execution context.
    lakehouse
        Resolved configuration.

    Returns
    -------
    Output[int]
        Rows written into silver.
    """
    service, year, month = partition_key_to_triple(context.partition_key)
    settings = lakehouse.settings
    if not partition_file(settings.lake_path, "bronze", service, year, month).exists():
        return Output(0, metadata={"skipped": "bronze partition not landed"})
    with session(
        settings.db_path,
        profile="local",
        memory_limit=settings.duckdb_memory_limit,
        threads=lakehouse.scope.local_threads,
    ) as con:
        result = build_partition(con, settings.lake_path, service=service, year=year, month=month)
    return Output(
        result.rows_out,
        metadata={
            "rows_out": result.rows_out,
            "skipped": result.skipped,
            "mib": MetadataValue.float(round(result.bytes_written / 1024**2, 2)),
        },
    )
