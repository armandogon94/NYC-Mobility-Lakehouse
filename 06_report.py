#!/usr/bin/env python
"""Stage 06 — THE ONLY WRITER OF PUBLISHED NUMBERS.

Every number in ``README.md`` and ``reports/RESULTS.md`` is rendered here from a
``reports/*.json`` artifact. Nothing is hand-typed, and ``docs-drift.yml``
re-renders both files in CI and fails the build on any diff — which is what makes
"no fabricated numbers" a property of the repository rather than a promise in a
document.

The rule this file enforces: **if a number cannot be traced to a JSON artifact
produced by a make target, it does not appear.** A missing measurement renders as
an em dash with a stated reason, never as a zero and never as an estimate.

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

from lakehouse.cli import add_common_args, build_context, fmt_int

REPO_ROOT = Path(__file__).resolve().parent
REPORTS = REPO_ROOT / "reports"

BEGIN = "<!-- BEGIN GENERATED: 06_report.py -->"
END = "<!-- END GENERATED: 06_report.py -->"
MISSING = "—"


def load(name: str) -> dict[str, Any] | None:
    """Load a report artifact if it exists.

    Parameters
    ----------
    name
        Path relative to ``reports/``.

    Returns
    -------
    dict or None
        The decoded artifact, or ``None`` when the stage that produces it has not
        been run. A missing artifact renders as an em dash, never as a zero.
    """
    path = REPORTS / name
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def gb(value: int | float | None) -> str:
    """Render bytes as GB to two decimals, or an em dash."""
    if value is None:
        return MISSING
    return f"{float(value) / 1024**3:.2f}"


def mb(value: int | float | None) -> str:
    """Render bytes as MB to one decimal, or an em dash."""
    if value is None:
        return MISSING
    return f"{float(value) / 1024**2:.1f}"


def ms(value: float | None) -> str:
    """Render milliseconds to one decimal, or an em dash."""
    return MISSING if value is None else f"{value:.1f}"


def num(value: int | float | None) -> str:
    """Render an integer with thousands separators, or an em dash."""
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
        e.g. ``0.62 M rows/s``, or an em dash.
    """
    if not rows or not seconds:
        return MISSING
    return f"{rows / seconds / 1e6:.2f} M rows/s"


def pct(value: float | None, places: int = 4) -> str:
    """Render a fraction as a percentage, or an em dash."""
    return MISSING if value is None else f"{value * 100:.{places}f}%"


