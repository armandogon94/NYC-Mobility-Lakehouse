#!/usr/bin/env python
"""Stage 04: build the dbt marts.

A thin wrapper over ``dbt build``. It exists so the scope flag threads through
uniformly and so the lake path is passed explicitly rather than depending on the
caller's working directory, the most common way a "works on my machine" dbt
project happens.

Output
------
``gold.fct_trip``
    One row per trip. Incremental, ``delete+insert`` keyed on the partition.
``gold.dim_zone``, ``gold.dim_date``
    Conformed dimensions.
``gold.mart_zone_hour_demand``, ``gold.mart_od_matrix``,
``gold.mart_congestion_pricing_impact``, ``gold.mart_service_mix``,
``gold.mart_driver_economics``
    The five marts, one per business question.
``dbt/target/manifest.json``
    The lineage graph. ``make dbt-docs`` serves it on port 9261; Dagster derives
    its asset DAG from the same file.
``reports/marts_build.json``
    Row counts per mart, wall clock, separate Python-parent and waited-for
    dbt-child peak RSS values, and the accounting invariant check.

Usage
-----
::

    uv run python 04_build_marts.py --scope smoke
    uv run python 04_build_marts.py --scope smoke --docs
"""

from __future__ import annotations

import argparse
import json
import os
import resource
import subprocess
import time
from pathlib import Path

from cfg.schema import ScopeConfig
from lakehouse.cli import add_common_args, build_context, fmt_int
from lakehouse.layout import missing_scope_partitions
from lakehouse.runmeta import peak_rss_gb, run_meta, write_json
from lakehouse.session import session
from lakehouse.silver import scope_predicate

REPO_ROOT = Path(__file__).resolve().parent
DBT_DIR = REPO_ROOT / "dbt"

MARTS = (
    "fct_trip",
    "dim_zone",
    "dim_date",
    "mart_zone_hour_demand",
    "mart_od_matrix",
    "mart_congestion_pricing_impact",
    "mart_service_mix",
    "mart_driver_economics",
)


def dbt(
    command: list[str],
    *,
    lake_root: Path,
    db_path: Path,
    scope: ScopeConfig,
) -> int:
    """Run a dbt command with the lake path injected.

    Parameters
    ----------
    command
        dbt sub-command and flags, e.g. ``["build", "--target", "dev"]``.
    lake_root
        Lake root, passed through as the ``lake_path`` dbt var.
    db_path
        DuckDB catalogue path, passed through ``DBT_DUCKDB_PATH``.
    scope
        Effective services and months, passed as validated dbt vars.

    Returns
    -------
    int
        dbt's exit code.
    """
    env = dict(os.environ, DBT_DUCKDB_PATH=str(db_path))
    variables = json.dumps(
        {
            "lake_path": str(lake_root),
            "scope_services": list(scope.services),
            "scope_months": list(scope.months),
        }
    )
    argv = ["uv", "run", "dbt", *command, "--vars", variables]
    return subprocess.run(argv, cwd=DBT_DIR, env=env, check=False).returncode  # noqa: S603


