"""Extract bytes actually read from DuckDB's profiling output.

This module is the difference between this benchmark and a stopwatch.
``os.path.getsize`` tells you how big a file is; DuckDB's profiler tells you how
much of it the engine actually read. Only the second number can demonstrate that
partition pruning and projection pushdown fired, and it is the column that makes
Table 2 interpretable rather than merely ranked.

The extraction walks the profiling tree defensively: DuckDB's JSON shape has
changed across minor versions, so the keys are probed rather than assumed, and a
missing value is reported as ``None`` rather than as 0.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import duckdb
import structlog

log = structlog.get_logger(__name__)

_BYTE_KEYS = ("bytes_scanned", "total_bytes_read", "bytes_read")
_ROW_SCAN_KEYS = ("operator_rows_scanned", "rows_scanned")


def enable_profiling(con: duckdb.DuckDBPyConnection, output: Path) -> None:
    """Turn on JSON profiling for the next query on this connection.

    Parameters
    ----------
    con
        Open DuckDB connection.
    output
        Where DuckDB writes the profiling JSON.
    """
    output.parent.mkdir(parents=True, exist_ok=True)
    con.execute("PRAGMA enable_profiling='json'")
    con.execute("PRAGMA profiling_mode='detailed'")
    con.execute(f"PRAGMA profiling_output='{output}'")


def disable_profiling(con: duckdb.DuckDBPyConnection) -> None:
    """Turn profiling off again.

    Profiling is not free, so it is enabled only for the trials whose bytes-read
    figure is published, never for the timed repeats.

    Parameters
    ----------
    con
        Open DuckDB connection.
    """
    con.execute("PRAGMA disable_profiling")


def _walk(node: Any, found: dict[str, int]) -> None:
    """Accumulate byte and row counters from a profiling tree.

    Parameters
    ----------
    node
        A node of the decoded profiling JSON.
    found
        Accumulator, mutated in place.
    """
    if isinstance(node, dict):
        for key in _BYTE_KEYS:
            value = node.get(key)
            if isinstance(value, (int, float)) and value > 0:
                found["bytes_read"] = found.get("bytes_read", 0) + int(value)
        extra = node.get("extra_info")
        if isinstance(extra, dict):
            for key in _BYTE_KEYS:
                value = extra.get(key)
                if isinstance(value, str) and value.isdigit():
                    found["bytes_read"] = found.get("bytes_read", 0) + int(value)
        for key in _ROW_SCAN_KEYS:
            value = node.get(key)
            if isinstance(value, (int, float)) and value > 0:
                found["rows_scanned"] = found.get("rows_scanned", 0) + int(value)
        for value in node.values():
            _walk(value, found)
    elif isinstance(node, list):
        for value in node:
            _walk(value, found)


def read_profile(path: Path) -> dict[str, int | None]:
    """Parse a profiling JSON file into the counters this repo publishes.

    Parameters
    ----------
    path
        File written by ``PRAGMA profiling_output``.

    Returns
    -------
    dict
        ``bytes_read`` and ``rows_scanned``, each ``None`` when the profiler did
        not report it. A missing measurement is reported as absent, never as 0,
        a 0 in the bytes-read column would be a false claim about pruning.
    """
    if not path.exists():
        return {"bytes_read": None, "rows_scanned": None}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        log.warning("profile_json_unparseable", path=str(path))
        return {"bytes_read": None, "rows_scanned": None}

    found: dict[str, int] = {}
    _walk(payload, found)
    rows = (
        payload.get("cumulative_rows_scanned")
        or found.get("rows_scanned")
        or payload.get("operator_cardinality")
        or payload.get("cardinality")
    )
    return {
        "bytes_read": found.get("bytes_read"),
        "rows_scanned": int(rows) if isinstance(rows, (int, float)) else None,
    }


def measure_bytes_read(
    con: duckdb.DuckDBPyConnection, sql: str, scratch: Path
) -> dict[str, int | None]:
    """Run a query once with profiling on and return its byte counters.

    Parameters
    ----------
    con
        Open DuckDB connection.
    sql
        The query to run.
    scratch
        Path for the profiling JSON. Overwritten each call.

    Returns
    -------
    dict
        ``bytes_read`` and ``rows_scanned``.
    """
    enable_profiling(con, scratch)
    try:
        con.execute(sql).fetchall()
    finally:
        disable_profiling(con)
    return read_profile(scratch)
