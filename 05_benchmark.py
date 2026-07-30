#!/usr/bin/env python
"""Stage 05: the storage benchmark and the six ablations.

Single-process by design. Two concurrent benchmark processes measure each other,
and one job at a time is a hard rule here.

If this runs inside a container it refuses before creating a trial sink or
published output. Docker Desktop for Mac routes bind-mount I/O through a
virtualization layer whose throughput is a fraction of host-native, and numbers
from there would be neither comparable nor reproducible on Linux (ADR-0007).

Output
------
``reports/benchmarks/raw/trials_<run_id>.jsonl``
    Append-only, one line per trial. The raw file behind a published summary is
    committed with its SHA-256 and line count; other exploratory files remain
    ignored.
``reports/benchmarks/summary.json``
    Committed. p50/p95 per cell, bootstrap 95 % CI on every delta, and a
    mechanically-derived verdict per ablation. Query RSS is explicitly named as
    a cumulative process high-water mark, not a per-query peak.

Usage
-----
::

    uv run python 05_benchmark.py --scope smoke
    uv run python 05_benchmark.py --scope smoke --ablations all
    uv run python 05_benchmark.py --scope smoke --backends local_parquet_hive,duckdb_native
"""

from __future__ import annotations

import argparse
import os
import shutil
import time
from pathlib import Path
from typing import Any

from bench.ablations import (
    Ablation,
    a1_partition_pruning,
    a5_projection,
    a6_threads,
    storage_variants,
)
from bench.audit import raw_trials_metadata
from bench.backends import (
    NATIVE_TABLE,
    build_backends,
    materialise_flat,
    materialise_native,
)
from bench.harness import environment_tag, new_sink, run_cell
from bench.stats import bootstrap_delta_ci, relative_delta, summarise, verdict
from cfg.schema import load_bench
from lakehouse.cli import add_common_args, build_context
from lakehouse.runmeta import peak_rss_gb, run_meta, write_json
from lakehouse.session import session

REPO_ROOT = Path(__file__).resolve().parent
#: Stable, committed copy of the trials behind the published summary. Named without a
#: run id so .gitignore can un-ignore it once instead of after every benchmark run.
PUBLISHED_TRIALS_PATH = REPO_ROOT / "reports" / "benchmarks" / "published_trials.jsonl"

CONTAINER_BANNER = """
================================================================================
  WARNING: running inside a container.

  Published benchmarks are host-only. This command refuses before opening a
  trial sink or writing reports/benchmarks/summary.json.

  Run the benchmark on the host. See docs/adr/0007-benchmarks-run-on-host-not-in-docker.md
================================================================================
"""


def _cell_key(query: str, backend: str, mode: str) -> str:
    """Stable identifier for one benchmark cell."""
    return f"{query}|{backend}|{mode}"


def _validated_selection(raw: str | None, allowed: tuple[str, ...], label: str) -> tuple[str, ...]:
    """Return a validated CLI subset without silently dropping bad values."""
    selected = (
        tuple(item.strip() for item in raw.split(",") if item.strip())
        if raw is not None
        else allowed
    )
    if not selected:
        raise ValueError(f"{label} must contain at least one value")
    if len(set(selected)) != len(selected):
        raise ValueError(f"{label} contains duplicate values")
    unknown = sorted(set(selected) - set(allowed))
    if unknown:
        raise ValueError(f"unknown {label}: {unknown}; allowed values are {list(allowed)}")
    return selected


