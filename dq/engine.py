"""Evaluate the 14 rules against silver and write ``gold.fct_data_quality``.

Design notes worth stating, because they are what makes the numbers trustworthy:

**One scan per partition, not fourteen.** Every rule becomes an aggregate
expression in a single ``SELECT``, so the cost of measuring quality is one pass
over the partition rather than fourteen.

**A fact table, not a log.** Results are rows with a grain of
``(rule_id, service, year, month, run_id)``, carrying the git SHA. Fail rates are
therefore queryable and trendable across months *and* across code versions, which
means a quietly loosened threshold shows up in the data and not only in git.

**One source of truth for the ERROR predicates.** ``dbt/macros/dq_error_predicate.sql``
is *generated* from :mod:`dq.rules` by this module. dbt's staging model filters
with that macro, so the quarantine boundary in the marts and the quarantine
boundary in the fact table cannot drift apart. ``tests/dq/test_engine.py`` asserts
the committed macro is current.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb
import structlog

from cfg.schema import DQConfig, ScopeConfig
from dq.rules import RULES, failure_expression, predicate
from dq.severity import Breach, breaches, error_rules, rules_for
from lakehouse.layout import partition_file
from lakehouse.runmeta import git_dirty, git_sha, new_run_id

log = structlog.get_logger(__name__)

GENERATED_MACRO_HEADER = (
    "{#-\n"
    "  GENERATED FILE. Do not edit by hand.\n"
    "  Written by dq/engine.py::write_error_predicate_macro from dq/rules.py.\n"
    "  Regenerate with `make dq`. tests/dq/test_engine.py asserts it is current.\n"
    "\n"
    "  This macro is TRUE for a row that passes every ERROR-severity rule. It is\n"
    "  the single definition of the quarantine boundary: the DQ fact table and\n"
    "  dbt's staging model both use it, so they cannot drift apart.\n"
    "-#}\n"
)


@dataclass(frozen=True, slots=True)
class PartitionResult:
    """DQ outcome for one ``(service, year, month)`` partition."""

    service: str
    year: int
    month: int
    rows_checked: int
    rows_quarantined: int
    facts: tuple[dict[str, Any], ...]


def _measure_partition(
    con: duckdb.DuckDBPyConnection,
    config: DQConfig,
    *,
    lake_root: Path,
    service: str,
    year: int,
    month: int,
) -> tuple[int, list[dict[str, Any]]]:
    """Evaluate every applicable rule against one silver partition in one scan.

    Parameters
    ----------
    con
        Open DuckDB connection.
    config
        Validated ``cfg/dq_rules.yaml``.
    lake_root
        Lake root.
    service, year, month
        Partition key.

    Returns
    -------
    tuple of (int, list of dict)
        Rows checked, and one raw fact per rule.
    """
    path = partition_file(lake_root, "silver", service, year, month)
    if not path.exists():
        return 0, []

    applicable = rules_for(config, service)
    projections = ["count(*) AS rows_checked"]
    projections += [
        f"({failure_expression(rule.rule_id, year, month)}) AS f_{index}"
        for index, rule in enumerate(applicable)
    ]
    sql = (
        "WITH measured AS ("  # noqa: S608, all fragments are repository-computed SQL
        "SELECT *, count(*) OVER (PARTITION BY trip_id) AS _trip_id_group_size "
        f"FROM read_parquet('{path}')"
        f") SELECT {', '.join(projections)} FROM measured"
    )
    row = con.execute(sql).fetchone()
    if row is None:
        return 0, []

    rows_checked = int(row[0])
    facts: list[dict[str, Any]] = []
    for index, rule in enumerate(applicable):
        failed = int(row[index + 1] or 0)
        facts.append(
            {
                "rule_id": rule.rule_id,
                "service": service,
                "year": year,
                "month": month,
                "rows_checked": rows_checked,
                "rows_failed": failed,
                "fail_rate": (failed / rows_checked) if rows_checked else 0.0,
                "severity": rule.severity,
                "threshold": rule.threshold,
            }
        )
    return rows_checked, facts


def error_predicate_sql(service: str, config: DQConfig, year: int, month: int) -> str:
    """Build the conjunction of every ERROR-severity predicate for a service.

    Parameters
    ----------
    service
        Service name.
    config
        Validated ``cfg/dq_rules.yaml``.
    year, month
        Partition keys.

    Returns
    -------
    str
        SQL that is TRUE for a row which passes every filterable ERROR rule.
        Window-grain rules require the caller to provide their documented helper
        columns.
    """
    parts = [
        f"({predicate(rule.rule_id, year, month)})"
        for rule in error_rules(config, service)
        if RULES[rule.rule_id].grain in {"row", "window"}
    ]
    return " AND ".join(parts) if parts else "true"


def write_error_predicate_macro(config: DQConfig, dbt_dir: Path) -> Path:
    """Generate ``dbt/macros/dq_error_predicate.sql`` from :mod:`dq.rules`.

    The macro is month-agnostic: ``pickup_ts_in_file_month`` compares against the
    hive partition columns rather than against literals, so one macro serves every
    partition.

    Parameters
    ----------
    config
        Validated ``cfg/dq_rules.yaml``.
    dbt_dir
        The ``dbt/`` project directory.

    Returns
    -------
    pathlib.Path
        The written macro path.
    """
    clauses: list[str] = []
    for service in ("yellow", "green", "fhvhv"):
        # 9999/12 is a placeholder replaced immediately below by the hive columns:
        # the generated macro must work for every partition, not one month.
        sql = error_predicate_sql(service, config, 9999, 12)
        sql = sql.replace("make_date(9999, 12, 1)", "make_date(year, month, 1)")
        clauses.append(f"      WHEN '{service}' THEN ({sql})")

    body = "\n".join(clauses)
    text = (
        f"{GENERATED_MACRO_HEADER}"
        "{% macro dq_error_predicate() %}\n"
        "  (\n"
        "    CASE service\n"
        f"{body}\n"
        "      ELSE false\n"
        "    END\n"
        "  )\n"
        "{% endmacro %}\n"
    )
    path = dbt_dir / "macros" / "dq_error_predicate.sql"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    log.info("dq_macro_generated", path=str(path), bytes=len(text))
    return path


def _quarantine_partition(
    con: duckdb.DuckDBPyConnection,
    config: DQConfig,
    *,
    lake_root: Path,
    service: str,
    year: int,
    month: int,
    run_id: str,
) -> int:
    """Route ERROR-failing rows into ``gold.quarantine_trip``. Never deletes.

    Parameters
    ----------
    con
        Open DuckDB connection.
    config
        Validated ``cfg/dq_rules.yaml``.
    lake_root
        Lake root.
    service, year, month
        Partition key.
    run_id
        Current run identifier.

    Returns
    -------
    int
        Number of rows quarantined.
    """
    path = partition_file(lake_root, "silver", service, year, month)
    if not path.exists():
        return 0

    keep = error_predicate_sql(service, config, year, month)
    failed_rules = ", ".join(
        f"CASE WHEN NOT coalesce(({predicate(rule.rule_id, year, month)}), false) "
        f"THEN '{rule.rule_id}' END"
        for rule in error_rules(config, service)
        if RULES[rule.rule_id].grain in {"row", "window"}
    )
    failed_expr = f"array_to_string(list_filter([{failed_rules}], x -> x IS NOT NULL), ',')"

    con.execute(
        f"""
        CREATE OR REPLACE TEMP TABLE _quarantine_next AS
        WITH measured AS (
          SELECT *, count(*) OVER (PARTITION BY trip_id) AS _trip_id_group_size
          FROM read_parquet('{path}')
        )
        SELECT trip_id, service, {year} AS year, {month} AS month, pickup_ts, dropoff_ts,
               pu_location_id, do_location_id, trip_miles, trip_seconds, base_fare, tips,
               tolls, surcharges, cbd_congestion_fee, total_amount, driver_pay,
               passenger_count,
               {failed_expr} AS failed_rules,
               '{run_id}' AS run_id,
               now() AS quarantined_at
        FROM measured
        WHERE NOT coalesce(({keep}), false)
        """  # noqa: S608
    )
    try:
        con.execute("BEGIN TRANSACTION")
        con.execute(
            "DELETE FROM gold.quarantine_trip WHERE service = ? AND year = ? AND month = ?",
            [service, year, month],
        )
        con.execute("INSERT INTO gold.quarantine_trip SELECT * FROM _quarantine_next")
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    finally:
        con.execute("DROP TABLE IF EXISTS _quarantine_next")
    result = con.execute(
        "SELECT count(*) FROM gold.quarantine_trip WHERE service = ? AND year = ? AND month = ?",
        [service, year, month],
    ).fetchone()
    return int(result[0]) if result else 0


def evaluate_scope(
    con: duckdb.DuckDBPyConnection,
    scope: ScopeConfig,
    config: DQConfig,
    *,
    lake_root: Path,
    dbt_dir: Path,
    quarantine: bool = True,
) -> dict[str, Any]:
    """Evaluate every rule across the scope and persist the fact table.

    Parameters
    ----------
    con
        Open DuckDB connection on the lake catalogue.
    scope
        Validated scope config.
    config
        Validated ``cfg/dq_rules.yaml``.
    lake_root
        Lake root.
    dbt_dir
        The ``dbt/`` project directory, for the generated macro.
    quarantine
        Route ERROR-failing rows into ``gold.quarantine_trip``.

    Returns
    -------
    dict
        Summary payload: facts, breaches, and the quarantine accounting.
    """
    started = time.perf_counter()
    run_id = new_run_id()
    sha = git_sha()
    dirty = git_dirty()
    now = datetime.now(UTC).replace(tzinfo=None)

    write_error_predicate_macro(config, dbt_dir)

    results: list[PartitionResult] = []
    all_facts: list[dict[str, Any]] = []

    for service, year, month in scope.partitions():
        rows_checked, facts = _measure_partition(
            con, config, lake_root=lake_root, service=service, year=year, month=month
        )
        if rows_checked == 0 and not facts:
            continue
        quarantined = (
            _quarantine_partition(
                con,
                config,
                lake_root=lake_root,
                service=service,
                year=year,
                month=month,
                run_id=run_id,
            )
            if quarantine
            else 0
        )
        results.append(
            PartitionResult(service, year, month, rows_checked, quarantined, tuple(facts))
        )
        all_facts.extend(facts)
        log.info(
            "dq_partition_evaluated",
            service=service,
            year=year,
            month=month,
            rows=rows_checked,
            quarantined=quarantined,
        )

    con.execute(
        "DELETE FROM gold.fct_data_quality WHERE run_id = ?",
        [run_id],
    )
    for fact in all_facts:
        con.execute(
            """
            INSERT INTO gold.fct_data_quality (
                rule_id, service, year, month, rows_checked, rows_failed, fail_rate,
                severity, threshold, breached, run_id, git_sha, evaluated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                fact["rule_id"],
                fact["service"],
                fact["year"],
                fact["month"],
                fact["rows_checked"],
                fact["rows_failed"],
                fact["fail_rate"],
                fact["severity"],
                fact["threshold"],
                fact["fail_rate"] > fact["threshold"],
                run_id,
                sha,
                now,
            ],
        )

    found: tuple[Breach, ...] = breaches(all_facts, config)
    rows_checked_total = sum(r.rows_checked for r in results)
    quarantined_total = sum(r.rows_quarantined for r in results)

    return {
        "run_id": run_id,
        "git_sha": sha,
        "git_dirty": dirty,
        "partitions_evaluated": len(results),
        "rules_evaluated": len({f["rule_id"] for f in all_facts}),
        "cells": len(all_facts),
        "rows_checked": rows_checked_total,
        "rows_quarantined": quarantined_total,
        "quarantine_rate": (quarantined_total / rows_checked_total) if rows_checked_total else 0.0,
        "wall_seconds": round(time.perf_counter() - started, 3),
        "facts": all_facts,
        "breaches": [
            {
                "rule_id": b.rule_id,
                "service": b.service,
                "year": b.year,
                "month": b.month,
                "fail_rate": b.fail_rate,
                "threshold": b.threshold,
                "severity": b.severity,
                "halts_build": b.halts_build,
                "describe": b.describe(),
            }
            for b in found
        ],
    }
