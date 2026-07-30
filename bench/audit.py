"""Audit the raw observations behind a published benchmark summary."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from bench.stats import bootstrap_delta_ci, relative_delta, summarise, verdict


def raw_trials_metadata(path: Path) -> tuple[str, int]:
    """Return the SHA-256 digest and non-empty JSONL line count.

    Parameters
    ----------
    path
        Raw trial JSONL file.

    Returns
    -------
    tuple of (str, int)
        Hexadecimal SHA-256 and the number of non-empty lines.
    """
    content = path.read_bytes()
    digest = hashlib.sha256(content).hexdigest()
    line_count = sum(1 for line in content.splitlines() if line.strip())
    return digest, line_count


def validate_summary_raw_trials(summary: dict[str, Any], *, repo_root: Path) -> None:
    """Reject a benchmark summary whose raw observations are absent or changed.

    Parameters
    ----------
    summary
        Decoded ``reports/benchmarks/summary.json``.
    repo_root
        Repository root used to resolve the recorded relative path.

    Raises
    ------
    ValueError
        If metadata is missing, the path escapes the repository, the file is
        missing, or its digest/line count differs from the summary.
    """
    relative = summary.get("raw_trials")
    expected_sha = summary.get("raw_trials_sha256")
    expected_lines = summary.get("raw_trials_line_count")
    if not isinstance(relative, str) or not relative:
        raise ValueError("benchmark summary is missing raw_trials")
    if not isinstance(expected_sha, str) or len(expected_sha) != 64:
        raise ValueError("benchmark summary is missing a valid raw_trials_sha256")
    if not isinstance(expected_lines, int) or expected_lines < 1:
        raise ValueError("benchmark summary is missing a positive raw_trials_line_count")

    root = repo_root.resolve()
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"raw_trials path escapes the repository: {relative}")
    if not path.is_file():
        raise ValueError(f"raw_trials file is missing: {relative}")

    actual_sha, actual_lines = raw_trials_metadata(path)
    if actual_sha != expected_sha:
        raise ValueError(
            f"raw_trials sha256 mismatch for {relative}: "
            f"summary={expected_sha}, actual={actual_sha}"
        )
    if actual_lines != expected_lines:
        raise ValueError(
            f"raw_trials line-count mismatch for {relative}: "
            f"summary={expected_lines}, actual={actual_lines}"
        )

    trials = [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    _validate_trial_identity(summary, trials)
    _validate_cells(summary, trials)
    _validate_ablations(summary, trials)


def _expect_equal(label: str, actual: Any, expected: Any) -> None:
    """Raise with field context when a raw-backed aggregate differs."""
    if actual != expected:
        raise ValueError(f"{label} differs from raw trials: summary={actual!r}, raw={expected!r}")


def _validate_trial_identity(summary: dict[str, Any], trials: list[dict[str, Any]]) -> None:
    """Require one host run matching the summary provenance."""
    run_ids = {trial.get("run_id") for trial in trials}
    _expect_equal("trial run ids", run_ids, {summary.get("trials_run_id")})
    environments = {trial.get("environment") for trial in trials}
    _expect_equal("trial environments", environments, {"host"})


def _validate_cells(summary: dict[str, Any], trials: list[dict[str, Any]]) -> None:
    """Recompute every ordinary benchmark cell from raw observations."""
    protocol = summary["protocol"]
    resamples = int(protocol["bootstrap_resamples"])
    level = float(protocol["ci_level"])
    seed = int(protocol["seed"])
    ordinary = [trial for trial in trials if not trial.get("extra")]
    grouped: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for trial in ordinary:
        key = (str(trial["query"]), str(trial["backend"]), str(trial["mode"]))
        grouped.setdefault(key, []).append(trial)

    summary_cells = {
        (str(cell["query"]), str(cell["backend"]), str(cell["mode"])): cell
        for cell in summary.get("cells", [])
    }
    _expect_equal("benchmark cell keys", set(summary_cells), set(grouped))
    for key, raw_rows in grouped.items():
        cell = summary_cells[key]
        walls = [float(row["wall_ms"]) for row in raw_rows]
        computed = summarise(walls, level=level, resamples=resamples, seed=seed)
        for field in ("n", "p50", "p95", "min", "max", "ci_low", "ci_high"):
            _expect_equal(f"{key} {field}", cell.get(field), computed.get(field))
        for field in ("rows_out", "bytes_read", "environment"):
            values = {row.get(field) for row in raw_rows}
            if len(values) != 1:
                raise ValueError(f"{key} raw {field} values disagree: {values}")
            _expect_equal(f"{key} {field}", cell.get(field), next(iter(values)))
        peak = round(max(float(row["process_peak_rss_gb_cumulative"]) for row in raw_rows), 4)
        _expect_equal(
            f"{key} process_peak_rss_gb_cumulative",
            cell.get("process_peak_rss_gb_cumulative"),
            peak,
        )
        if "result_digest" in cell:
            digests = {row.get("result_digest") for row in raw_rows}
            _expect_equal(f"{key} result digests", digests, {cell["result_digest"]})

    for key, cell in summary_cells.items():
        baseline = summary_cells.get((key[0], "remote_httpfs", key[2]))
        expected_speedup = (
            float(baseline["p50"]) / float(cell["p50"])
            if baseline and baseline.get("p50") and cell.get("p50")
            else None
        )
        _expect_equal(f"{key} speedup_vs_remote", cell.get("speedup_vs_remote"), expected_speedup)


def _validate_ablations(summary: dict[str, Any], trials: list[dict[str, Any]]) -> None:
    """Recompute every ablation median, interval, delta, and verdict."""
    protocol = summary["protocol"]
    resamples = int(protocol["bootstrap_resamples"])
    level = float(protocol["ci_level"])
    seed = int(protocol["seed"])
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for trial in trials:
        extra = trial.get("extra") or {}
        if extra.get("ablation") and extra.get("variant"):
            key = (str(extra["ablation"]), str(extra["variant"]))
            grouped.setdefault(key, []).append(trial)

    summary_rows = {
        (str(row["ablation"]), str(row["variant"])): row for row in summary.get("ablations", [])
    }
    _expect_equal("ablation variant keys", set(summary_rows), set(grouped))
    by_ablation: dict[str, list[dict[str, Any]]] = {}
    for row in summary_rows.values():
        by_ablation.setdefault(str(row["ablation"]), []).append(row)

    computed_verdicts: list[str] = []
    for ablation_id, rows in by_ablation.items():
        controls = [row for row in rows if row.get("is_control")]
        if len(controls) != 1:
            raise ValueError(f"{ablation_id} must have exactly one control")
        control = controls[0]
        control_walls = [
            float(trial["wall_ms"]) for trial in grouped[(ablation_id, str(control["variant"]))]
        ]
        control_p50 = summarise(control_walls, level=level, resamples=resamples, seed=seed)["p50"]

        for row in rows:
            key = (ablation_id, str(row["variant"]))
            raw_rows = grouped[key]
            walls = [float(trial["wall_ms"]) for trial in raw_rows]
            median_ms = summarise(walls, level=level, resamples=resamples, seed=seed)["p50"]
            _expect_equal(f"{key} median_ms", row.get("median_ms"), median_ms)
            bytes_read = {trial.get("bytes_read") for trial in raw_rows}
            if len(bytes_read) != 1:
                raise ValueError(f"{key} raw bytes_read values disagree: {bytes_read}")
            _expect_equal(f"{key} bytes_read", row.get("bytes_read"), next(iter(bytes_read)))
            if "result_digest" in row:
                digests = {trial.get("result_digest") for trial in raw_rows}
                _expect_equal(f"{key} result digests", digests, {row["result_digest"]})

            if row.get("is_control"):
                for field in ("delta_ms", "delta_pct", "ci_low", "ci_high", "verdict"):
                    _expect_equal(f"{key} {field}", row.get(field), None)
                continue

            interval = bootstrap_delta_ci(
                control_walls,
                walls,
                level=level,
                resamples=resamples,
                seed=seed,
            )
            expected_verdict = str(verdict(interval, lower_is_better=True))
            expected_delta_pct = (
                relative_delta(float(control_p50), float(median_ms))
                if control_p50 and median_ms
                else None
            )
            _expect_equal(f"{key} delta_ms", row.get("delta_ms"), interval.point)
            _expect_equal(f"{key} delta_pct", row.get("delta_pct"), expected_delta_pct)
            _expect_equal(f"{key} ci_low", row.get("ci_low"), interval.low)
            _expect_equal(f"{key} ci_high", row.get("ci_high"), interval.high)
            _expect_equal(f"{key} verdict", row.get("verdict"), expected_verdict)
            computed_verdicts.append(expected_verdict)

    counts = {value: computed_verdicts.count(value) for value in sorted(set(computed_verdicts))}
    _expect_equal("verdict_counts", summary.get("verdict_counts"), counts)
