"""Medallion layer 2: the unified schema, materialised from bronze on disk.

**Silver reads bronze Parquet. It never re-fetches from the network.** That single
rule is what makes the raw layer worth having: a reference repo in this portfolio
re-reads its source CSV at this stage, which quietly turns its bronze layer into a
dead end nobody would notice until they tried to reprocess history offline.

Writes are atomic (``.tmp`` then :func:`os.replace`) for the same reason bronze's
are: no reader ever sees a torn Parquet file.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import duckdb
import structlog

from lakehouse.bronze import partition_columns
from lakehouse.conform import fhvhv, green, unified, yellow
from lakehouse.layout import partition_file, partition_tmp_file

if TYPE_CHECKING:
    from cfg.schema import ScopeConfig

log = structlog.get_logger(__name__)

#: Silver keeps DuckDB's default compression and a smaller row group than bronze:
#: the benchmark's needle query (Q8) is row-group-bound, and ablation A3 measures
#: whether that choice pays for itself.
SILVER_COPY_OPTIONS = (
    "FORMAT parquet, COMPRESSION zstd, COMPRESSION_LEVEL 3, ROW_GROUP_SIZE 1000000"
)

_CONFORMERS = {"yellow": yellow, "green": green, "fhvhv": fhvhv}
_HASH_CHUNK_BYTES = 1024 * 1024


@dataclass(frozen=True, slots=True)
class SilverResult:
    """Outcome of conforming one partition."""

    service: str
    year: int
    month: int
    rows_in: int
    rows_out: int
    bytes_written: int
    skipped: bool = False


def _sha256(path: Path) -> str:
    """Return a streaming SHA-256 digest without loading a partition into memory."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(_HASH_CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def _source_digest_path(destination: Path) -> Path:
    """Return the sidecar that ties a silver file to its bronze input bytes."""
    return destination.with_name(f"{destination.name}.source.sha256")


def conform_sql(service: str, available: frozenset[str], source: str) -> str:
    """Build the full conform SELECT for one service.

    Parameters
    ----------
    service
        One of ``yellow``, ``green``, ``fhvhv``.
    available
        Column names present in the bronze partition.
    source
        SQL ``FROM`` body, e.g. ``read_parquet('...')``.

    Returns
    -------
    str
        A SELECT producing exactly ``UNIFIED_COLUMN_NAMES``, in order.

    Raises
    ------
    KeyError
        If the service has no conform module.
    """
    if service not in _CONFORMERS:
        raise KeyError(f"no conform module for service {service!r}")
    inner = _CONFORMERS[service].conform_select(available)
    return unified.wrap_with_trip_id(inner, source)


def build_partition(
    con: duckdb.DuckDBPyConnection,
    lake_root: Path,
    *,
    service: str,
    year: int,
    month: int,
    force: bool = False,
) -> SilverResult:
    """Conform one bronze partition into silver.

    Parameters
    ----------
    con
        Open DuckDB connection.
    lake_root
        Lake root.
    service, year, month
        Partition key.
    force
        Rebuild even if the silver partition already exists.

    Returns
    -------
    SilverResult
        Rows in, rows out, bytes written, and whether the build was skipped.
    """
    src = partition_file(lake_root, "bronze", service, year, month)
    dst = partition_file(lake_root, "silver", service, year, month)
    tmp = partition_tmp_file(lake_root, "silver", service, year, month)
    digest_path = _source_digest_path(dst)
    source_digest = _sha256(src)

    recorded_digest = (
        digest_path.read_text(encoding="utf-8").strip() if digest_path.is_file() else None
    )
    if dst.exists() and recorded_digest == source_digest and not force:
        rows = con.execute("SELECT count(*) FROM read_parquet(?)", [str(dst)]).fetchone()
        log.info("silver_partition_skipped", service=service, year=year, month=month)
        return SilverResult(
            service, year, month, 0, int(rows[0]) if rows else 0, dst.stat().st_size, skipped=True
        )

    available = partition_columns(con, lake_root, service, year, month)
    rows_in_result = con.execute("SELECT count(*) FROM read_parquet(?)", [str(src)]).fetchone()
    rows_in = int(rows_in_result[0]) if rows_in_result else 0

    select = conform_sql(service, available, f"read_parquet('{src}', union_by_name=true)")
    dst.parent.mkdir(parents=True, exist_ok=True)
    if tmp.exists():
        tmp.unlink()
    try:
        con.execute(f"COPY ({select}) TO '{tmp}' ({SILVER_COPY_OPTIONS})")
        rows_out_result = con.execute("SELECT count(*) FROM read_parquet(?)", [str(tmp)]).fetchone()
        if rows_out_result is None:
            raise RuntimeError(
                f"{service} {year}-{month:02d}: temporary silver file returned no row count"
            )
        rows_out = int(rows_out_result[0])
        if rows_out != rows_in:
            raise RuntimeError(
                f"{service} {year}-{month:02d}: silver wrote {rows_out} rows from "
                f"{rows_in} bronze rows. Conform must be row-preserving; filtering "
                "belongs in the DQ layer, where it is counted and quarantined."
            )
        size = tmp.stat().st_size
        os.replace(tmp, dst)
        digest_tmp = digest_path.with_suffix(f"{digest_path.suffix}.tmp")
        digest_tmp.write_text(f"{source_digest}\n", encoding="utf-8")
        os.replace(digest_tmp, digest_path)
    except BaseException:
        if tmp.exists():
            tmp.unlink()
        raise

    log.info(
        "silver_partition_built",
        service=service,
        year=year,
        month=month,
        rows=rows_out,
        mib=round(size / 1024**2, 1),
    )
    return SilverResult(service, year, month, rows_in, rows_out, size)


def scope_predicate(scope: ScopeConfig) -> str:
    """Build a validated SQL predicate for one effective scope."""
    services = ", ".join(f"'{service}'" for service in scope.services)
    months = " OR ".join(
        f"(CAST(year AS INTEGER) = {int(value[:4])} AND CAST(month AS INTEGER) = {int(value[5:])})"
        for value in scope.months
    )
    return f"service IN ({services}) AND ({months})"


def silver_relation(lake_root: Path, scope: ScopeConfig | None = None) -> str:
    """Build a SQL fragment reading silver with hive keys as columns.

    Note that ``month`` arrives as VARCHAR (it is zero-padded in the path) and
    ``year`` as BIGINT; callers that compare them to integers must cast. The file's
    own ``service`` column takes precedence over the hive key of the same name,
    which was verified against DuckDB 1.5.5 rather than assumed.

    Parameters
    ----------
    lake_root
        Lake root.
    scope
        Optional effective scope. When present, rows outside its service and
        month keys are excluded at the external scan boundary.

    Returns
    -------
    str
        A ``read_parquet(...)`` call exposing ``service``, ``year`` and ``month``
        from the directory names.
    """
    from lakehouse.layout import layer_glob

    source = (
        f"read_parquet('{layer_glob(lake_root, 'silver')}', "
        "hive_partitioning=true, union_by_name=true)"
    )
    if scope is None:
        return source
    return f"(SELECT * FROM {source} WHERE {scope_predicate(scope)})"  # noqa: S608