def main(args: argparse.Namespace) -> int:
    """Run the benchmark and write the summary.

    Parameters
    ----------
    args
        Parsed CLI arguments.

    Returns
    -------
    int
        Process exit code.
    """
    env = environment_tag()
    if env == "container":
        print(CONTAINER_BANNER)
        return 2

    ctx = build_context(args)
    config = load_bench()

    queries = _validated_selection(args.queries, config.queries, "queries")
    backends_wanted = _validated_selection(args.backends, config.backends, "backends")
    modes = _validated_selection(args.modes, config.modes, "modes")
    repeats = args.repeats or config.repeats
    if repeats < config.repeats:
        raise ValueError(
            f"repeats={repeats} is below the published protocol floor of {config.repeats}"
        )

    if ctx.dry_run:
        print(
            f"[dry-run] {len(queries)} queries x {len(backends_wanted)} backends x "
            f"{len(modes)} modes x {repeats} repeats "
            f"= {len(queries) * len(backends_wanted) * len(modes) * repeats} trials"
        )
        return 0

    scratch = ctx.lake_root.parent / ".bench_scratch"
    scratch.mkdir(parents=True, exist_ok=True)
    raw_dir = ctx.reports_dir / "benchmarks" / "raw"
    sink, run_id = new_sink(raw_dir)
    started = time.perf_counter()

    flat_bytes: int | None = None
    native_bytes: int | None = None
    with session(
        ctx.settings.db_path,
        profile="local",
        memory_limit=ctx.settings.duckdb_memory_limit,
        threads=ctx.scope.local_threads,
    ) as con:
        if "local_parquet_flat" in backends_wanted:
            flat_bytes = materialise_flat(con, ctx.lake_root, ctx.scope)
        if "duckdb_native" in backends_wanted:
            materialise_native(con, ctx.lake_root, ctx.scope)
            row = con.execute(
                "SELECT estimated_size FROM duckdb_tables() WHERE table_name = ?",
                [NATIVE_TABLE],
            ).fetchone()
            native_bytes = int(row[0]) if row and row[0] else None

    backends = build_backends(
        ctx.lake_root,
        ctx.scope,
        ctx.sources,
        wanted=backends_wanted,
        flat_bytes=flat_bytes,
        native_bytes=native_bytes,
    )

    # ── Table 2: query x backend x mode ─────────────────────────────────────
    cells: dict[str, dict[str, Any]] = {}
    skipped: list[dict[str, str]] = []
    for backend in backends:
        for query in queries:
            for mode in modes:
                key = _cell_key(query, backend.name, mode)
                walls: list[float] = []
                rows_out = 0
                result_digests: set[str] = set()
                bytes_read: int | None = None
                peak = 0.0
                try:
                    for trial in run_cell(
                        query,
                        backend,
                        mode=mode,
                        repeats=repeats,
                        warmups=config.warmups,
                        scope_name=ctx.scope.name,
                        db_path=ctx.settings.db_path,
                        memory_limit=ctx.settings.duckdb_memory_limit,
                        scratch_dir=scratch,
                        run_id=run_id,
                    ):
                        sink.write(trial)
                        walls.append(trial.wall_ms)
                        rows_out = trial.rows_out
                        result_digests.add(trial.result_digest)
                        bytes_read = trial.bytes_read
                        peak = max(peak, trial.process_peak_rss_gb_cumulative)
                except Exception as exc:  # record the gap; never fake the cell
                    reason = f"{type(exc).__name__}: {exc}"[:300]
                    skipped.append({"cell": key, "reason": reason})
                    print(f"  SKIP {key}: {reason}")
                    continue

                if len(result_digests) != 1:
                    raise RuntimeError(
                        f"{key}: recorded repeats returned different result digests: "
                        f"{sorted(result_digests)}"
                    )
                stats = summarise(
                    walls,
                    level=config.ci_level,
                    resamples=config.bootstrap_resamples,
                    seed=config.seed,
                )
                cells[key] = {
                    "query": query,
                    "backend": backend.name,
                    "mode": mode,
                    "rows_out": rows_out,
                    "result_digest": next(iter(result_digests)),
                    "bytes_read": bytes_read,
                    "process_peak_rss_gb_cumulative": round(peak, 4),
                    "on_disk_bytes": backend.on_disk_bytes,
                    "environment": env,
                    **stats,
                }
                print(
                    f"  {key:<52} n={stats['n']} p50={stats['p50']:.1f}ms "
                    f"p95={stats['p95']:.1f}ms bytes_read="
                    f"{bytes_read if bytes_read is not None else 'unavailable'}"
                )

    # Every backend for one query/mode must return the same values before latency
    # can be compared. Equal row counts alone are not correctness evidence.
    for query in queries:
        for mode in modes:
            comparable = [
                cell for cell in cells.values() if cell["query"] == query and cell["mode"] == mode
            ]
            digests = {cell["result_digest"] for cell in comparable}
            if len(digests) > 1:
                by_backend = {
                    str(cell["backend"]): str(cell["result_digest"]) for cell in comparable
                }
                raise RuntimeError(
                    f"{query}|{mode}: benchmark backends returned different results: {by_backend}"
                )

    # Speedup vs the remote baseline, where that baseline was actually measured.
    for cell in cells.values():
        baseline = cells.get(_cell_key(cell["query"], "remote_httpfs", cell["mode"]))
        if baseline and baseline["p50"] and cell["p50"]:
            cell["speedup_vs_remote"] = baseline["p50"] / cell["p50"]
        else:
            cell["speedup_vs_remote"] = None

    # ── Table 3: ablations with mechanical verdicts ─────────────────────────
    ablation_rows: list[dict[str, Any]] = []
    wanted_ablations = (
        config.ablations
        if args.ablations == "all"
        else tuple(a for a in args.ablations.split(",") if a)
        if args.ablations
        else ()
    )

    def measure_ablation(ablation: Ablation) -> None:
        control = next((v for v in ablation.variants if v.is_control), ablation.variants[0])
        samples: dict[str, list[float]] = {}
        result_digests: dict[str, set[str]] = {}
        details: dict[str, dict[str, Any]] = {}
        for variant in ablation.variants:
            walls: list[float] = []
            bytes_read: int | None = None
            digests: set[str] = set()
            for trial in run_cell(
                variant.query,
                variant.backend,
                mode="warm",
                repeats=repeats,
                warmups=config.warmups,
                scope_name=ctx.scope.name,
                db_path=ctx.settings.db_path,
                memory_limit=ctx.settings.duckdb_memory_limit,
                scratch_dir=scratch,
                run_id=run_id,
                threads=variant.threads,
                extra={"ablation": ablation.ablation_id, "variant": variant.label},
            ):
                sink.write(trial)
                walls.append(trial.wall_ms)
                digests.add(trial.result_digest)
                bytes_read = trial.bytes_read
            if len(digests) != 1:
                raise RuntimeError(
                    f"{ablation.ablation_id}/{variant.label}: repeats returned "
                    f"different result digests"
                )
            samples[variant.label] = walls
            result_digests[variant.label] = digests
            details[variant.label] = {
                "bytes_read": bytes_read,
                "on_disk_bytes": variant.on_disk_bytes,
                "threads": variant.threads,
                "query": variant.query,
                "note": variant.note,
                "result_digest": next(iter(digests)),
            }

        digests_by_query: dict[str, set[str]] = {}
        for variant in ablation.variants:
            digests_by_query.setdefault(variant.query, set()).update(result_digests[variant.label])
        mismatched = {
            query: sorted(digests)
            for query, digests in digests_by_query.items()
            if len(digests) > 1
        }
        if mismatched:
            raise RuntimeError(
                f"{ablation.ablation_id}: storage variants returned different results: {mismatched}"
            )

        control_walls = samples[control.label]
        for variant in ablation.variants:
            walls = samples[variant.label]
            if variant.label == control.label:
                ablation_rows.append(
                    {
                        "ablation": ablation.ablation_id,
                        "question": ablation.question,
                        "hypothesis": ablation.hypothesis,
                        "variant": variant.label,
                        "is_control": True,
                        "median_ms": summarise(walls, resamples=config.bootstrap_resamples)["p50"],
                        "delta_ms": None,
                        "delta_pct": None,
                        "ci_low": None,
                        "ci_high": None,
                        "verdict": None,
                        **details[variant.label],
                    }
                )
                continue
            interval = bootstrap_delta_ci(
                control_walls,
                walls,
                level=config.ci_level,
                resamples=config.bootstrap_resamples,
                seed=config.seed,
            )
            row_verdict = verdict(interval, lower_is_better=ablation.lower_is_better)
            control_p50 = summarise(control_walls, resamples=config.bootstrap_resamples)["p50"]
            variant_p50 = summarise(walls, resamples=config.bootstrap_resamples)["p50"]
            ablation_rows.append(
                {
                    "ablation": ablation.ablation_id,
                    "question": ablation.question,
                    "hypothesis": ablation.hypothesis,
                    "variant": variant.label,
                    "is_control": False,
                    "median_ms": variant_p50,
                    "delta_ms": interval.point,
                    "delta_pct": (
                        relative_delta(float(control_p50), float(variant_p50))  # type: ignore[arg-type]
                        if control_p50 and variant_p50
                        else None
                    ),
                    "ci_low": interval.low,
                    "ci_high": interval.high,
                    "verdict": str(row_verdict),
                    **details[variant.label],
                }
            )
            print(
                f"  {ablation.ablation_id:<26} {variant.label:<34} "
                f"delta={interval.point:+.1f}ms CI=[{interval.low:+.1f},{interval.high:+.1f}] "
                f"-> {row_verdict}"
            )

    by_name = {b.name: b for b in backends}
    if wanted_ablations:
        if "a1_partition_pruning" in wanted_ablations and {
            "local_parquet_hive",
            "local_parquet_flat",
        } <= set(by_name):
            measure_ablation(
                a1_partition_pruning(by_name["local_parquet_hive"], by_name["local_parquet_flat"])
            )
        if "a5_projection" in wanted_ablations and "local_parquet_hive" in by_name:
            measure_ablation(a5_projection(by_name["local_parquet_hive"]))
        if "a6_threads" in wanted_ablations and "local_parquet_hive" in by_name:
            measure_ablation(a6_threads(by_name["local_parquet_hive"], config.thread_grid))

        storage_ids = {"a2_compression", "a3_row_group_size", "a4_sort_within_partition"}
        if storage_ids & set(wanted_ablations):
            with (
                session(
                    ctx.settings.db_path,
                    profile="local",
                    memory_limit=ctx.settings.duckdb_memory_limit,
                    threads=ctx.scope.local_threads,
                ) as con,
                storage_variants(con, ctx.lake_root, threads=ctx.scope.local_threads) as built,
            ):
                for ablation_id in (
                    "a2_compression",
                    "a3_row_group_size",
                    "a4_sort_within_partition",
                ):
                    if ablation_id in wanted_ablations:
                        measure_ablation(built[ablation_id])

    elapsed = time.perf_counter() - started
    verdicts = [r["verdict"] for r in ablation_rows if r["verdict"]]
    # The run-id-stamped trial log stays local and gitignored; it accumulates one file
    # per run. The stable published snapshot is replaced atomically only after the run
    # completes, so interruption cannot leave half a JSONL file behind.
    published_trials = PUBLISHED_TRIALS_PATH
    published_trials.parent.mkdir(parents=True, exist_ok=True)
    published_tmp = published_trials.with_suffix(f"{published_trials.suffix}.tmp")
    try:
        shutil.copyfile(sink.path, published_tmp)
        os.replace(published_tmp, published_trials)
    finally:
        if published_tmp.exists():
            published_tmp.unlink()
    raw_trials_sha256, raw_trials_line_count = raw_trials_metadata(published_trials)
    payload = {
        "run_meta": run_meta(
            ctx.scope.name,
            "benchmark",
            run_id=run_id,
            repeats=repeats,
            warmups=config.warmups,
            environment=env,
            bootstrap_resamples=config.bootstrap_resamples,
            ci_level=config.ci_level,
            services=list(ctx.scope.services),
            months=list(ctx.scope.months),
        ),
        "protocol": {
            "repeats": repeats,
            "warmups": config.warmups,
            "modes": list(modes),
            "cold_semantics": (
                "cold = fresh DuckDB connection per trial. The macOS page cache is NOT "
                "purged (that needs sudo purge, off by default for reproducibility), so "
                "cold means cold process state with a warm OS cache."
            ),
            "not_controlled": [
                "thermal state of the machine",
                "other processes competing for CPU and I/O",
                "network variance on the remote backend",
                "APFS free-space fragmentation",
            ],
            "bootstrap_resamples": config.bootstrap_resamples,
            "ci_level": config.ci_level,
            "seed": config.seed,
        },
        "wall_seconds": round(elapsed, 2),
        "process_peak_rss_gb_cumulative": round(peak_rss_gb(), 4),
        "trials_run_id": run_id,
        "raw_trials": str(published_trials.relative_to(REPO_ROOT)),
        "raw_trials_local_log": str(sink.path.relative_to(REPO_ROOT)),
        "raw_trials_sha256": raw_trials_sha256,
        "raw_trials_line_count": raw_trials_line_count,
        "cells": list(cells.values()),
        "skipped_cells": skipped,
        "ablations": ablation_rows,
        "verdict_counts": {v: verdicts.count(v) for v in sorted(set(verdicts))},
    }
    write_json(ctx.reports_dir / "benchmarks" / "summary.json", payload)

    print(
        f"\n{len(cells)} cell(s), {len(ablation_rows)} ablation row(s) in {elapsed:.1f} s, "
        "cumulative process peak RSS "
        f"{payload['process_peak_rss_gb_cumulative']:.2f} GB"
    )
    if skipped:
        print(f"{len(skipped)} cell(s) left EMPTY with a stated reason (never faked).")
    if verdicts:
        print("verdicts: " + ", ".join(f"{k}={v}" for k, v in payload["verdict_counts"].items()))
        if "NULL" not in verdicts:
            print(
                "\nNOTE: zero NULL verdicts. Across six ablations that is more likely to "
                "indicate a broken measurement protocol than genuine skill. Re-examine the "
                "protocol; if the result stands, the README must say so explicitly (AC-11)."
            )
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    add_common_args(parser)
    parser.add_argument("--backends", default=None, help="comma-separated subset of backends")
    parser.add_argument("--queries", default=None, help="comma-separated subset of query ids")
    parser.add_argument("--modes", default=None, help="comma-separated subset of cold,warm")
    parser.add_argument("--repeats", type=int, default=None, help="override repeats (>=7)")
    parser.add_argument(
        "--ablations", default=None, help="'all', or a comma-separated subset of ablation ids"
    )
    raise SystemExit(main(parser.parse_args()))