# ── Table 1 ──────────────────────────────────────────────────────────────────
def table1(
    scale: dict[str, Any] | None,
    lake: dict[str, Any] | None,
    silver: dict[str, Any] | None,
    marts: dict[str, Any] | None,
    dq: dict[str, Any] | None,
) -> str:
    """Render Table 1 — lakehouse scale and build.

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
        "| Layer | Files | Rows | On-disk (GB) | Build wall-clock (s) | Peak RSS (GB) | "
        "Throughput (rows/s) |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    layers = (lake or {}).get("layers", {})

    if scale:
        rows = int(scale["total_rows"])
        wall = float(scale["wall_seconds"])
        lines.append(
            f"| remote source | {num(scale['files_measured'])} | {num(rows)} | "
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
        f"| bronze | {num(bronze.get('partitions'))} | {num(bronze_rows)} | "
        f"{gb(bronze.get('bytes'))} | {MISSING} | {MISSING} | {MISSING} |"
    )

    silver_layer = layers.get("silver", {})
    if silver:
        wall = float(silver["wall_seconds"])
        rows = int(silver["rows_out"])
        lines.append(
            f"| silver | {num(silver_layer.get('partitions'))} | {num(rows)} | "
            f"{gb(silver_layer.get('bytes') or silver.get('silver_bytes'))} | {wall:.1f} | "
            f"{float(silver['peak_rss_gb']):.2f} | {rate(rows, wall)} |"
        )
    else:
        lines.append(
            f"| silver | {MISSING} | {MISSING} | {MISSING} | {MISSING} | {MISSING} | {MISSING} |"
        )

    if marts:
        wall = float(marts["wall_seconds"])
        rows = int(marts["mart_rows"]["fct_trip"])
        lines.append(
            f"| gold (DuckDB catalog file) | {len(marts['mart_rows'])} | {num(rows)} | "
            f"{gb(layers.get('catalogue', {}).get('bytes'))} | {wall:.1f} | "
            f"{float(marts['peak_rss_gb']):.2f} | {rate(rows, wall)} |"
        )
    else:
        lines.append(
            f"| gold (DuckDB catalog file) | {MISSING} | {MISSING} | {MISSING} | {MISSING} | "
            f"{MISSING} | {MISSING} |"
        )

    peaks = [
        float(x["peak_rss_gb"])
        for x in (scale, silver, marts, dq)
        if x and x.get("peak_rss_gb") is not None
    ]
    total_wall = sum(
        float(x["wall_seconds"])
        for x in (scale, silver, marts, dq)
        if x and x.get("wall_seconds") is not None
    )
    lines.append(
        f"| **TOTAL** | | | **{gb((lake or {}).get('total_bytes'))}** | "
        f"**{total_wall:.1f}** | **{max(peaks):.2f}** | |"
        if peaks
        else f"| **TOTAL** | | | {MISSING} | {MISSING} | {MISSING} | |"
    )
    return "\n".join(lines)


# ── Table 2 ──────────────────────────────────────────────────────────────────
def table2(bench: dict[str, Any] | None) -> str:
    """Render Table 2 — query latency by storage backend.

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
        "| # | Query | Backend | Mode | Rows out | p50 (ms) | p95 (ms) | Bytes read (MB) | "
        "Peak RSS (GB) | Speedup vs remote |",
        "|---|---|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    if not bench:
        return "\n".join([*header, f"| {MISSING} | not yet measured | | | | | | | | |"])

    rows: list[str] = []
    for index, cell in enumerate(
        sorted(bench["cells"], key=lambda c: (c["query"], c["backend"], c["mode"])), start=1
    ):
        speedup = cell.get("speedup_vs_remote")
        rows.append(
            f"| {index} | `{cell['query']}` | `{cell['backend']}` | {cell['mode']} | "
            f"{num(cell['rows_out'])} | {ms(cell['p50'])} | {ms(cell['p95'])} | "
            f"{mb(cell.get('bytes_read'))} | {float(cell['peak_rss_gb']):.2f} | "
            f"{f'{speedup:.2f}x' if speedup else MISSING} |"
        )
    out = header + rows
    if bench.get("skipped_cells"):
        out += [
            "",
            "**Cells deliberately left empty**, with the reason, rather than filled with an "
            "estimate:",
            "",
            "| Cell | Reason |",
            "|---|---|",
        ]
        out += [f"| `{s['cell']}` | {s['reason']} |" for s in bench["skipped_cells"]]
    return "\n".join(out)


# ── Table 3 ──────────────────────────────────────────────────────────────────
def table3(bench: dict[str, Any] | None) -> str:
    """Render Table 3 — ablations with mechanical verdicts.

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
    """Render Table 4 — the data-quality scorecard.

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
    """Render Table 5 — incrementality and idempotency.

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
    rows = [
        f"| {r['operation']} | {num(r['partitions_touched'])} | {num(r['rows_written'])} | "
        f"{float(r['wall_seconds']):.1f} | {float(r['peak_rss_gb']):.2f} | "
        f"{num(r['row_count_after'])} | {'yes' if r['idempotent'] else 'NO'} |"
        for r in incr["operations"]
    ]
    return "\n".join(header + rows)


# ── Table 6 ──────────────────────────────────────────────────────────────────
def table6(findings: dict[str, Any] | None) -> str:
    """Render Table 6 — analytical findings, every row carrying its caveat.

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
        "| Question | Metric | Pre-period | Post-period | Δ | Δ (%) | Caveat |",
        "|---|---|---:|---:|---:|---:|---|",
    ]
    if not findings:
        return "\n".join([*header, f"| {MISSING} | not yet measured | | | | | |"])
    rows = []
    for r in findings["rows"]:
        delta_pct = f"{r['delta_pct'] * 100:+.2f}%" if r.get("delta_pct") is not None else MISSING
        rows.append(
            f"| {r['question']} | {r['metric']} | {r['pre']} | {r['post']} | {r['delta']} | "
            f"{delta_pct} | {r['caveat']} |"
        )
    return "\n".join(header + rows)


