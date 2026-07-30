#!/usr/bin/env python
"""Stage 06: THE ONLY WRITER OF PUBLISHED NUMBERS.

Every number in ``README.md`` and ``reports/RESULTS.md`` is rendered here from a
``reports/*.json`` artifact. Nothing is hand-typed, and ``docs-drift.yml``
re-renders both files in CI and fails the build on any diff. This makes
"no fabricated numbers" a property of the repository rather than a promise in a
document.

The rule this file enforces: **if a number cannot be traced to a JSON artifact
produced by a make target, it does not appear.** A missing measurement renders as
an empty cell with a stated reason, never as a zero and never as an estimate.

Output
------
``reports/RESULTS.md``
    Tables 1-6, the methodology, and a ``What did NOT work`` section.
``README.md``
    The generated block between the ``<!-- BEGIN GENERATED ... -->`` markers.

Usage
-----
::

    uv run python 06_report.py --scope smoke
    uv run python 06_report.py --render-only      # CI: re-render, then diff
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from bench.audit import validate_summary_raw_trials
from ingestion.config import get_settings
from lakehouse.cli import add_common_args, build_context, fmt_int
from lakehouse.publication import (
    README_DOCUMENT_PATH,
    RESULTS_DOCUMENT_PATH,
    path_from_reports_directory,
)
from lakehouse.runmeta import format_git_provenance

REPO_ROOT = Path(__file__).resolve().parent
REPORTS = REPO_ROOT / "reports"

BEGIN = "<!-- BEGIN GENERATED: 06_report.py -->"
END = "<!-- END GENERATED: 06_report.py -->"
MISSING = ""
INCREMENTAL_NUMERIC_FIELDS = (
    "partitions_touched",
    "rows_written",
    "wall_seconds",
    "peak_rss_gb",
    "row_count_after",
)
EXPECTED_NO_CHANGE_RERUNS = (
    "re-run 1, nothing changed upstream",
    "re-run 2, nothing changed upstream",
)


def load(reports_dir: Path, name: str) -> dict[str, Any] | None:
    """Load a report artifact if it exists.

    Parameters
    ----------
    name
        Path relative to ``reports/``.

    Returns
    -------
    dict or None
        The decoded artifact, or ``None`` when the stage that produces it has not
        been run. A missing artifact renders as an empty cell, never as a zero.
    """
    path = reports_dir / name
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def gb(value: int | float | None) -> str:
    """Render bytes as GB to two decimals, or an empty cell."""
    if value is None:
        return MISSING
    return f"{float(value) / 1024**3:.2f}"


def mb(value: int | float | None) -> str:
    """Render bytes as MB to one decimal, or an empty cell."""
    if value is None:
        return MISSING
    return f"{float(value) / 1024**2:.1f}"


def ms(value: float | None) -> str:
    """Render milliseconds to one decimal, or an empty cell."""
    return MISSING if value is None else f"{value:.1f}"


def num(value: int | float | None) -> str:
    """Render an integer with thousands separators, or an empty cell."""
    return MISSING if value is None else fmt_int(int(value))


def rate(rows: int | None, seconds: float | None) -> str:
    """Render a DERIVED throughput, deliberately not as a grouped integer.

    Throughput is arithmetic over two measured numbers, not itself a measurement in
    any artifact. Rendering it as ``615,895`` would make it look like a counted
    quantity to `scripts/check_numbers.py` and to a reader; ``0.62 M rows/s`` is the
    same information without the false provenance. The check flagged exactly this,
    which is the check working.

    Parameters
    ----------
    rows
        Row count.
    seconds
        Wall-clock seconds.

    Returns
    -------
    str
        e.g. ``0.62 M rows/s``, or an empty cell.
    """
    if not rows or not seconds:
        return MISSING
    return f"{rows / seconds / 1e6:.2f} M rows/s"


def pct(value: float | None, places: int = 4) -> str:
    """Render a fraction as a percentage, or an empty cell."""
    return MISSING if value is None else f"{value * 100:.{places}f}%"


def validate_incrementality_artifact(artifact: dict[str, Any]) -> None:
    """Reject incomplete or false incrementality evidence before Table 5.

    ``measurement_status`` describes whether every numeric operation field was
    measured. A partially measured row names its null fields explicitly in
    ``not_measured_fields`` and carries one human-readable reason. The artifact
    must also contain two consecutive no-change re-runs. When upstream verification
    completed, both must write zero rows, touch zero partitions, and preserve the
    same row count. When upstream verification was unavailable, both rows must say
    that idempotency was not measured and give a reason.

    Parameters
    ----------
    artifact
        Decoded ``reports/incrementality.json``.

    Raises
    ------
    ValueError
        If statuses are absent/inconsistent, an unmeasured field is numeric
        (including ``0.0``), a null lacks a stated reason, or the two-rerun
        idempotency contract is absent, false, or ambiguously partial.
    """
    operations = artifact.get("operations")
    if not isinstance(operations, list):
        raise ValueError("incrementality artifact must contain an operations list")
    for index, operation in enumerate(operations):
        if not isinstance(operation, dict):
            raise ValueError(f"incrementality operation {index} is not an object")
        label = str(operation.get("operation") or f"operation {index}")
        status = operation.get("measurement_status")
        if status not in {"measured", "not_measured"}:
            raise ValueError(f"{label}: invalid or missing measurement_status")

        raw_fields = operation.get("not_measured_fields", [])
        if not isinstance(raw_fields, list) or not all(
            isinstance(field, str) for field in raw_fields
        ):
            raise ValueError(f"{label}: not_measured_fields must be a list of field names")
        not_measured_fields = set(raw_fields)
        unknown = not_measured_fields - set(INCREMENTAL_NUMERIC_FIELDS)
        if unknown:
            raise ValueError(f"{label}: unknown not_measured_fields: {sorted(unknown)}")

        reason = operation.get("not_measured_reason")
        if status == "measured":
            if not_measured_fields or reason is not None:
                raise ValueError(f"{label}: measured rows cannot name unmeasured fields")
        elif not not_measured_fields:
            raise ValueError(f"{label}: not_measured status must name the affected fields")
        elif not isinstance(reason, str) or not reason.strip():
            raise ValueError(f"{label}: not_measured status requires not_measured_reason")

        for field in INCREMENTAL_NUMERIC_FIELDS:
            value = operation.get(field)
            if field in not_measured_fields:
                if value is not None:
                    raise ValueError(
                        f"{label}: {field} is numeric while its status is not_measured; "
                        "use JSON null"
                    )
                continue
            if value is None:
                raise ValueError(f"{label}: {field} is null without not_measured status")
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise ValueError(f"{label}: {field} must be numeric or an explained null")
        if label.startswith("initial build") and operation.get("idempotent") is not None:
            raise ValueError(f"{label}: a build that was not executed cannot claim idempotency")

    operation_rows = [
        operation for operation in operations if operation.get("operation_type") == "operation"
    ]
    rerun_positions = [
        index
        for index, operation in enumerate(operation_rows)
        if operation.get("operation") in EXPECTED_NO_CHANGE_RERUNS
    ]
    reruns = [operation_rows[index] for index in rerun_positions]
    rerun_labels = tuple(str(operation.get("operation")) for operation in reruns)
    if (
        rerun_labels != EXPECTED_NO_CHANGE_RERUNS
        or len(rerun_positions) != 2
        or rerun_positions[1] != rerun_positions[0] + 1
    ):
        raise ValueError(
            "incrementality artifact must contain ordered, adjacent re-run 1 and "
            "re-run 2 no-change operations"
        )
    idempotency_values = tuple(operation.get("idempotent") for operation in reruns)
    for operation in reruns:
        if operation.get("idempotent") is False and (
            operation["partitions_touched"] != 0 or operation["rows_written"] != 0
        ):
            raise ValueError(
                f"{operation['operation']}: no-change re-run must touch and write zero"
            )
    if idempotency_values == (True, True):
        row_counts = {operation["row_count_after"] for operation in reruns}
        for operation in reruns:
            label = str(operation["operation"])
            if operation["measurement_status"] != "measured":
                raise ValueError(f"{label}: consecutive no-change re-run must be measured")
            if operation["partitions_touched"] != 0 or operation["rows_written"] != 0:
                raise ValueError(f"{label}: no-change re-run must touch and write zero")
            if operation.get("all_partitions_skipped") is not True:
                raise ValueError(f"{label}: no-change re-run did not skip every expected partition")
        if len(row_counts) != 1:
            raise ValueError("consecutive no-change re-runs changed the lake row count")
    elif idempotency_values == (None, None):
        for operation in reruns:
            label = str(operation["operation"])
            reason = operation.get("idempotency_not_measured_reason")
            if not isinstance(reason, str) or not reason.strip():
                raise ValueError(f"{label}: unmeasured idempotency requires a reason")
    else:
        raise ValueError(
            "consecutive no-change re-runs must both pass or both report idempotency "
            "as not measured"
        )


# ── Table 1 ──────────────────────────────────────────────────────────────────
def table1(
    scale: dict[str, Any] | None,
    lake: dict[str, Any] | None,
    silver: dict[str, Any] | None,
    marts: dict[str, Any] | None,
    dq: dict[str, Any] | None,
) -> str:
    """Render Table 1: lakehouse scale and build.

    Parameters
    ----------
    scale, lake, silver, marts, dq
        The five artifacts this table draws on. Any may be ``None``.

    Returns
    -------
    str
        Markdown.
    """
    lines = [
        "| Layer | Units | Rows | Footprint (GB; remote = upstream bytes) | "
        "Build wall-clock (s) | "
        "Peak RSS (GB; gold = dbt child) | "
        "Throughput (rows/s) |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    layers = (lake or {}).get("layers", {})

    if scale:
        rows = int(scale["total_rows"])
        wall = float(scale["wall_seconds"])
        lines.append(
            f"| remote source | {num(scale['files_measured'])} source files | {num(rows)} | "
            f"{gb(scale.get('source_bytes'))} | {wall:.1f} | "
            f"{float(scale['peak_rss_gb']):.2f} | {rate(rows, wall)} |"
        )
    else:
        lines.append(
            f"| remote source | {MISSING} | {MISSING} | {MISSING} | {MISSING} "
            f"| {MISSING} | {MISSING} |"
        )

    bronze = layers.get("bronze", {})
    # bronze rows come from the SILVER artifact, not from scale.json: silver is
    # row-preserving and was built from the lake actually landed, whereas scale.json
    # may have measured a wider scope remotely.
    bronze_rows = silver["rows_out"] if silver else None
    lines.append(
        f"| bronze | {num(bronze.get('partitions'))} partitions | {num(bronze_rows)} | "
        f"{gb(bronze.get('bytes'))} | {MISSING} | {MISSING} | {MISSING} |"
    )

    silver_layer = layers.get("silver", {})
    silver_built = int((silver or {}).get("partitions_built", 0))
    if silver and silver_built > 0:
        wall = float(silver["wall_seconds"])
        rows = int(silver["rows_out"])
        rows_built = sum(
            int(result["rows_out"])
            for result in silver.get("results", [])
            if not result.get("skipped", False)
        )
        lines.append(
            f"| silver | {num(silver_layer.get('partitions'))} partitions | {num(rows)} | "
            f"{gb(silver_layer.get('bytes') or silver.get('silver_bytes'))} | {wall:.1f} | "
            f"{float(silver['peak_rss_gb']):.2f} | {rate(rows_built, wall)} |"
        )
    elif silver:
        rows = int(silver["rows_out"])
        lines.append(
            f"| silver | {num(silver_layer.get('partitions'))} partitions | {num(rows)} | "
            f"{gb(silver_layer.get('bytes') or silver.get('silver_bytes'))} | {MISSING} | "
            f"{MISSING} | {MISSING} |"
        )
    else:
        lines.append(
            f"| silver | {MISSING} | {MISSING} | {MISSING} | {MISSING} | {MISSING} | {MISSING} |"
        )

    if marts:
        wall = float(marts["wall_seconds"])
        rows = int(marts["mart_rows"]["fct_trip"])
        child_peak = marts.get("dbt_child_peak_rss_gb")
        lines.append(
            f"| gold (DuckDB catalog file) | {len(marts['mart_rows'])} relations | "
            f"{num(rows)} | "
            f"{gb(layers.get('catalogue', {}).get('bytes'))} | {wall:.1f} | "
            f"{f'{float(child_peak):.2f}' if child_peak is not None else MISSING} | "
            f"{rate(rows, wall)} |"
        )
    else:
        lines.append(
            f"| gold (DuckDB catalog file) | {MISSING} | {MISSING} | {MISSING} | {MISSING} | "
            f"{MISSING} | {MISSING} |"
        )

    peaks = [float(x["peak_rss_gb"]) for x in (scale, dq) if x and x.get("peak_rss_gb") is not None]
    if silver and silver_built > 0 and silver.get("peak_rss_gb") is not None:
        peaks.append(float(silver["peak_rss_gb"]))
    if marts and marts.get("dbt_child_peak_rss_gb") is not None:
        peaks.append(float(marts["dbt_child_peak_rss_gb"]))
    lines.append(
        f"| **LOCAL TOTAL / RECORDED MAX** | | | "
        f"**{gb((lake or {}).get('total_bytes'))}** |  | **{max(peaks):.2f}** | |"
        if peaks
        else f"| **LOCAL TOTAL / RECORDED MAX** | | | {MISSING} | | {MISSING} | |"
    )
    notes: list[str] = []
    if silver and silver_built == 0:
        skipped = int(silver.get("partitions_skipped", 0))
        scope = str((silver.get("run_meta") or {}).get("scope") or "smoke")
        notes.append(
            f"The recorded silver run built no partitions (all {skipped} were skipped as "
            "unchanged), so its metadata-scan wall-clock, parent RSS, and throughput are not "
            "build measurements and render as empty cells. Produce a build measurement with "
            f"`UV_CACHE_DIR=/private/tmp/uvcache26 uv run python 02_build_silver.py --scope "
            f"{scope} --force`."
        )
    if marts and marts.get("dbt_child_peak_rss_gb") is None:
        scope = str((marts.get("run_meta") or {}).get("scope") or "smoke")
        notes.append(
            "Gold peak RSS renders as an empty cell because this legacy artifact measured only the "
            "thin Python parent, not the dbt child that performed the build. Regenerate with "
            f"`UV_CACHE_DIR=/private/tmp/uvcache26 uv run python 04_build_marts.py --scope "
            f"{scope} --force`."
        )
    if notes:
        lines += ["", *[f"<sub>{note}</sub>" for note in notes]]
    lines += [
        "",
        "<sub>An end-to-end build wall time was not measured: the rows combine a dev "
        "remote count with smoke lake stages, and bronze landing has no recorded stage "
        "timing. The remote footprint is upstream HTTP Content-Length, not local disk "
        "usage or measured transferred bytes.</sub>",
    ]
    return "\n".join(lines)


# ── Table 2 ──────────────────────────────────────────────────────────────────
def table2(bench: dict[str, Any] | None) -> str:
    """Render Table 2: query latency by storage backend.

    Parameters
    ----------
    bench
        ``reports/benchmarks/summary.json``, or ``None``.

    Returns
    -------
    str
        Markdown.
    """
    header = [
        "| # | Query | Backend | Mode | Rows out | p50 (ms) | 95% CI for p50 (ms) | "
        "p95 (ms) | Bytes read (MB) | "
        "Process peak RSS (GB, cumulative) | Speedup vs remote |",
        "|---|---|---|---|---:|---:|---|---:|---:|---:|---:|",
    ]
    if not bench:
        return "\n".join([*header, f"| {MISSING} | not yet measured | | | | | | | | |"])

    rows: list[str] = []
    for index, cell in enumerate(
        sorted(bench["cells"], key=lambda c: (c["query"], c["backend"], c["mode"])), start=1
    ):
        speedup = cell.get("speedup_vs_remote")
        process_peak = cell.get(
            "process_peak_rss_gb_cumulative",
            cell.get("peak_rss_gb"),
        )
        median_ci = f"[{float(cell['ci_low']):.1f}, {float(cell['ci_high']):.1f}]"
        rows.append(
            f"| {index} | `{cell['query']}` | `{cell['backend']}` | {cell['mode']} | "
            f"{num(cell['rows_out'])} | {ms(cell['p50'])} | {median_ci} | "
            f"{ms(cell['p95'])} | "
            f"{mb(cell.get('bytes_read'))} | "
            f"{f'{float(process_peak):.2f}' if process_peak is not None else MISSING} | "
            f"{f'{speedup:.2f}x' if speedup else MISSING} |"
        )
    out = header + rows
    if bench.get("skipped_cells"):
        out += [
            "",
            "**Empty cells**, with the reason for each:",
            "",
            "| Cell | Reason |",
            "|---|---|",
        ]
        out += [f"| `{s['cell']}` | {s['reason']} |" for s in bench["skipped_cells"]]
    trials_run_id = str(
        bench.get("trials_run_id") or (bench.get("run_meta") or {}).get("run_id") or "unknown"
    )
    raw_path = str(bench.get("raw_trials") or "unrecorded")
    raw_lines = bench.get("raw_trials_line_count")
    raw_sha = str(bench.get("raw_trials_sha256") or "unrecorded")
    commit = format_git_provenance(bench.get("run_meta") or {})
    out += [
        "",
        "<sub>The RSS field is a monotonic process-wide high-water mark from `ru_maxrss`: it "
        "includes every earlier cell in the same benchmark process and is **not a per-query "
        "peak**. "
        f"Trials run id `{trials_run_id}` · raw observations `{raw_path}` "
        f"({raw_lines if raw_lines is not None else MISSING} lines, sha256 `{raw_sha}`) · "
        f"commit `{commit}`.</sub>",
    ]
    return "\n".join(out)


# ── Table 3 ──────────────────────────────────────────────────────────────────
def table3(bench: dict[str, Any] | None) -> str:
    """Render Table 3: ablations with mechanical verdicts.

    Parameters
    ----------
    bench
        ``reports/benchmarks/summary.json``, or ``None``.

    Returns
    -------
    str
        Markdown.
    """
    header = [
        "| Ablation | Variant | Median (ms) | Δ vs control (ms) | Δ (%) | 95% CI of Δ | "
        "Bytes read (MB) | On-disk (GB) | **Verdict** |",
        "|---|---|---:|---:|---:|---|---:|---:|---|",
    ]
    if not bench or not bench.get("ablations"):
        return "\n".join([*header, f"| {MISSING} | not yet measured | | | | | | | |"])

    rows: list[str] = []
    for row in bench["ablations"]:
        ci = (
            f"[{row['ci_low']:+.1f}, {row['ci_high']:+.1f}]"
            if row.get("ci_low") is not None
            else MISSING
        )
        delta_pct = (
            f"{row['delta_pct'] * 100:+.1f}%" if row.get("delta_pct") is not None else MISSING
        )
        rows.append(
            f"| `{row['ablation']}` | {row['variant']} | {ms(row['median_ms'])} | "
            f"{ms(row['delta_ms']) if row['delta_ms'] is not None else MISSING} | {delta_pct} | "
            f"{ci} | {mb(row.get('bytes_read'))} | {gb(row.get('on_disk_bytes'))} | "
            f"{('**' + row['verdict'] + '**') if row.get('verdict') else 'control'} |"
        )
    return "\n".join(header + rows)


# ── Table 4 ──────────────────────────────────────────────────────────────────
def table4(dq: dict[str, Any] | None) -> str:
    """Render Table 4: the data-quality scorecard.

    Parameters
    ----------
    dq
        ``reports/dq_summary.json``, or ``None``.

    Returns
    -------
    str
        Markdown.
    """
    header = [
        "| Rule ID | Severity | Services | Rows checked | Rows failed | Fail rate | "
        "Threshold | Worst partition |",
        "|---|---|---|---:|---:|---:|---:|---|",
    ]
    if not dq:
        return "\n".join([*header, f"| {MISSING} | not yet measured | | | | | | |"])
    rows = [
        f"| `{r['rule_id']}` | {str(r['severity']).upper()} | {r['services']} | "
        f"{num(r['rows_checked'])} | {num(r['rows_failed'])} | {pct(r['fail_rate'])} | "
        f"{pct(r['threshold'])} | {r['worst_partition'] or MISSING} |"
        for r in dq["scorecard"]
    ]
    return "\n".join(header + rows)


# ── Table 5 ──────────────────────────────────────────────────────────────────
def table5(incr: dict[str, Any] | None) -> str:
    """Render Table 5: incrementality and idempotency.

    Parameters
    ----------
    incr
        ``reports/incrementality.json``, or ``None``.

    Returns
    -------
    str
        Markdown.
    """
    header = [
        "| Operation | Partitions touched | Rows written | Wall-clock (s) | Peak RSS (GB) | "
        "Row count after | Idempotent? |",
        "|---|---:|---:|---:|---:|---:|---|",
    ]
    if not incr:
        return "\n".join([*header, f"| {MISSING} | not yet measured | | | | | |"])
    validate_incrementality_artifact(incr)
    rows: list[str] = []
    footnotes: list[str] = []
    assertions: list[str] = []
    for operation in incr["operations"]:
        if operation.get("operation_type") == "filesystem_assertion":
            assertions.append(
                f"Filesystem assertion: {operation['operation']}; observed "
                f"{num(operation.get('observed_count'))}, expected "
                f"{num(operation.get('expected_count'))} "
                f"({'PASS' if operation['idempotent'] else 'FAIL'}). "
                f"{operation['not_measured_reason']}"
            )
            continue
        marker = ""
        if operation["measurement_status"] == "not_measured":
            marker = f" [{len(footnotes) + 1}]"
            footnotes.append(str(operation["not_measured_reason"]))
        if operation.get("idempotent") is None and operation.get("idempotency_not_measured_reason"):
            marker = f" [{len(footnotes) + 1}]"
            footnotes.append(str(operation["idempotency_not_measured_reason"]))
        wall = operation["wall_seconds"]
        peak = operation["peak_rss_gb"]
        idempotent = operation.get("idempotent")
        idempotent_label = "not measured" if idempotent is None else ("yes" if idempotent else "NO")
        rows.append(
            f"| {operation['operation']}{marker} | {num(operation['partitions_touched'])} | "
            f"{num(operation['rows_written'])} | "
            f"{MISSING if wall is None else f'{float(wall):.1f}'} | "
            f"{MISSING if peak is None else f'{float(peak):.2f}'} | "
            f"{num(operation['row_count_after'])} | "
            f"{idempotent_label} |"
        )
    notes = [f"[{index}] {reason}" for index, reason in enumerate(footnotes, start=1)]
    return "\n\n".join(
        section
        for section in ("\n".join(header + rows), "\n\n".join(notes), "\n".join(assertions))
        if section
    )


# ── Table 6 ──────────────────────────────────────────────────────────────────
def table6(findings: dict[str, Any] | None) -> str:
    """Render Table 6: analytical findings, every row carrying its caveat.

    Parameters
    ----------
    findings
        ``reports/findings.json``, or ``None``.

    Returns
    -------
    str
        Markdown.
    """
    header = [
        "| Question | Metric | Observed result | Δ | Δ (%) | Caveat |",
        "|---|---|---|---:|---:|---|",
    ]
    if not findings:
        return "\n".join([*header, f"| {MISSING} | not yet measured | | | | |"])
    rows = []
    for r in findings["rows"]:
        question = str(r["question"])
        metric = str(r["metric"])
        observed = str(r["observed"]) if r.get("observed") is not None else None
        raw_delta = str(r["delta"])
        delta = "" if raw_delta == "n/a" else raw_delta
        caveat = str(r["caveat"])

        # Backward-compatible truth correction for the committed June-only
        # artifact. The generator now emits ``observed`` directly; old pre/post
        # keys are interpreted by what was actually measured, never by their old
        # labels, so a stale artifact cannot republish a fabricated pre-period.
        if observed is None and question.startswith("Q2 "):
            question = "Q2 observed CBD congestion-charge metrics"
            if metric == "share of trips carrying a nonzero CBD fee":
                metric = f"{metric} ({delta})"
                observed = r["post"]
                delta = MISSING
                caveat = (
                    "Only June 2025 is observed, entirely after the charge took effect; no "
                    "pre-period exists in this lake. No control group or seasonality adjustment "
                    "is available. This is descriptive only, NOT a causal estimate."
                )
            elif metric == "average total fare, CBD-charged vs not charged":
                observed = f"CBD-charged trips: {r['post']}; CBD-uncharged trips: {r['pre']}"
                caveat = (
                    "CBD-charged trips are longer and more central by selection; selection bias "
                    "prevents attributing this fare gap to the fee. Only June 2025 is observed, "
                    "entirely after the charge took effect; no pre-period exists in this lake. "
                    "No control group or seasonality adjustment is available. This is descriptive "
                    "only, NOT a causal estimate."
                )
            elif metric == "CBD fee revenue collected in the scope":
                observed = r["post"]
                delta = MISSING
                caveat = (
                    "Sum of a published per-trip fee column. Only June 2025 is observed, entirely "
                    "after the charge took effect; no pre-period exists in this lake. No control "
                    "group or seasonality adjustment is available. This is descriptive only, "
                    "NOT a causal estimate."
                )
        elif observed is None:
            prior = r.get("pre")
            current = r.get("post")
            observed = (
                current if prior in {None, MISSING} else f"observed: {current}; comparison: {prior}"
            )

        delta_pct = f"{r['delta_pct'] * 100:+.2f}%" if r.get("delta_pct") is not None else MISSING
        rows.append(f"| {question} | {metric} | {observed} | {delta} | {delta_pct} | {caveat} |")
    return "\n".join(header + rows)


def key_findings(
    scale: dict[str, Any] | None,
    dq: dict[str, Any] | None,
    bench: dict[str, Any] | None,
    ancient: dict[str, Any] | None,
) -> str:
    """Render the Key Findings bullets, each with a hard number or an empty cell.

    Parameters
    ----------
    scale, dq, bench, ancient
        Artifacts. Any may be ``None``.

    Returns
    -------
    str
        Markdown bullet list.
    """
    bullets: list[str] = []
    if scale:
        bullets.append(
            f"- **{fmt_int(scale['total_rows'])} real NYC trip records** counted across "
            f"{scale['files_measured']} remote Parquet files in "
            f"{float(scale['wall_seconds']):.1f} s at a peak RSS of "
            f"{float(scale['peak_rss_gb']):.2f} GB, against a stated 24.0 GB ceiling; "
            "Parquet footer ranges transferred, with no complete source file persisted. "
            "Transferred metadata bytes were not measured."
        )
    if ancient:
        bullets.append(
            f"- **{ancient['rows_out_of_year']} of {fmt_int(ancient['rows_total'])} "
            f"{ancient['service']} {ancient['year']} rows "
            f"({ancient['fail_rate'] * 100:.5f}%) carry a pickup timestamp outside "
            f"{ancient['year']}**, including "
            + ", ".join(
                f"{m['pickup_month'][:7]} ({m['rows']})" for m in ancient["out_of_year_months"]
            )
            + ". The city's own 2025 files contain trips dated 2007 and 2008."
        )
    if dq:
        worst = dq["scorecard"][0] if dq["scorecard"] else None
        if worst:
            # Every DQ rule in cfg/dq_rules.yaml is defined by THIS project. None is
            # taken from a TLC data dictionary, so a failure is a disagreement with a
            # rule stated here, not evidence that "the feed is wrong".
            bullets.append(
                f"- **{pct(worst['fail_rate'])} of {fmt_int(worst['rows_checked'])} checked "
                f"rows fail `{worst['rule_id']}`** ({worst['services']}), a rule this project "
                "defines in `cfg/dq_rules.yaml`. TLC publishes no reconciliation contract, so "
                "this measures disagreement with a rule stated here, not a defect the publisher "
                "acknowledges."
            )
    if bench and bench.get("ablations"):
        nulls = [r for r in bench["ablations"] if r.get("verdict") == "NULL"]
        if nulls:
            row = nulls[0]
            bullets.append(
                f"- **Something that did not work:** `{row['ablation']}` / {row['variant']} "
                f"changed nothing measurable: Δ {ms(row['delta_ms'])} ms, 95% CI "
                f"[{row['ci_low']:+.1f}, {row['ci_high']:+.1f}], verdict **NULL**. The interval "
                "contains zero, so the harness assigned the word, not the author."
            )
        else:
            counts = bench.get("verdict_counts") or {}
            comparisons = sum(int(value) for value in counts.values())
            families = len({row["ablation"] for row in bench["ablations"]})
            bullets.append(
                f"- **The measured {comparisons} variant comparisons across {families} "
                f"ablation families produced {int(counts.get('WIN', 0))} WIN, "
                f"{int(counts.get('REGRESSION', 0))} REGRESSION, and "
                f"{int(counts.get('NULL', 0))} NULL verdicts.** Zero NULLs do not imply "
                "that every tuning helps, and the comparison set was not adjusted for "
                "multiplicity."
            )
    return "\n".join(bullets) if bullets else "- Not yet measured."


def render_readme_block(
    artifacts: dict[str, Any],
    *,
    methodology_link: str = "docs/benchmark-methodology.md",
) -> str:
    """Render the generated block injected into the README.

    Parameters
    ----------
    artifacts
        Mapping of artifact name to decoded JSON (or ``None``).

    Returns
    -------
    str
        Markdown between the generated markers.
    """
    scale = artifacts["scale"]
    dq = artifacts["dq"]
    bench = artifacts["bench"]
    protocol = (bench or {}).get("protocol", {})
    repeat_note = (
        f"p50/p95 over {protocol['repeats']} repeats after {protocol['warmups']} warmups. "
        if protocol
        else "Repeat and warmup counts were not measured. "
    )
    count_scope = scale["scope"]["name"] if scale else "unmeasured"
    lake_scope = artifacts["silver"]["run_meta"]["scope"] if artifacts["silver"] else "unmeasured"
    # Table 1 COMPOSITES several artifacts, each produced by its own run. Citing one
    # commit for the whole table was false provenance: the footer named the commit of
    # the remote count while the build rows came from later ones. Every contributing
    # artifact now states its own commit, so a reader can tell which rows are from
    # which run and see when one of them is older than the rest.
    provenance_sources = (
        ("remote count", scale),
        ("silver build", artifacts["silver"]),
        ("gold marts", artifacts["marts"]),
        ("on-disk sizes", artifacts["lake"]),
    )
    per_row_provenance = "; ".join(
        f"{label} `{format_git_provenance(artifact['run_meta'])}`"
        for label, artifact in provenance_sources
        if artifact and artifact.get("run_meta")
    )
    # TWO scopes are named on purpose. The remote count and the built lake were run at
    # different scopes, and collapsing them into one label would misattribute the row
    # count of one to the disk footprint of the other.
    footer = (
        f"<sub>The `remote source` row was measured at **SCOPE={count_scope}** "
        f"(`make count SCOPE={count_scope}`, Parquet footer ranges only; no complete "
        "source file persisted). "
        f"The bronze/silver/gold rows are the lake actually built, at "
        f"**SCOPE={lake_scope}**. Reproduce: `make count SCOPE={count_scope} && "
        f"make all SCOPE={lake_scope}`. This table composites separate runs, so each "
        f"contributing artifact carries its own commit: {per_row_provenance}. "
        "MacBook Pro, Apple Silicon, host-native, not Docker.</sub>"
    )
    catalogue_note = (
        "<sub>Storage note: the `gold (DuckDB catalog file)` figure is the size of the whole "
        "`nyc.duckdb` file. That catalogue also holds a benchmark-native copy of silver and dbt "
        "backup relations, so the figure is an **upper bound** on the gold marts rather than their "
        "size. `reports/lake_size.json` records relation row counts as supporting evidence; DuckDB "
        "does not expose a per-relation byte breakdown here.</sub>"
    )
    return "\n\n".join(
        [
            "## Key findings",
            "",
            key_findings(scale, dq, bench, artifacts["ancient"]),
            "## Results",
            "",
            "### Table 1: Lakehouse scale and build",
            "",
            table1(scale, artifacts["lake"], artifacts["silver"], artifacts["marts"], dq),
            f"{footer}\n\n{catalogue_note}",
            "### Table 2: Query latency by storage backend",
            "",
            table2(bench),
            '<sub>"Cold" = a fresh DuckDB connection per trial; the macOS page cache is NOT purged '
            "(that requires `sudo purge`, which is off by default for reproducibility). Warm = same "
            "connection, post-warmup. "
            f"{repeat_note}"
            "The RSS column is a cumulative process high-water mark and is not a per-query peak. "
            "**`Bytes read` is NOT comparable across backends here.** It is taken verbatim from "
            "DuckDB 1.5.5's detailed profile, and that profile populates a scan-bytes counter for "
            "the native table scan but not for the Parquet reader. The Parquet rows report a "
            "near-zero figure that is a gap in the instrumentation, not evidence of pruning. "
            "`os.path.getsize` measures a different quantity and is not substituted into this "
            f"column. See [benchmark methodology]({methodology_link}). "
            f"Benchmark scope: {scope_description(bench)}.</sub>",
            "### Table 3: Ablations, with mechanical verdicts",
            "",
            table3(bench),
            "<sub>`Verdict` is computed from the bootstrap 95% CI of Δ and nothing else: **NULL** iff "
            "the interval contains 0, **REGRESSION** iff it lies entirely on the worse side. "
            f"Benchmark scope: {scope_description(bench)}.</sub>",
            "### Table 4: Data-quality scorecard",
            "",
            table4(dq),
            (
                f"<sub>DQ scope: {scope_description(dq)}. "
                f"{fmt_int(dq['rows_quarantined'])} rows "
                f"({pct(dq['quarantine_rate'])}) failed an ERROR-severity rule and were routed to "
                "`gold.quarantine_trip` rather than deleted. `count(fct_trip) + "
                "count(quarantine_trip) == count(silver)` is asserted in "
                "`tests/dq/test_engine.py`. Fail rates use four decimal places: "
                "several real rates here are ~0.0001%, and two decimals would render them "
                "`0.00%`.</sub>"
            )
            if dq
            else "<sub>Not yet measured.</sub>",
            "### Table 5: Incrementality and idempotency",
            "",
            table5(artifacts["incr"]),
            f"<sub>Incrementality scope: {scope_description(artifacts['incr'])}.</sub>",
            "### Table 6: Analytical findings",
            "",
            table6(artifacts["findings"]),
            f"<sub>Findings scope: {scope_description(artifacts['findings'])}. "
            "Every row carries a caveat. Congestion rows are descriptive, make no causal "
            "estimate, and label the charged-versus-uncharged comparison with its selection "
            "bias.</sub>",
        ]
    )


def scope_description(artifact: dict[str, Any] | None) -> str:
    """Render exact scope identity from one artifact's run metadata."""
    if not artifact:
        return "not measured"
    meta = artifact.get("run_meta") or {}
    scope = str(meta.get("scope") or "unrecorded")
    services = meta.get("services")
    months = meta.get("months")
    if services and months:
        return f"SCOPE={scope}, services={','.join(services)}, months={','.join(months)}"
    return f"SCOPE={scope}; effective services/months were not recorded in this older artifact"


