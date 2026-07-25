"""The four storage backends supported by the benchmark harness.

Each backend is a way of *addressing the same rows*. Nothing is re-derived between
them: ``local_parquet_flat`` and ``duckdb_native`` are materialised from the same
hive lake, so a difference in the table is a difference in storage layout and not
a difference in data.

The committed Table 2 contains only backends present in
``reports/benchmarks/summary.json``. ``remote_httpfs`` is supported here but was
not run in the published sweep.

The supported backends:

``remote_httpfs``
    ``read_parquet`` over CloudFront, ``threads=1``. The baseline the speedup
    column is measured against, and the only backend that touches the network.
``local_parquet_hive``
    ``data/lake/silver/service=/year=/month=`` with ``hive_partitioning=true``.
    Partition keys are readable from the path, so a predicate on them can prune
    whole files.
``local_parquet_flat``
    The same rows in one directory with no partition keys in the path. Same
    Parquet, same compression, same row-group size — only the layout differs, which
    is what isolates pruning as the variable.
``duckdb_native``
    Rows materialised into a DuckDB table inside the catalogue. The interesting
    question is not whether it wins but whether it wins by enough to justify
    giving up the file format.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import duckdb
import structlog

from cfg.schema import ScopeConfig, SourcesConfig
from ingestion.urls import scope_urls
from lakehouse.layout import layer_bytes, layer_glob

log = structlog.get_logger(__name__)

BackendName = Literal["remote_httpfs", "local_parquet_hive", "local_parquet_flat", "duckdb_native"]

FLAT_DIRNAME = "silver_flat"
NATIVE_TABLE = "bench_silver_native"


@dataclass(frozen=True, slots=True)
class Backend:
    """One addressable form of the silver rows.

    Attributes
    ----------
    name
        Backend id, matching ``cfg/bench.yaml``.
    relation
        SQL fragment substituted for ``{{backend_ref}}`` in a query template.
    profile
        DuckDB session profile: ``remote`` only for ``remote_httpfs``.
    threads
        Thread count for this backend's sessions.
    on_disk_bytes
        Measured footprint, or ``None`` for the remote backend where the number
        would be the upstream file size rather than anything local.
    touches_network
        Whether running this backend opens a socket.
    notes
        Anything a reader needs in order to interpret the row.
    """

    name: str
    relation: str
    profile: Literal["remote", "local"]
    threads: int
    on_disk_bytes: int | None
    touches_network: bool
    notes: str = ""


def hive_relation(lake_root: Path) -> str:
    """Build the SQL fragment for the hive-partitioned lake.

    Parameters
    ----------
    lake_root
        Lake root.

    Returns
    -------
    str
        A ``read_parquet`` call exposing ``service``, ``year`` and ``month``.
    """
    # Local globs are fine: the gotcha-G2 prohibition is specific to HTTPS, where
    # CloudFront exposes no LIST operation. The path comes from lakehouse.layout,
    # not from user input.
    glob = layer_glob(lake_root, "silver")
    return (
        "(SELECT * REPLACE (CAST(year AS INTEGER) AS year, CAST(month AS INTEGER) AS month) "
        f"FROM read_parquet('{glob}', hive_partitioning=true, union_by_name=true))"
    )


def flat_relation(lake_root: Path) -> str:
    """Build the SQL fragment for the flat, unpartitioned copy.

    Parameters
    ----------
    lake_root
        Lake root.

    Returns
    -------
    str
        A ``read_parquet`` call over one directory with no hive keys.
    """
    return f"read_parquet('{lake_root / FLAT_DIRNAME}/*.parquet')"


def remote_relation(scope: ScopeConfig, sources: SourcesConfig) -> str:
    """Build the SQL fragment reading the scope directly from CloudFront.

    The remote files are *bronze-shaped*, not silver-shaped, so the fragment
    conforms them inline. That keeps the comparison honest — the remote backend is
    asked for the same 16 columns as every other backend, and it pays the conform
    cost that a real remote-only query would pay.

    Parameters
    ----------
    scope
        Validated scope config.
    sources
        Validated ``cfg/sources.yaml``.

    Returns
    -------
    str
        A UNION ALL over one conformed subquery per service.
    """
    from lakehouse.conform import fhvhv, green, yellow
    from lakehouse.silver import conform_sql

    known = {"yellow": yellow, "green": green, "fhvhv": fhvhv}
    blocks: list[str] = []
    for service in scope.services:
        urls = [u for s, _y, _m, u in scope_urls(sources, scope) if s == service]
        if not urls:
            continue
        url_list = ", ".join(f"'{u}'" for u in urls)
        source = f"read_parquet([{url_list}], union_by_name=true)"
        columns = frozenset(known[service].KNOWN_COLUMNS)
        inner = conform_sql(service, columns, source)
        blocks.append(f"SELECT *, {_year_month_literals(scope)} FROM ({inner})")
    return "(" + "\nUNION ALL\n".join(blocks) + ")"


def _year_month_literals(scope: ScopeConfig) -> str:
    """Attach year/month columns to a remote read so predicates on them parse.

    Parameters
    ----------
    scope
        Validated scope config. Single-month scopes get literals; wider scopes
        derive the columns from the pickup timestamp.

    Returns
    -------
    str
        Two projected columns named ``year`` and ``month``.
    """
    if len(scope.months) == 1:
        year, month = scope.months[0].split("-")
        return f"{int(year)} AS year, {int(month)} AS month"
    return (
        "CAST(extract('year' FROM pickup_ts) AS INTEGER) AS year, "
        "CAST(extract('month' FROM pickup_ts) AS INTEGER) AS month"
    )


def materialise_flat(
    con: duckdb.DuckDBPyConnection, lake_root: Path, *, force: bool = False
) -> int:
    """Write the flat, unpartitioned copy of silver.

    Parameters
    ----------
    con
        Open DuckDB connection.
    lake_root
        Lake root.
    force
        Rewrite even if the directory already has files.

    Returns
    -------
    int
        Bytes written.
    """
    target = lake_root / FLAT_DIRNAME
    target.mkdir(parents=True, exist_ok=True)
    existing = sorted(target.glob("*.parquet"))
    if existing and not force:
        return sum(p.stat().st_size for p in existing)
    for path in existing:
        path.unlink()
    out = target / "part-0.parquet"
    con.execute(
        f"COPY (SELECT * FROM {hive_relation(lake_root)}) TO '{out}' "
        "(FORMAT parquet, COMPRESSION zstd, COMPRESSION_LEVEL 3, ROW_GROUP_SIZE 1000000)"
    )
    log.info("flat_copy_written", path=str(out), mib=round(out.stat().st_size / 1024**2, 1))
    return out.stat().st_size


def materialise_native(
    con: duckdb.DuckDBPyConnection, lake_root: Path, *, force: bool = False
) -> None:
    """Materialise silver into a DuckDB table.

    Parameters
    ----------
    con
        Open DuckDB connection on the catalogue.
    lake_root
        Lake root.
    force
        Recreate even if the table exists.
    """
    exists = con.execute(
        "SELECT count(*) FROM duckdb_tables() WHERE table_name = ?", [NATIVE_TABLE]
    ).fetchone()
    if exists and int(exists[0]) > 0 and not force:
        return
    con.execute(f"DROP TABLE IF EXISTS {NATIVE_TABLE}")
    con.execute(f"CREATE TABLE {NATIVE_TABLE} AS SELECT * FROM {hive_relation(lake_root)}")
    log.info("native_table_created", table=NATIVE_TABLE)


def build_backends(
    lake_root: Path,
    scope: ScopeConfig,
    sources: SourcesConfig,
    *,
    wanted: tuple[str, ...],
    flat_bytes: int | None = None,
    native_bytes: int | None = None,
) -> list[Backend]:
    """Assemble the requested backends.

    Parameters
    ----------
    lake_root
        Lake root.
    scope
        Validated scope config.
    sources
        Validated ``cfg/sources.yaml``.
    wanted
        Backend names to include.
    flat_bytes, native_bytes
        Measured footprints, if already known.

    Returns
    -------
    list of Backend
        In the order given by ``wanted``.
    """
    catalogue: dict[str, Backend] = {
        "remote_httpfs": Backend(
            name="remote_httpfs",
            relation=remote_relation(scope, sources),
            profile="remote",
            threads=scope.remote_threads,
            on_disk_bytes=None,
            touches_network=True,
            notes=(
                "reads bronze-shaped files over CloudFront and conforms inline, so it is "
                "asked for the same 16 columns as every other backend; threads=1 because "
                "threads are the rate-limit dial"
            ),
        ),
        "local_parquet_hive": Backend(
            name="local_parquet_hive",
            relation=hive_relation(lake_root),
            profile="local",
            threads=scope.local_threads,
            on_disk_bytes=layer_bytes(lake_root, "silver"),
            touches_network=False,
            notes="partition keys readable from the path, so predicates on them prune files",
        ),
        "local_parquet_flat": Backend(
            name="local_parquet_flat",
            relation=flat_relation(lake_root),
            profile="local",
            threads=scope.local_threads,
            on_disk_bytes=flat_bytes,
            touches_network=False,
            notes="same rows, same codec, same row-group size; only the layout differs",
        ),
        "duckdb_native": Backend(
            name="duckdb_native",
            relation=NATIVE_TABLE,
            profile="local",
            threads=scope.local_threads,
            on_disk_bytes=native_bytes,
            touches_network=False,
            notes="rows inside the DuckDB catalogue rather than in Parquet files",
        ),
    }
    return [catalogue[name] for name in wanted if name in catalogue]