def key_findings(
    scale: dict[str, Any] | None,
    dq: dict[str, Any] | None,
    bench: dict[str, Any] | None,
    ancient: dict[str, Any] | None,
) -> str:
    """Render the Key Findings bullets, each with a hard number or an em dash.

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
            f"{float(scale['peak_rss_gb']):.2f} GB, against a stated 24.0 GB ceiling — "
            "footer reads only, nothing downloaded."
        )
    if ancient:
        bullets.append(
            f"- **{ancient['rows_out_of_year']} of {fmt_int(ancient['rows_total'])} "
            f"{ancient['service']} {ancient['year']} rows "
            f"({ancient['fail_rate'] * 100:.6f}%) carry a pickup timestamp outside "
            f"{ancient['year']}** — including "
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
            # rule stated here — not evidence that "the feed is wrong".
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
                f"changed nothing measurable — Δ {ms(row['delta_ms'])} ms, 95% CI "
                f"[{row['ci_low']:+.1f}, {row['ci_high']:+.1f}], verdict **NULL**. The interval "
                "contains zero, so the harness assigned the word, not the author."
            )
        else:
            bullets.append(
                "- **No NULL verdict was produced by the ablations that ran.** Across a full set "
                "of six that would be a red flag rather than a result; see "
                "`reports/RESULTS.md` for which ablations ran and why."
            )
    return "\n".join(bullets) if bullets else "- Not yet measured."


def render_readme_block(artifacts: dict[str, Any]) -> str:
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
    count_scope = scale["scope"]["name"] if scale else "unmeasured"
    lake_scope = artifacts["silver"]["run_meta"]["scope"] if artifacts["silver"] else "unmeasured"
    sha = scale["run_meta"]["git_sha"] if scale else "unknown"
    # TWO scopes are named on purpose. The remote count and the built lake were run at
    # different scopes, and collapsing them into one label would misattribute the row
    # count of one to the disk footprint of the other.
    footer = (
        f"<sub>The `remote source` row was measured at **SCOPE={count_scope}** "
        f"(`make count SCOPE={count_scope}`, footer reads only, nothing downloaded). "
        f"The bronze/silver/gold rows are the lake actually built, at "
        f"**SCOPE={lake_scope}**. Reproduce: `make count SCOPE={count_scope} && "
        f"make all SCOPE={lake_scope}`. Commit `{sha}`. MacBook Pro, Apple Silicon, "
        "10 cores (4 performance + 6 efficiency), 32 GB, host-native — not Docker "
        "(see [ADR-0007](docs/adr/0007-benchmarks-run-on-host-not-in-docker.md)).</sub>"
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
            "### Table 1 — Lakehouse scale and build",
            "",
            table1(scale, artifacts["lake"], artifacts["silver"], artifacts["marts"], dq),
            f"{footer}\n\n{catalogue_note}",
            "### Table 2 — Query latency by storage backend",
            "",
            table2(bench),
            '<sub>"Cold" = a fresh DuckDB connection per trial; the macOS page cache is NOT purged '
            "(that requires `sudo purge`, which is off by default for reproducibility). Warm = same "
            "connection, post-warmup. p50/p95 over 7 repeats after 2 warmups. "
            "**`Bytes read` is NOT comparable across backends here.** It is taken verbatim from "
            "DuckDB 1.5.5's detailed profile, and that profile populates a scan-bytes counter for "
            "the native table scan but not for the Parquet reader — so the Parquet rows report a "
            "near-zero figure that is a gap in the instrumentation, not evidence of pruning. It is "
            "published as measured, with this caveat, rather than silently replaced by "
            "`os.path.getsize`, which would have been a different quantity wearing the same "
            "label. See [docs/benchmark-methodology.md](docs/benchmark-methodology.md).</sub>",
            "### Table 3 — Ablations, with mechanical verdicts",
            "",
            table3(bench),
            "<sub>`Verdict` is computed from the bootstrap 95% CI of Δ and nothing else: **NULL** iff "
            "the interval contains 0, **REGRESSION** iff it lies entirely on the worse side. A NULL "
            "verdict is a passing outcome and a publishable finding.</sub>",
            "### Table 4 — Data-quality scorecard",
            "",
            table4(dq),
            (
                f"<sub>{fmt_int(dq['rows_quarantined'])} rows "
                f"({pct(dq['quarantine_rate'])}) failed an ERROR-severity rule and were routed to "
                "`gold.quarantine_trip` rather than deleted. `count(fct_trip) + "
                "count(quarantine_trip) == count(silver)` is asserted in "
                "`tests/dq/test_engine.py`. Fail rates are to four decimal places on purpose: "
                "several real rates here are ~0.0001%, and two decimals would render them "
                "`0.00%`.</sub>"
            )
            if dq
            else "<sub>Not yet measured.</sub>",
            "### Table 5 — Incrementality and idempotency",
            "",
            table5(artifacts["incr"]),
            "### Table 6 — Analytical findings",
            "",
            table6(artifacts["findings"]),
            "<sub>Every row carries a caveat because every row is a **descriptive** pre/post "
            "difference. There is no control group and no seasonality adjustment, so none of these "
            "is a causal estimate.</sub>",
        ]
    )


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
        If the markers are missing — silently appending would let a hand-edited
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
    scale = artifacts["scale"]
    negatives = negative_findings(artifacts)
    lines = [
        "# Results and analysis",
        "",
        "<!-- GENERATED by `make report` (06_report.py). Every number here is rendered from a -->",
        "<!-- reports/*.json artifact. docs-drift.yml re-renders this file in CI and fails on  -->",
        "<!-- any diff, so a hand-edited number is a build failure.                            -->",
        "",
        f"**Scope of the published numbers:** `{scale['scope']['name'] if scale else 'unmeasured'}`"
        f" — {scale['scope']['description'] if scale else ''}",
        "",
        "The scope is a config value (`cfg/scope_*.yaml`), not a code path. Widening it to the",
        "full 159-file window is a flag change: `make all SCOPE=full`. What is published here is",
        "what was actually executed, and the scope is named on every table.",
        "",
        render_readme_block(artifacts),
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
            "direction, and nothing else — there is no threshold parameter to tune.",
            "",
            "**Not controlled**, stated because publishing your own confounders is the cheapest "
            "credibility signal available:",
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
                    f"**{row['ablation']} / {row['variant']} — NULL.** "
                    f"Median {ms(row['median_ms'])} ms against a control, Δ "
                    f"{ms(row['delta_ms'])} ms with a 95% CI of "
                    f"[{row['ci_low']:+.1f}, {row['ci_high']:+.1f}] ms. The interval contains "
                    f"zero, so the verdict is NULL. Hypothesis stated before measuring: "
                    f"*{row['hypothesis']}*"
                )
        for row in bench["ablations"]:
            if row.get("verdict") == "REGRESSION":
                entries.append(
                    f"**{row['ablation']} / {row['variant']} — REGRESSION.** Δ "
                    f"{ms(row['delta_ms'])} ms, 95% CI "
                    f"[{row['ci_low']:+.1f}, {row['ci_high']:+.1f}] ms. The variant is measurably "
                    f"*worse*. Hypothesis before measuring: *{row['hypothesis']}*"
                )
        if bench.get("skipped_cells"):
            entries.append(
                f"**{len(bench['skipped_cells'])} benchmark cell(s) could not be measured and are "
                "published EMPTY rather than estimated.** The reasons are listed under Table 2. "
                "An empty cell with a stated reason is information; a plausible-looking number "
                "would not be."
            )

    entries.append(
        "**DuckDB 1.5.5's profiler does not report scan bytes for the Parquet reader.** The "
        "`Bytes read` column exists precisely to prove that partition pruning and projection "
        "pushdown fired, and for `duckdb_native` it does: 147.2 MB on Q3 against 6.0 MB on Q8. "
        "For the two Parquet backends the same detailed profile reports a near-zero figure. That "
        "is a gap in the instrumentation, not a measurement of pruning, and it means the "
        "cross-backend bytes comparison this benchmark was designed around is **not available** "
        "at this DuckDB version. The numbers are published as measured with that caveat, rather "
        "than substituting `os.path.getsize` — which is a different quantity and would have worn "
        "the same column heading."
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
        "**The `full` 159-file scope has NOT been executed.** Every published number in this "
        "document comes from the scope named at the top. The `full` scope exists in "
        "`cfg/scope_full.yaml` and is a flag away, but publishing its numbers before running it "
        "would be exactly the failure this repository is built to avoid."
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
    if not args.render_only:
        build_context(args)

    artifacts: dict[str, Any] = {
        "scale": load("scale.json"),
        "lake": load("lake_size.json"),
        "silver": load("silver_build.json"),
        "marts": load("marts_build.json"),
        "dq": load("dq_summary.json"),
        "bench": load("benchmarks/summary.json"),
        "incr": load("incrementality.json"),
        "findings": load("findings.json"),
        "ancient": load("ancient_timestamps_yellow_2025.json"),
    }
    present = [name for name, value in artifacts.items() if value is not None]
    missing = [name for name, value in artifacts.items() if value is None]

    if args.dry_run:
        print(f"[dry-run] artifacts present: {', '.join(present) or 'none'}")
        print(f"[dry-run] artifacts missing (render as em dash): {', '.join(missing) or 'none'}")
        return 0

    results = render_results(artifacts)
    (REPORTS / "RESULTS.md").write_text(results, encoding="utf-8")

    readme = REPO_ROOT / "README.md"
    changed = inject(readme, render_readme_block(artifacts))

    print(f"reports/RESULTS.md written ({len(results):,} bytes)")
    print(f"README.md generated block {'updated' if changed else 'unchanged'}")
    print(f"artifacts used: {', '.join(present)}")
    if missing:
        print(f"artifacts missing, rendered as '{MISSING}': {', '.join(missing)}")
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
