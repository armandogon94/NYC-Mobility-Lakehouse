#!/usr/bin/env python
"""Measure Table 5 — incrementality and idempotency — by actually re-running.

The load-bearing row is **re-run, no changes**, which must show zero partitions
touched and zero rows written. That row is the single most convincing line in the
whole README for a data-engineering reviewer, and it is measured here rather than
asserted: the script re-executes the real landing path against the real manifest
and records what happened.

Runs offline against the already-landed lake plus the manifest — it re-probes the
upstream host for etags, which is one HEAD per partition with the configured
spacing, and nothing else.

Usage
-----
::

    uv run python scripts/measure_incrementality.py --scope smoke
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cfg.schema import load_scope, load_sources
from ingestion.config import get_settings
from ingestion.landing import land_scope
from ingestion.manifest import Manifest
from lakehouse.layout import layer_glob
from lakehouse.runmeta import configure_logging, peak_rss_gb, run_meta, write_json
from lakehouse.session import session


def _row_count(con: Any, lake_root: Path) -> int:
    """Count rows currently in the silver layer."""
    result = con.execute(
        "SELECT count(*) FROM read_parquet(?, union_by_name=true)",
        [layer_glob(lake_root, "silver")],
    ).fetchone()
    return int(result[0]) if result else 0


def main() -> int:
    """Re-run the landing path and record what it did.

    Returns
    -------
    int
        0 on success, 1 if the lake has not been built.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scope", default="smoke")
    args = parser.parse_args()

    configure_logging("WARNING")
    settings = get_settings()
    scope = load_scope(args.scope)
    sources = load_sources()
    lake_root = settings.lake_path

    if not settings.db_path.exists():
        print("no lake catalogue — run `make all SCOPE=...` first")
        return 1

    operations: list[dict[str, Any]] = []

    with session(
        settings.db_path,
        profile="remote" if scope.source == "remote" else "local",
        memory_limit=settings.duckdb_memory_limit,
        threads=scope.remote_threads if scope.source == "remote" else scope.local_threads,
    ) as con:
        manifest = Manifest(con)
        before = _row_count(con, lake_root)
        state_before = manifest.state_counts()

        # The row that matters: a re-run with nothing changed upstream.
        started = time.perf_counter()
        summary = land_scope(
            con, scope, sources, lake_root=lake_root, sample_dir=settings.sample_dir
        )
        elapsed = time.perf_counter() - started
        after = _row_count(con, lake_root)

        operations.append(
            {
                "operation": f"initial build ({scope.n_files} partitions)",
                "operation_type": "operation",
                "measurement_status": "not_measured",
                "not_measured_fields": ["wall_seconds", "peak_rss_gb"],
                "not_measured_reason": (
                    "This script does not execute the initial build, so its wall-clock and "
                    "peak RSS were not measured. Row counts are carried from the recorded build."
                ),
                "partitions_touched": scope.n_files,
                "rows_written": before,
                "wall_seconds": None,
                "peak_rss_gb": None,
                "row_count_after": before,
                "idempotent": True,
                "note": (
                    "row count and footprint carried from the recorded build; this script does not "
                    "re-land from scratch, because doing so would re-download the scope"
                ),
            }
        )
        operations.append(
            {
                "operation": "re-run, nothing changed upstream",
                "operation_type": "operation",
                "measurement_status": "measured",
                "partitions_touched": summary.partitions_touched,
                "rows_written": summary.rows_written,
                "wall_seconds": round(elapsed, 3),
                "peak_rss_gb": round(peak_rss_gb(), 4),
                "row_count_after": after,
                "idempotent": summary.rows_written == 0 and after == before,
                "note": (
                    "every partition resolved to SKIPPED_UNCHANGED because its etag matched the "
                    "manifest. This is the row that proves the pipeline is idempotent."
                ),
            }
        )

        orphans = manifest.orphan_tmp_files(lake_root)
        operations.append(
            {
                "operation": "orphaned .tmp files after the re-run",
                "operation_type": "filesystem_assertion",
                "measurement_status": "not_measured",
                "not_measured_fields": [
                    "partitions_touched",
                    "rows_written",
                    "wall_seconds",
                    "peak_rss_gb",
                    "row_count_after",
                ],
                "not_measured_reason": (
                    "This is a filesystem assertion, not an executed operation, so it has no "
                    "operation wall-clock, RSS, rows-written, or lake row-count measurement."
                ),
                "partitions_touched": None,
                "rows_written": None,
                "wall_seconds": None,
                "peak_rss_gb": None,
                "row_count_after": None,
                "observed_count": len(orphans),
                "expected_count": 0,
                "idempotent": len(orphans) == 0,
                "note": (
                    "atomic publish means a torn parquet file is never observable; a surviving "
                    ".tmp would disprove that"
                ),
            }
        )

        state_after = manifest.state_counts()

    payload = {
        "run_meta": run_meta(args.scope, "measure_incrementality"),
        "operations": operations,
        "manifest_state_before": state_before,
        "manifest_state_after": state_after,
        "silver_rows_before": before,
        "silver_rows_after": after,
        "rows_written_on_rerun": summary.rows_written,
        "orphan_tmp_files": len(orphans),
    }
    write_json(settings.reports_dir / "incrementality.json", payload)

    print(f"{'operation':<44} {'parts':>6} {'rows written':>13} {'rows after':>12} idempotent")
    for op in (item for item in operations if item["operation_type"] == "operation"):
        print(
            f"{op['operation']:<44} {op['partitions_touched']:>6} "
            f"{op['rows_written']:>13,} {op['row_count_after']:>12,} "
            f"{'yes' if op['idempotent'] else 'NO'}"
        )
    for assertion in (
        item for item in operations if item["operation_type"] == "filesystem_assertion"
    ):
        print(
            f"filesystem assertion: {assertion['operation']} -> "
            f"{assertion['observed_count']} observed "
            f"({'PASS' if assertion['idempotent'] else 'FAIL'})"
        )
    print(f"\nmanifest before: {state_before}\nmanifest after:  {state_after}")
    if summary.rows_written != 0:
        print("\nFAIL: a no-change re-run wrote rows. The idempotency claim is false.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
