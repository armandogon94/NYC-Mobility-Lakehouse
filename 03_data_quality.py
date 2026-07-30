#!/usr/bin/env python
"""Stage 03: evaluate 14 data-quality rules and publish the scorecard.

Output
------
``gold.fct_data_quality``
    rule_id, service, year, month, rows_checked, rows_failed, fail_rate,
    severity, threshold, breached, run_id, git_sha, evaluated_at. A fact table:
    fail rates are queryable and trendable, not log output.
``gold.quarantine_trip``
    Rows failing at least one ERROR rule, routed rather than deleted.
``dbt/macros/dq_error_predicate.sql``
    Generated from ``dq/rules.py`` so the marts and the fact table share one
    definition of the quarantine boundary.
``reports/DATA-QUALITY.md`` and ``reports/dq_summary.json``
    The published scorecard and the artifact every number in it comes from.

Exit status
-----------
Non-zero when an ERROR-severity rule breaches its threshold; that is the build
gate, and it is on by default.

Usage
-----
::

    uv run python 03_data_quality.py --scope smoke
    uv run python 03_data_quality.py --scope dev --no-gate
"""

from __future__ import annotations

import argparse
from pathlib import Path

from cfg.schema import load_dq
from dq.engine import evaluate_scope
from dq.report import render_markdown, scorecard_rows, write_report
from lakehouse.cli import add_common_args, build_context, fmt_int
from lakehouse.layout import missing_scope_partitions
from lakehouse.runmeta import peak_rss_gb, run_meta, write_json
from lakehouse.session import session

REPO_ROOT = Path(__file__).resolve().parent
DBT_DIR = REPO_ROOT / "dbt"


def main(args: argparse.Namespace) -> int:
    """Evaluate the rules and write the scorecard.

    Parameters
    ----------
    args
        Parsed CLI arguments.

    Returns
    -------
    int
        0 on success, 1 when an ERROR-severity threshold is breached and the gate
        is enabled.
    """
    ctx = build_context(args)
    config = load_dq()

    if ctx.dry_run:
        print(
            f"[dry-run] would evaluate {len(config.rules)} rules across "
            f"{len(ctx.scope.partitions())} partition(s) at SCOPE={ctx.scope.name}"
        )
        for rule in config.rules:
            print(
                f"  {rule.severity.upper():<5} {rule.rule_id} "
                f"(threshold {rule.threshold * 100:.4f}%)"
            )
        return 0

    missing = missing_scope_partitions(ctx.lake_root, "silver", ctx.scope)
    if missing:
        print(
            f"scope is incomplete: {len(missing)} silver partition(s) are absent; "
            "DQ refuses to publish a partial scorecard"
        )
        return 1

    with session(
        ctx.settings.db_path,
        profile="local",
        memory_limit=ctx.settings.duckdb_memory_limit,
        threads=ctx.scope.local_threads,
    ) as con:
        summary = evaluate_scope(
            con,
            ctx.scope,
            config,
            lake_root=ctx.lake_root,
            dbt_dir=DBT_DIR,
            quarantine=not args.no_quarantine,
        )
        rows = scorecard_rows(con, summary["run_id"])

    if summary["partitions_evaluated"] == 0:
        print("no silver partitions found for this scope; run `make silver SCOPE=...` first")
        return 1

    payload = {
        "run_meta": run_meta(
            ctx.scope.name,
            "data_quality",
            run_id=summary["run_id"],
            services=list(ctx.scope.services),
            months=list(ctx.scope.months),
        ),
        "peak_rss_gb": round(peak_rss_gb(), 4),
        **{k: v for k, v in summary.items() if k != "facts"},
        "facts": summary["facts"],
        "scorecard": rows,
    }
    write_json(ctx.reports_dir / "dq_summary.json", payload)
    write_report(render_markdown(rows, config, summary, ctx.scope.name), ctx.reports_dir)

    print(
        f"DQ: {summary['cells']} cells over {summary['partitions_evaluated']} partition(s), "
        f"{fmt_int(summary['rows_checked'])} rows checked, "
        f"{fmt_int(summary['rows_quarantined'])} quarantined "
        f"({summary['quarantine_rate'] * 100:.4f}%), {summary['wall_seconds']:.1f} s"
    )
    print(f"{'rule':<38} {'severity':<8} {'failed':>12} {'fail rate':>11}")
    for row in rows:
        print(
            f"{row['rule_id']:<38} {str(row['severity']).upper():<8} "
            f"{int(row['rows_failed']):>12,} {float(row['fail_rate']) * 100:>10.4f}%"
        )

    halting = [b for b in summary["breaches"] if b["halts_build"]]
    for breach in summary["breaches"]:
        print(("HALT  " if breach["halts_build"] else "warn  ") + breach["describe"])

    if halting and not args.no_gate:
        print(f"\nBUILD HALTED: {len(halting)} ERROR-severity threshold breach(es).")
        print(
            "This is the gate working. Investigate the partition, or change the threshold "
            "in its own commit with a rationale, never quietly."
        )
        return 1
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    add_common_args(parser)
    parser.add_argument(
        "--no-gate",
        action="store_true",
        help="record breaches but do not fail the build (measurement runs only)",
    )
    parser.add_argument(
        "--no-quarantine",
        action="store_true",
        help="skip writing gold.quarantine_trip (measurement runs only)",
    )
    raise SystemExit(main(parser.parse_args()))
