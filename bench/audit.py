"""Audit the raw observations behind a published benchmark summary."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any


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
