#!/usr/bin/env python
"""Regenerate every figure the README and reports reference. Never hand-exported.

Each figure is rendered from a ``reports/*.json`` artifact, so a figure cannot show
a number that no make target produced. ``rm -rf reports/figures && make figures``
restores all of them.

Usage
-----
::

    make figures
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import matplotlib

matplotlib.use("Agg")  # headless: no display, no interactive backend
import matplotlib.pyplot as plt

from ingestion.config import get_settings

INK = "#1b1b1b"
MUTED = "#8a8a8a"
ACCENT = "#2f6f9f"
WARN = "#b3541e"


def load(reports: Path, name: str) -> dict[str, Any] | None:
    """Load a report artifact, or None if the stage has not run."""
    path = reports / name
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def style(ax: Any, title: str, xlabel: str, ylabel: str) -> None:
    """Apply one consistent look to every axis."""
    ax.set_title(title, fontsize=11, color=INK, loc="left", pad=12)
    ax.set_xlabel(xlabel, fontsize=9, color=MUTED)
    ax.set_ylabel(ylabel, fontsize=9, color=MUTED)
    ax.tick_params(labelsize=8, colors=MUTED)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(MUTED)
    ax.grid(axis="y", color="#e8e8e8", linewidth=0.8)
    ax.set_axisbelow(True)


def figure_dq(reports: Path, out: Path) -> Path | None:
    """Fail rate per DQ rule, log scale because the rates span five orders."""
    dq = load(reports, "dq_summary.json")
    if not dq or not dq["scorecard"]:
        return None
    rows = [r for r in dq["scorecard"] if float(r["fail_rate"]) > 0]
    rows.sort(key=lambda r: float(r["fail_rate"]))
    if not rows:
        return None
    fig, ax = plt.subplots(figsize=(9, 0.42 * len(rows) + 2), dpi=160)
    labels = [r["rule_id"] for r in rows]
    values = [float(r["fail_rate"]) * 100 for r in rows]
    highest = rows[-1]["rule_id"]
    colours = [WARN if str(r["severity"]) == "error" else ACCENT for r in rows]
    ax.barh(labels, values, color=colours, height=0.6)
    ax.set_xscale("log")
    for index, value in enumerate(values):
        rendered = f"{value:.6f}%" if value < 0.001 else f"{value:.4f}%"
        ax.text(value * 1.15, index, rendered, va="center", fontsize=8, color=INK)
    style(
        ax,
        f"{highest} has the highest observed fail rate",
        "fail rate (%, log scale)",
        "",
    )
    ax.grid(axis="x", color="#e8e8e8", linewidth=0.8)
    ax.set_xlim(left=min(values) * 0.5, right=max(values) * 4)
    fig.text(
        0.01,
        0.01,
        f"Census of SCOPE={dq['run_meta']['scope']}; zero-failure rules are omitted. "
        "Orange = ERROR and blue = WARN. What this does not support: between-month "
        "uncertainty was not measured because only the built scope was evaluated.",
        fontsize=7,
        color=MUTED,
    )
    fig.tight_layout(rect=(0, 0.05, 1, 1))
    path = out / "dq_fail_rates.png"
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return path


def figure_threads(reports: Path, out: Path) -> Path | None:
    """Ablation A6: delta from one thread with bootstrap CI error bars."""
    bench = load(reports, "benchmarks/summary.json")
    if not bench:
        return None
    rows = [r for r in bench["ablations"] if r["ablation"] == "a6_threads"]
    if not rows:
        return None
    rows.sort(key=lambda r: int(r["threads"] or 1))
    threads = [int(r["threads"] or 1) for r in rows]
    control = next(row for row in rows if row["is_control"])
    control_median = float(control["median_ms"])
    fig, ax = plt.subplots(figsize=(7, 4), dpi=160)
    ax.axhline(0.0, color=MUTED, linewidth=1.0, linestyle=":")
    ax.scatter([threads[0]], [0.0], color=ACCENT, zorder=3, label="one-thread control")
    variant_rows = [row for row in rows if not row["is_control"]]
    variant_threads = [int(row["threads"]) for row in variant_rows]
    variant_deltas = [float(row["delta_ms"]) for row in variant_rows]
    lower = [float(row["delta_ms"]) - float(row["ci_low"]) for row in variant_rows]
    upper = [float(row["ci_high"]) - float(row["delta_ms"]) for row in variant_rows]
    ax.errorbar(
        variant_threads,
        variant_deltas,
        yerr=[lower, upper],
        marker="o",
        color=ACCENT,
        linewidth=1.4,
        capsize=4,
        label="median delta with bootstrap CI",
    )
    ax.set_xticks(threads)
    ax.legend(fontsize=8, frameon=False)
    verdicts = {str(row["verdict"]) for row in variant_rows}
    finding = (
        "Every tested thread increase beat the one-thread control"
        if verdicts == {"WIN"}
        else "Thread-count changes produced mixed measured outcomes"
    )
    style(
        ax,
        finding,
        "DuckDB threads",
        "median wall-time delta vs one thread (ms)",
    )
    fig.text(
        0.01,
        0.01,
        f"Intervals are bootstrap CIs for each latency delta against the measured "
        f"one-thread median of {control_median:.3f} ms. What this does not support: "
        "a hardware-general scaling claim; this is one host and one query.",
        fontsize=7,
        color=MUTED,
    )
    fig.tight_layout(rect=(0, 0.07, 1, 1))
    path = out / "a6_thread_scaling.png"
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return path


def figure_verdicts(reports: Path, out: Path) -> Path | None:
    """Plot the verdict distribution: the honesty check, as a chart."""
    bench = load(reports, "benchmarks/summary.json")
    if not bench or not bench.get("verdict_counts"):
        return None
    counts = bench["verdict_counts"]
    order = ["WIN", "NULL", "REGRESSION"]
    colours = {"WIN": ACCENT, "NULL": MUTED, "REGRESSION": WARN}
    fig, ax = plt.subplots(figsize=(6, 3.2), dpi=160)
    plotted = [int(counts.get(value, 0)) for value in order]
    ax.bar(order, plotted, color=[colours[v] for v in order], width=0.55)
    for index, _name in enumerate(order):
        ax.text(
            index,
            plotted[index] + 0.08,
            str(plotted[index]),
            ha="center",
            fontsize=10,
            color=INK,
        )
    comparisons = sum(plotted)
    families = len({row["ablation"] for row in bench["ablations"]})
    style(
        ax,
        f"Measured comparisons produced {plotted[0]} wins, {plotted[2]} regressions, "
        f"and {plotted[1]} nulls",
        "",
        "variant comparisons",
    )
    fig.text(
        0.01,
        0.01,
        f"{comparisons} variant comparisons across {families} ablation families. "
        "What this does not support: that every tuning helps, or a multiplicity-adjusted "
        "claim across the full comparison set.",
        fontsize=7,
        color=MUTED,
    )
    fig.tight_layout(rect=(0, 0.09, 1, 1))
    path = out / "ablation_verdicts.png"
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return path


def main() -> int:
    """Regenerate every figure.

    Returns
    -------
    int
        0 only when every required figure is written; 1 when any required
        artifact or plottable series is missing.
    """
    settings = get_settings()
    reports = settings.reports_dir
    out = reports / "figures"
    out.mkdir(parents=True, exist_ok=True)

    builders = (
        ("DQ fail rates", figure_dq),
        ("A6 thread scaling", figure_threads),
        ("ablation verdicts", figure_verdicts),
    )
    written = 0
    missing: list[str] = []
    for label, builder in builders:
        path = builder(reports, out)
        if path is None:
            print(f"skip  {label}: the artifact it renders from has not been produced yet")
            missing.append(label)
            continue
        print(f"wrote {path.relative_to(reports.parent)} ({path.stat().st_size // 1024} KB)")
        written += 1
    print(f"\n{written} figure(s) regenerated from report artifacts. None was hand-exported.")
    if missing:
        print("missing required figures: " + ", ".join(missing))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
