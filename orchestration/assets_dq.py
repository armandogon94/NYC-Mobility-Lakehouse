"""Data-quality asset checks — one per rule, so failures surface in the Dagster UI.

The checks call :mod:`dq.engine`, the same code path ``03_data_quality.py`` uses.
Nothing is re-evaluated differently for the UI's benefit: a check that disagreed with
the published scorecard would be worse than no check.
"""

# NOTE: no `from __future__ import annotations` in this module, deliberately.
# Dagster validates the `context` parameter's annotation by comparing the resolved
# CLASS, and PEP 563 string annotations make that check fail with
# "Cannot annotate `context` parameter with type AssetExecutionContext" — which reads
# as though the annotation were wrong when it is in fact correct but stringified.

from collections.abc import Iterator

from dagster import AssetCheckResult, AssetCheckSeverity, asset_check

from cfg.schema import load_dq
from dq.engine import evaluate_scope
from lakehouse.session import session
from orchestration.assets_ingest import silver_partition
from orchestration.resources import LakehouseResource


@asset_check(asset=silver_partition, blocking=False)
def data_quality_rules(lakehouse: LakehouseResource) -> Iterator[AssetCheckResult]:
    """Evaluate all 14 rules and yield one result per breach state.

    Parameters
    ----------
    lakehouse
        Resolved configuration.

    Yields
    ------
    AssetCheckResult
        One result summarising the run, with the per-rule rates in metadata.
    """
    from pathlib import Path

    settings = lakehouse.settings
    config = load_dq()
    with session(
        settings.db_path,
        profile="local",
        memory_limit=settings.duckdb_memory_limit,
        threads=lakehouse.scope.local_threads,
    ) as con:
        summary = evaluate_scope(
            con,
            lakehouse.scope,
            config,
            lake_root=settings.lake_path,
            dbt_dir=Path(__file__).resolve().parent.parent / "dbt",
        )

    halting = [b for b in summary["breaches"] if b["halts_build"]]
    yield AssetCheckResult(
        passed=not halting,
        severity=AssetCheckSeverity.ERROR if halting else AssetCheckSeverity.WARN,
        metadata={
            "rows_checked": summary["rows_checked"],
            "rows_quarantined": summary["rows_quarantined"],
            "quarantine_rate_pct": round(summary["quarantine_rate"] * 100, 4),
            "cells": summary["cells"],
            "breaches": len(summary["breaches"]),
            "halting_breaches": len(halting),
            "detail": "\n".join(b["describe"] for b in summary["breaches"]) or "none",
        },
    )
