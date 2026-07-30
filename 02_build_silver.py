#!/usr/bin/env python
"""Stage 02: conform three drifting sources onto the frozen 16-column schema.

Reads **bronze Parquet on disk only**. It never re-fetches from the network, and
``tests/test_architecture.py`` asserts that no ``https`` URL appears anywhere in
``lakehouse/``. That rule is what makes the raw layer worth keeping.

Output
------
``data/lake/silver/service=<s>/year=<Y>/month=<MM>/part-0.parquet``
    Exactly ``UNIFIED_TRIP_SCHEMA``: service, trip_id, pickup_ts, dropoff_ts,
    pu_location_id, do_location_id, trip_miles, trip_seconds, base_fare, tips,
    tolls, surcharges, cbd_congestion_fee, total_amount, driver_pay,
    passenger_count.
``reports/silver_build.json``
    Rows in/out per partition, bytes written, wall clock, peak RSS.

Usage
-----
::

    uv run python 02_build_silver.py --scope smoke
    uv run python 02_build_silver.py --scope dev --services fhvhv --force
"""

from __future__ import annotations

import argparse
import time
from dataclasses import asdict

from lakehouse.cli import add_common_args, build_context, fmt_int
from lakehouse.layout import missing_scope_partitions, partition_file, scope_layer_bytes
from lakehouse.runmeta import peak_rss_gb, run_meta, write_json
from lakehouse.session import session
from lakehouse.silver import build_partition


def main(args: argparse.Namespace) -> int:
    """Build the silver layer for the scope.

    Parameters
    ----------
    args
        Parsed CLI arguments.

    Returns
    -------
    int
        Process exit code.
    """
    ctx = build_context(args)
    started = time.perf_counter()

    pending = [
        (service, year, month)
        for service, year, month in ctx.scope.partitions()
        if partition_file(ctx.lake_root, "bronze", service, year, month).exists()
    ]
    missing_keys = missing_scope_partitions(ctx.lake_root, "bronze", ctx.scope)
    missing = len(missing_keys)

    if ctx.dry_run:
        print(f"[dry-run] would conform {len(pending)} partition(s); {missing} not yet landed")
        for service, year, month in pending:
            print(f"  {service} {year}-{month:02d}")
        return 0

    if missing:
        print(
            f"scope is incomplete: {missing} bronze partition(s) are absent; "
            "run `make ingest SCOPE=...` until every configured partition is VERIFIED"
        )
        for service, year, month in missing_keys:
            print(f"  missing {service} {year}-{month:02d}")
        return 1

    results = []
    with session(
        ctx.settings.db_path,
        profile="local",
        memory_limit=ctx.settings.duckdb_memory_limit,
        threads=ctx.scope.local_threads,
    ) as con:
        for service, year, month in pending:
            results.append(
                build_partition(
                    con,
                    ctx.lake_root,
                    service=service,
                    year=year,
                    month=month,
                    force=ctx.force,
                )
            )

    elapsed = time.perf_counter() - started
    rows_out = sum(r.rows_out for r in results)
    built = [r for r in results if not r.skipped]

    payload = {
        "run_meta": run_meta(
            ctx.scope.name,
            "build_silver",
            services=list(ctx.scope.services),
            months=list(ctx.scope.months),
        ),
        "partitions_considered": len(pending),
        "partitions_built": len(built),
        "partitions_skipped": len(results) - len(built),
        "partitions_not_landed": missing,
        "rows_out": rows_out,
        "silver_bytes": scope_layer_bytes(ctx.lake_root, "silver", ctx.scope),
        "wall_seconds": round(elapsed, 3),
        "peak_rss_gb": round(peak_rss_gb(), 4),
        "results": [asdict(r) for r in results],
    }
    write_json(ctx.reports_dir / "silver_build.json", payload)

    print(
        f"silver: {len(built)} partition(s) built, {len(results) - len(built)} skipped, "
        f"{fmt_int(rows_out)} rows, "
        f"{payload['silver_bytes'] / 1024**3:.2f} GB on disk, "
        f"{elapsed:.1f} s, peak RSS {payload['peak_rss_gb']:.2f} GB"
    )
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    add_common_args(parser)
    raise SystemExit(main(parser.parse_args()))