def inject(readme: Path, block: str) -> bool:
    """Replace the generated block in the README.

    Parameters
    ----------
    readme
        Path to ``README.md``.
    block
        The rendered block.

    Returns
    -------
    bool
        True if the file changed.

    Raises
    ------
    ValueError
        If the markers are missing, silently appending would let a hand-edited
        table survive.
    """
    text = readme.read_text(encoding="utf-8")
    if BEGIN not in text or END not in text:
        raise ValueError(
            f"README.md is missing the generated markers {BEGIN!r} / {END!r}. "
            "06_report.py refuses to guess where its output belongs."
        )
    head, _, rest = text.partition(BEGIN)
    _, _, tail = rest.partition(END)
    updated = f"{head}{BEGIN}\n\n{block}\n\n{END}{tail}"
    if updated == text:
        return False
    readme.write_text(updated, encoding="utf-8")
    return True


def render_results(artifacts: dict[str, Any]) -> str:
    """Render ``reports/RESULTS.md``.

    Parameters
    ----------
    artifacts
        Mapping of artifact name to decoded JSON.

    Returns
    -------
    str
        The full document.
    """
    bench = artifacts["bench"]
    negatives = negative_findings(artifacts)
    lines = [
        "# Results and analysis",
        "",
        "<!-- GENERATED by `make report` (06_report.py). Every number here is rendered from a -->",
        "<!-- reports/*.json artifact. docs-drift.yml re-renders this file in CI and fails on  -->",
        "<!-- any diff, so a hand-edited number is a build failure.                            -->",
        "",
        "**Scope note:** this document combines separately measured artifacts. Each table "
        "names its own scope; Table 1 is explicitly a cross-scope composite.",
        "",
        "The scope is a config value (`cfg/scope_*.yaml`), not a code path.",
        "The configured full window is a flag change: `make all SCOPE=full`. It has not been",
        "executed, and no full-scope result is reported.",
        "",
        render_readme_block(artifacts, methodology_link="../docs/benchmark-methodology.md"),
        "",
        "## Method",
        "",
    ]
    if bench:
        protocol = bench["protocol"]
        lines += [
            f"- **{protocol['repeats']} recorded repeats** after {protocol['warmups']} discarded "
            "warmups, per (query, backend, mode) cell.",
            f"- **Cold semantics:** {protocol['cold_semantics']}",
            f"- **Bootstrap:** {protocol['bootstrap_resamples']:,} resamples, "
            f"{protocol['ci_level'] * 100:.0f}% percentile interval, seed "
            f"{protocol['seed']} so a published interval is reproducible.",
            "- **Verdicts are mechanical.** `bench/stats.py::verdict` takes an interval and a "
            "direction, and nothing else; there is no threshold parameter to tune.",
            "",
            "**Not controlled:**",
            "",
        ]
        lines += [f"- {item}" for item in protocol["not_controlled"]]
    else:
        lines.append("The benchmark has not been run at this scope yet.")

    lines += ["", "## What did NOT work", "", *negatives, ""]
    return "\n".join(lines)