def main(args: argparse.Namespace) -> int:
    """Build the marts and record their row counts.

    Parameters
    ----------
    args
        Parsed CLI arguments.

    Returns
    -------
    int
        Process exit code; non-zero if dbt failed.
    """
    ctx = build_context(args)
    target = "ci" if ctx.scope.name == "ci" else ("full" if ctx.scope.name == "full" else "dev")

    if ctx.dry_run:
        print(
            f"[dry-run] would run: dbt build --target {target} "
            f"--vars {{lake_path: '{ctx.lake_root}'}}"
        )
        return 0

    missing = missing_scope_partitions(ctx.lake_root, "silver", ctx.scope)
    if missing:
        print(
            f"scope is incomplete: {len(missing)} silver partition(s) are absent; "
            "dbt refuses to publish partial marts"
        )
        return 1

    started = time.perf_counter()

    # `dbt deps` before `dbt build`, unconditionally when dbt_packages/ is absent.
    # dbt_packages/ is gitignored (it is vendored third-party code), so a FRESH CLONE
    # has none and `dbt build` fails with "1 package(s) specified in packages.yml, but
    # only 0 package(s) installed". Found by scripts/verify_fresh_clone.sh, which is
    # precisely the class of bug that check exists to catch.
    if not (DBT_DIR / "dbt_packages").is_dir():
        print("dbt_packages/ absent (fresh clone); running `dbt deps` first")
        deps_code = dbt(
            ["deps"],
            lake_root=ctx.lake_root,
            db_path=ctx.settings.db_path,
            scope=ctx.scope,
        )
        if deps_code != 0:
            print(f"dbt deps failed with exit code {deps_code}")
            return deps_code

    # A publication build must represent exactly the effective scope. Retaining
    # older partitions in an incremental fact table would let a smoke report
    # silently include rows from a prior dev run. Incrementality is measured
    # separately by scripts/measure_incrementality.py.
    command = ["build", "--target", target, "--full-refresh"]
    code = dbt(
        command,
        lake_root=ctx.lake_root,
        db_path=ctx.settings.db_path,
        scope=ctx.scope,
    )
    if code != 0:
        print(f"dbt build failed with exit code {code}")
        return code

    if args.docs:
        docs_code = dbt(
            ["docs", "generate", "--target", target],
            lake_root=ctx.lake_root,
            db_path=ctx.settings.db_path,
            scope=ctx.scope,
        )
        if docs_code != 0:
            print(f"dbt docs generate failed with exit code {docs_code}")
            return docs_code

    elapsed = time.perf_counter() - started
    counts: dict[str, int] = {}
    with session(
        ctx.settings.db_path,
        profile="local",
        memory_limit=ctx.settings.duckdb_memory_limit,
        threads=ctx.scope.local_threads,
    ) as con:
        for mart in MARTS:
            result = con.execute(f"SELECT count(*) FROM gold.{mart}").fetchone()  # noqa: S608
            counts[mart] = int(result[0]) if result else 0
        silver_glob = f"{ctx.lake_root}/silver/**/*.parquet"
        predicate_sql = scope_predicate(ctx.scope)
        silver_sql = (
            f"SELECT count(*) FROM read_parquet(?, hive_partitioning=true) WHERE {predicate_sql}"  # noqa: S608
        )
        silver = con.execute(
            silver_sql,
            [silver_glob],
        ).fetchone()
        quarantine_sql = f"SELECT count(*) FROM gold.quarantine_trip WHERE {predicate_sql}"  # noqa: S608
        quarantined = con.execute(quarantine_sql).fetchone()
        actual_partitions = {
            (str(service), int(year), int(month))
            for service, year, month in con.execute(
                "SELECT DISTINCT service, year, month FROM gold.fct_trip"
            ).fetchall()
        }

    silver_rows = int(silver[0]) if silver else 0
    quarantine_rows = int(quarantined[0]) if quarantined else 0
    invariant_holds = counts["fct_trip"] + quarantine_rows == silver_rows
    expected_partitions = set(ctx.scope.partitions())
    partition_scope_holds = actual_partitions <= expected_partitions
    parent_peak_rss = peak_rss_gb(resource.RUSAGE_SELF)
    child_peak_rss = peak_rss_gb(resource.RUSAGE_CHILDREN)

    payload = {
        "run_meta": run_meta(
            ctx.scope.name,
            "build_marts",
            dbt_target=target,
            services=list(ctx.scope.services),
            months=list(ctx.scope.months),
        ),
        "wall_seconds": round(elapsed, 3),
        "parent_peak_rss_gb": round(parent_peak_rss, 4),
        "dbt_child_peak_rss_gb": round(child_peak_rss, 4),
        "mart_rows": counts,
        "silver_rows": silver_rows,
        "quarantine_rows": quarantine_rows,
        "accounting_invariant_holds": invariant_holds,
        "partition_scope_holds": partition_scope_holds,
        "partitions_present": [list(value) for value in sorted(actual_partitions)],
    }
    write_json(ctx.reports_dir / "marts_build.json", payload)

    print(
        f"\nmarts built in {elapsed:.1f} s, dbt child peak RSS "
        f"{payload['dbt_child_peak_rss_gb']:.2f} GB "
        f"(Python parent peak {payload['parent_peak_rss_gb']:.2f} GB)"
    )
    for mart, rows in counts.items():
        print(f"  gold.{mart:<34} {fmt_int(rows):>14}")
    print(
        f"\naccounting invariant: fct_trip {fmt_int(counts['fct_trip'])} + quarantine "
        f"{fmt_int(quarantine_rows)} == silver {fmt_int(silver_rows)} -> "
        f"{'HOLDS' if invariant_holds else 'VIOLATED'}"
    )
    if not invariant_holds or not partition_scope_holds:
        print(
            "A violated accounting or scope invariant means rows were silently lost "
            "or included from outside the effective scope."
        )
        return 1
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    add_common_args(parser)
    parser.add_argument(
        "--docs", action="store_true", help="also run `dbt docs generate` (the lineage graph)"
    )
    raise SystemExit(main(parser.parse_args()))
