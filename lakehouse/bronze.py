"""Medallion layer 1 — read access to bronze. No cleaning lives here. Ever.

Bronze is byte-faithful: whatever the city published, plus three lineage columns.
The trips dated 2007-12 inside a 2025 file are still there, and that is the point
— every dirtiness rate this repo publishes is measurable *because* bronze kept
the dirt.

This module never touches the network. Landing (which does) is
:mod:`ingestion.landing`; the split is what makes silver reproducible from disk.
"""

from __future__ import annotations

from pathlib import Path

import duckdb

from lakehouse.layout import partition_file


def partition_columns(
    con: duckdb.DuckDBPyConnection, lake_root: Path, service: str, year: int, month: int
) -> frozenset[str]:
    """Read the column names present in one bronze partition.

    This is the input to the schema-drift contract: the conform layer branches on
    which columns a given file vintage actually has, so it must ask the file
    rather than assume.

    Parameters
    ----------
    con
        Open DuckDB connection.
    lake_root
        Lake root.
    service, year, month
        Partition key.

    Returns
    -------
    frozenset of str
        Column names, excluding the three lineage columns.

    Raises
    ------
    FileNotFoundError
        If the partition has not been landed.
    """
    path = partition_file(lake_root, "bronze", service, year, month)
    if not path.exists():
        raise FileNotFoundError(
            f"bronze partition missing: {path}. Run `make ingest SCOPE=<scope>` first; "
            "silver never re-fetches from the network."
        )
    rows = con.execute(
        "SELECT column_name FROM (DESCRIBE SELECT * FROM read_parquet(?))", [str(path)]
    ).fetchall()
    return frozenset(str(name) for (name,) in rows)


def partition_row_count(
    con: duckdb.DuckDBPyConnection, lake_root: Path, service: str, year: int, month: int
) -> int:
    """Count rows in one bronze partition.

    Parameters
    ----------
    con
        Open DuckDB connection.
    lake_root
        Lake root.
    service, year, month
        Partition key.

    Returns
    -------
    int
        Row count, or 0 if the partition does not exist.
    """
    path = partition_file(lake_root, "bronze", service, year, month)
    if not path.exists():
        return 0
    result = con.execute("SELECT count(*) FROM read_parquet(?)", [str(path)]).fetchone()
    return int(result[0]) if result else 0
