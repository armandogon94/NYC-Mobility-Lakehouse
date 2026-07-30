#!/usr/bin/env python
"""Stage 01: measure the scope, then land bronze.

Two modes, one stage, because both are the same question asked of the same remote
files:

``--count-only``
    Read Parquet footer ranges and write ``reports/scale.json`` without landing
    complete source files. This is ``make count``, and it is the **only** writer
    of a published remote row count anywhere in the repo.

default
    Land each partition into ``data/lake/bronze/`` through the manifest state
    machine: probe, decide, claim, COPY to ``.tmp``, atomic replace, verify.
    Resumable, idempotent, and rate-shaped.

Output
------
``reports/scale.json``
    ``total_rows``, per-service and per-partition counts, the etag set, wall
    clock, peak RSS, and the git SHA. The README headline is rendered from this.
``data/lake/bronze/service=<s>/year=<Y>/month=<MM>/part-0.parquet``
    Byte-faithful rows plus ``_source_file``, ``_ingested_at``, ``_source_etag``.
``meta._ingest_manifest``
    One row per partition with its state, etag, and rows landed.

Usage
-----
::

    uv run python 01_ingest_bronze.py --scope dev --count-only
    uv run python 01_ingest_bronze.py --scope smoke
    uv run python 01_ingest_bronze.py --scope full --max-files 40
"""

from __future__ import annotations

import argparse

from cfg.schema import ScopeConfig
from ingestion.landing import land_scope
from ingestion.manifest import Manifest, State
from ingestion.scale import measure_scope, write_scale
from lakehouse.cli import add_common_args, build_context, fmt_int
from lakehouse.layout import scope_layer_bytes
from lakehouse.runmeta import peak_rss_gb
from lakehouse.session import session


def main(args: argparse.Namespace) -> int:
    """Run the count or the bronze landing.

    Parameters
    ----------
    args
        Parsed CLI arguments.

    Returns
    -------
    int
        Process exit code. A capped, rate-limited, or failed run returns nonzero
        after preserving resumable manifest state, so a chained pipeline cannot
        publish a partial scope.
    """
    ctx = build_context(args)
    scope = ctx.scope
    if args.max_files is not None:
        scope = ScopeConfig.model_validate(
            {**scope.model_dump(), "max_files_per_run": args.max_files}
        )
    if args.http_sleep is not None:
        scope = ScopeConfig.model_validate({**scope.model_dump(), "http_sleep_s": args.http_sleep})

    if args.count_only:
        if ctx.dry_run:
            print(f"[dry-run] would count {scope.n_files} files at SCOPE={scope.name}")
            return 0
        payload = measure_scope(
            scope,
            ctx.sources,
            sample_dir=ctx.settings.sample_dir,
            memory_limit=ctx.settings.duckdb_memory_limit,
            probe=not args.no_probe,
        )
        canonical, per_scope = write_scale(payload, ctx.reports_dir)
        print(
            f"{fmt_int(payload['total_rows'])} rows across "
            f"{payload['files_measured']} files in {payload['wall_seconds']:.1f} s, "
            f"peak RSS {payload['peak_rss_gb']:.2f} GB"
        )
        for service, rows in sorted(payload["rows_by_service"].items()):
            print(f"  {service:<7} {fmt_int(rows):>14}")
        print(f"written: {canonical.name} and {per_scope.name}")
        return 0

    if ctx.dry_run:
        print(
            f"[dry-run] SCOPE={scope.name}: {scope.n_files} partitions, "
            f"max_files_per_run={scope.max_files_per_run}, http_sleep_s={scope.http_sleep_s}"
        )
        for service, year, month in scope.partitions():
            print(f"  would consider {service} {year}-{month:02d}")
        return 0

    profile = "remote" if scope.source == "remote" else "local"
    threads = scope.remote_threads if profile == "remote" else scope.local_threads
    with session(
        ctx.settings.db_path,
        profile=profile,
        memory_limit=ctx.settings.duckdb_memory_limit,
        threads=threads,
    ) as con:
        summary = land_scope(
            con,
            scope,
            ctx.sources,
            lake_root=ctx.lake_root,
            sample_dir=ctx.settings.sample_dir,
            force=ctx.force,
            max_attempts=ctx.settings.http_max_attempts,
        )
        manifest = Manifest(con)
        counts = manifest.state_counts()
        orphans = manifest.orphan_tmp_files(ctx.lake_root)

    print(
        f"landed {summary.partitions_touched} partition(s), "
        f"{fmt_int(summary.rows_written)} rows written, "
        f"bronze in scope {scope_layer_bytes(ctx.lake_root, 'bronze', scope) / 1024**3:.2f} GB, "
        f"peak RSS {peak_rss_gb():.2f} GB"
    )
    print("manifest state: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    if orphans:
        print(f"ERROR: {len(orphans)} orphaned .tmp file(s); atomic publish was violated")
        return 1
    if summary.rate_limited:
        print(
            "stopped early: upstream rate limit (CloudFront WAF). Resume in a later session; "
            "the manifest means this cost one file, not the run."
        )
    if summary.hit_file_cap:
        print(
            f"stopped cleanly at max_files_per_run={scope.max_files_per_run}. Re-run to continue."
        )
    failed = any(result.state is State.FAILED for result in summary.results)
    if summary.rate_limited or summary.hit_file_cap or failed:
        print("run is resumable but incomplete; downstream stages must not continue")
        return 2
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    add_common_args(parser)
    parser.add_argument(
        "--count-only",
        action="store_true",
        help="footer-range remote count; writes reports/scale.json without landing source files",
    )
    parser.add_argument(
        "--no-probe",
        action="store_true",
        help="skip the HEAD pass during --count-only (halves requests, records no etags)",
    )
    parser.add_argument(
        "--max-files", type=int, default=None, help="override max_files_per_run for this run"
    )
    parser.add_argument(
        "--http-sleep", type=float, default=None, help="override http_sleep_s for this run"
    )
    raise SystemExit(main(parser.parse_args()))