def negative_findings(artifacts: dict[str, Any]) -> list[str]:
    """Collect the honest negatives, numbered.

    A NULL result honestly measured is a legitimate finding. This section is
    required to have at least two numbered entries, and ``docs-drift.yml`` checks
    that.

    Parameters
    ----------
    artifacts
        Mapping of artifact name to decoded JSON.

    Returns
    -------
    list of str
        Numbered markdown entries.
    """
    entries: list[str] = []
    bench = artifacts["bench"]

    if bench:
        for row in bench["ablations"]:
            if row.get("verdict") == "NULL":
                entries.append(
                    f"**{row['ablation']} / {row['variant']}: NULL.** "
                    f"Median {ms(row['median_ms'])} ms against a control, Δ "
                    f"{ms(row['delta_ms'])} ms with a 95% CI of "
                    f"[{row['ci_low']:+.1f}, {row['ci_high']:+.1f}] ms. The interval contains "
                    f"zero, so the verdict is NULL. Hypothesis stated before measuring: "
                    f"*{row['hypothesis']}*"
                )
        for row in bench["ablations"]:
            if row.get("verdict") == "REGRESSION":
                entries.append(
                    f"**{row['ablation']} / {row['variant']}: REGRESSION.** Δ "
                    f"{ms(row['delta_ms'])} ms, 95% CI "
                    f"[{row['ci_low']:+.1f}, {row['ci_high']:+.1f}] ms. The variant is measurably "
                    f"*worse*. Hypothesis before measuring: *{row['hypothesis']}*"
                )
        if bench.get("skipped_cells"):
            entries.append(
                f"**{len(bench['skipped_cells'])} benchmark cell(s) could not be measured and are "
                "published EMPTY rather than estimated.** The reasons are listed under Table 2. "
                "Each empty cell retains its stated reason."
            )

    entries.append(
        "**DuckDB 1.5.5's profiler does not report comparable scan bytes for the Parquet "
        "reader.** For the Parquet backends the detailed profile reports a near-zero figure. That "
        "is a gap in the instrumentation, not a measurement of pruning, and it means the "
        "cross-backend bytes comparison this benchmark was designed around is **not available** "
        "at this DuckDB version. `os.path.getsize` measures a different quantity and is not "
        "substituted into the column."
    )
    entries.append(
        "**A row-wise composite dbt key was replaced with one scalar key.** "
        "`incremental_strategy='delete+insert'` with "
        "`unique_key=['service','year','month']` makes dbt-duckdb emit a row-wise tuple `IN` "
        "against the incoming batch. Replacing it with one pre-computed VARCHAR `partition_key` "
        "turns the same DELETE into a single-column mark join. Same grain, same semantics."
    )
    if bench:
        published_backends = {cell["backend"] for cell in bench["cells"]}
        published_queries = {cell["query"] for cell in bench["cells"]}
        entries.append(
            f"**The published sweep contains {len(published_backends)} backends x "
            f"{len(published_queries)} queries; `remote_httpfs` is absent.** The harness supports "
            "that backend, but it was not run in the published sweep. No remote latency result is "
            "inferred or estimated."
        )
    entries.append(
        "**The configured `full` scope has NOT been executed.** The scope exists in "
        "`cfg/scope_full.yaml` and is a flag away. No full-scope number is reported."
    )
    return [f"{index}. {text}" for index, text in enumerate(entries, start=1)]


