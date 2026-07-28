"""The single place DuckDB PRAGMAs are set.

AC-4 / spec conflict C2: the invariant is **one writer**, not one mention.
``grep -rl "SET memory_limit='" --include='*.py' cfg ingestion lakehouse dq bench
dashboard orchestration`` must return exactly one file: this one. Grepping the
bare word does not express the invariant, because callers legitimately pass
``memory_limit=`` as a keyword argument into :func:`session` and
``ingestion/config.py`` documents the setting it carries.
``tests/test_architecture.py::test_memory_limit_is_written_in_exactly_one_module``
asserts this, because an untested invariant is a comment.

Two profiles exist because the two workloads have opposite constraints:

``remote``
    Threads are the CloudFront **rate-limit** dial, not the CPU dial: each
    DuckDB thread opens its own HTTP stream, and 8 threads is how a client gets
    a 403 penalty box (ADR-0003). Capped at 2, defaulted to 1.

``local``
    Threads are the CPU dial. The reference machine has 4 performance + 6
    efficiency cores, so 8 is the default and the benchmark measures the rest.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Literal

import duckdb
import structlog

log = structlog.get_logger(__name__)

Profile = Literal["remote", "local"]

#: Retry PRAGMAs. 8 attempts with a 3 s base and doubling backoff is the
#: measured mitigation for gotcha G1; it survives a short WAF penalty without
#: turning a long one into a hot loop.
_HTTP_PRAGMAS: tuple[str, ...] = (
    "SET http_retries=8",
    "SET http_retry_wait_ms=3000",
    "SET http_retry_backoff=2",
)


def _apply_pragmas(
    con: duckdb.DuckDBPyConnection,
    *,
    profile: Profile,
    memory_limit: str,
    threads: int,
    temp_directory: Path,
) -> None:
    """Apply every PRAGMA this repo sets. No other function may call SET.

    Parameters
    ----------
    con
        An open DuckDB connection.
    profile
        ``remote`` loads ``httpfs`` and the retry PRAGMAs; ``local`` does not
        touch the network at all.
    memory_limit
        Value for ``memory_limit``. DuckDB spills to ``temp_directory`` past
        this rather than OOM-ing, so it bounds RSS instead of failing.
    threads
        Value for ``threads``.
    temp_directory
        Spill directory. Created if missing; gitignored.
    """
    temp_directory.mkdir(parents=True, exist_ok=True)
    con.execute(f"SET memory_limit='{memory_limit}'")
    con.execute(f"SET temp_directory='{temp_directory}'")
    con.execute(f"SET threads={threads}")
    con.execute("SET preserve_insertion_order=false")
    if profile == "remote":
        con.execute("INSTALL httpfs")
        con.execute("LOAD httpfs")
        for pragma in _HTTP_PRAGMAS:
            con.execute(pragma)


@contextmanager
def session(
    db_path: Path | None = None,
    *,
    profile: Profile = "local",
    memory_limit: str = "16GB",
    threads: int | None = None,
    temp_directory: Path | None = None,
    read_only: bool = False,
) -> Iterator[duckdb.DuckDBPyConnection]:
    """Open a configured DuckDB connection and close it deterministically.

    Parameters
    ----------
    db_path
        Path to the catalogue file. ``None`` opens an in-memory database, which
        is what the benchmark's pure-Parquet backends want.
    profile
        ``remote`` or ``local``; see the module docstring.
    memory_limit
        DuckDB ``memory_limit`` value.
    threads
        Thread count. Defaults to 1 for ``remote`` and 8 for ``local``.
    temp_directory
        Spill directory. Defaults to ``<db_path parent>/../.duckdb_tmp`` or
        ``./data/.duckdb_tmp`` for in-memory sessions.
    read_only
        Open the catalogue read-only. The dashboard uses this so the read path
        physically cannot write to the lake.

    Yields
    ------
    duckdb.DuckDBPyConnection
        A connection with every PRAGMA already applied.
    """
    effective_threads = threads if threads is not None else (1 if profile == "remote" else 8)
    if profile == "remote" and effective_threads > 2:
        raise ValueError(
            f"remote profile refuses threads={effective_threads}: threads are the CloudFront "
            "rate-limit dial, not the CPU dial (ADR-0003). Use 1 or 2."
        )

    if temp_directory is None:
        temp_directory = (
            db_path.parent.parent / ".duckdb_tmp"
            if db_path is not None
            else Path("data/.duckdb_tmp")
        )

    if db_path is not None:
        db_path.parent.mkdir(parents=True, exist_ok=True)

    target = ":memory:" if db_path is None else str(db_path)
    con = duckdb.connect(target, read_only=read_only)
    try:
        _apply_pragmas(
            con,
            profile=profile,
            memory_limit=memory_limit,
            threads=effective_threads,
            temp_directory=temp_directory,
        )
        log.debug(
            "duckdb_session_open",
            target=target,
            profile=profile,
            threads=effective_threads,
            read_only=read_only,
        )
        yield con
    finally:
        con.close()


def current_settings(con: duckdb.DuckDBPyConnection) -> dict[str, Any]:
    """Read back the settings this module claims to have set.

    Used by ``tests/lakehouse/test_session.py`` to prove the PRAGMAs actually
    took effect, rather than trusting that ``SET`` was called.

    Parameters
    ----------
    con
        An open connection.

    Returns
    -------
    dict
        Mapping of setting name to current value for the settings this module
        controls.
    """
    names = ("memory_limit", "threads", "temp_directory", "preserve_insertion_order")
    placeholders = ", ".join(f"'{name}'" for name in names)
    rows = con.execute(
        f"SELECT name, value FROM duckdb_settings() WHERE name IN ({placeholders})"  # noqa: S608
    ).fetchall()
    return dict(rows)