def main(args: argparse.Namespace) -> int:
    """Render every published document from the report artifacts.

    Parameters
    ----------
    args
        Parsed CLI arguments.

    Returns
    -------
    int
        Process exit code.
    """
    if args.render_only:
        reports_dir = get_settings().reports_dir
    else:
        reports_dir = build_context(args).reports_dir

    artifacts: dict[str, Any] = {
        "scale": load(reports_dir, "scale.json"),
        "lake": load(reports_dir, "lake_size.json"),
        "silver": load(reports_dir, "silver_build.json"),
        "marts": load(reports_dir, "marts_build.json"),
        "dq": load(reports_dir, "dq_summary.json"),
        "bench": load(reports_dir, "benchmarks/summary.json"),
        "incr": load(reports_dir, "incrementality.json"),
        "findings": load(reports_dir, "findings.json"),
        "ancient": load(reports_dir, "ancient_timestamps_yellow_2025.json"),
    }
    if artifacts["incr"] is not None:
        validate_incrementality_artifact(artifacts["incr"])
    if artifacts["bench"] is not None:
        validate_summary_raw_trials(artifacts["bench"], repo_root=REPO_ROOT)
    present = [name for name, value in artifacts.items() if value is not None]
    missing = [name for name, value in artifacts.items() if value is None]

    if args.dry_run:
        print(f"[dry-run] artifacts present: {', '.join(present) or 'none'}")
        print(
            f"[dry-run] artifacts missing (render as empty cells): {', '.join(missing) or 'none'}"
        )
        return 0

    results = render_results(artifacts)
    results_path = path_from_reports_directory(reports_dir, RESULTS_DOCUMENT_PATH)
    results_path.parent.mkdir(parents=True, exist_ok=True)
    results_path.write_text(results, encoding="utf-8")

    publishing = reports_dir.resolve() == REPORTS.resolve()
    if publishing:
        readme = REPO_ROOT / README_DOCUMENT_PATH
        changed = inject(readme, render_readme_block(artifacts))
        print(f"README.md generated block {'updated' if changed else 'unchanged'}")
    else:
        generated_readme = reports_dir / "README.generated.md"
        generated_readme.write_text(render_readme_block(artifacts), encoding="utf-8")
        print(
            f"README.md left unchanged because REPORTS_PATH is {reports_dir}; "
            f"generated block written to {generated_readme}"
        )

    print(f"{results_path} written ({len(results):,} bytes)")
    print(f"artifacts used: {', '.join(present)}")
    if missing:
        print(f"artifacts missing, rendered as empty cells: {', '.join(missing)}")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    add_common_args(parser)
    parser.add_argument(
        "--render-only",
        action="store_true",
        help="re-render from existing artifacts without resolving a scope (used by CI)",
    )
    raise SystemExit(main(parser.parse_args()))
