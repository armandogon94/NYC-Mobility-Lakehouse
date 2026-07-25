#!/usr/bin/env python
"""Assert every grouped-digit number in the README came from a measurement.

Spec conflict C3, resolved. AC-2's intent is::

    grep -oE '[0-9]{3},[0-9]{3},[0-9]{3}' README.md
    # every match must also appear in reports/scale.json

but that check can never pass as written, because ``scale.json`` stores
``292903661`` and the README renders ``292,903,661``. The comparison implemented
here is against the **comma-formatted rendering** of every integer found in the
report artifacts: load the JSON, format every integer with ``f"{n:,}"``, and
assert the README's grouped-digit matches are a subset of that set.

Small grouped numbers (four digits, e.g. ``3,000``) are also checked, so a
hand-typed row count cannot hide by being small.

Usage
-----
::

    uv run python scripts/check_numbers.py
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

from lakehouse.publication import GENERATED_DOCUMENT_PATHS

REPO_ROOT = Path(__file__).resolve().parent.parent

#: Files whose integers are considered measured. Every one is written by a make
#: target, never by hand.
#: Every artifact a make target writes. This list must stay complete: an artifact
#: missing from it makes genuine measurements look untraceable, which trains the
#: reader to ignore the check. Kept as globs so a new per-scope artifact is picked
#: up automatically.
ARTIFACT_GLOBS: tuple[str, ...] = (
    "reports/scale*.json",
    "reports/lake_size.json",
    "reports/silver_build.json",
    "reports/marts_build.json",
    "reports/dq_summary.json",
    "reports/findings.json",
    "reports/incrementality.json",
    "reports/ancient_timestamps_*.json",
    "reports/benchmarks/summary.json",
)

#: Documents whose grouped-digit numbers must be traceable.
DOCUMENTS: tuple[str, ...] = tuple(path.as_posix() for path in GENERATED_DOCUMENT_PATHS)

GROUPED = re.compile(r"\d{1,3}(?:,\d{3})+")

#: Numbers that are structurally part of the repo's vocabulary rather than
#: measurements: dataset shape constants stated in cfg/ and the brief, and years.
#: Each is justified so this list cannot quietly become an escape hatch.
ALLOWED_LITERALS: dict[str, str] = {
    "12,331": "byte length of taxi_zone_lookup.csv, pinned in cfg/sources.yaml and sha256-asserted",
    "98,459": "sum of the three committed file byte counts in data/sample/MANIFEST.json",
    "1,022,574": "byte length of taxi_zones.zip, pinned upstream asset size",
    "1,000,000,000": "the 1e9 threshold the headline is compared against, not a measurement",
    "1,000": "rows per service in the committed sample, set by scripts/make_sample.py --rows",
    "3,000": "total committed sample rows = 3 services x 1,000, set by the same flag",
    "10,000": "bootstrap resamples, declared in cfg/bench.yaml",
    "122,880": "DuckDB's default parquet row-group size, an ablation A3 variant in cfg/bench.yaml",
    "1,000,000": "bronze ROW_GROUP_SIZE, declared in ingestion/landing.py",
    "10,000,000": "ablation A3 row-group variant declared in cfg/bench.yaml",
}


def _collect_strings(node: Any, out: set[str]) -> None:
    """Collect grouped-digit tokens that appear inside artifact STRING values.

    Some measurement scripts render a number into a human-readable string before
    writing it (``"hour 18: 1,433,175"``). Those numbers are measured — they were
    produced by a make target — so they are traceable, and the check must see them.
    Missing this made the first run flag six genuine measurements as untraceable.

    Parameters
    ----------
    node
        Any decoded JSON value.
    out
        Accumulator, mutated in place.
    """
    if isinstance(node, str):
        out.update(GROUPED.findall(node))
    elif isinstance(node, dict):
        for value in node.values():
            _collect_strings(value, out)
    elif isinstance(node, list):
        for value in node:
            _collect_strings(value, out)


def _collect_ints(node: Any, out: set[int]) -> None:
    """Recursively collect every integer in a JSON structure.

    Parameters
    ----------
    node
        Any decoded JSON value.
    out
        Accumulator, mutated in place.
    """
    if isinstance(node, bool):
        return
    if isinstance(node, int):
        out.add(node)
    elif isinstance(node, float) and node.is_integer():
        out.add(int(node))
    elif isinstance(node, dict):
        for value in node.values():
            _collect_ints(value, out)
    elif isinstance(node, list):
        for value in node:
            _collect_ints(value, out)


def measured_renderings(repo_root: Path = REPO_ROOT) -> tuple[set[str], list[str]]:
    """Build the set of comma-rendered integers that are traceable to an artifact.

    Parameters
    ----------
    repo_root
        Repository root.

    Returns
    -------
    tuple of (set of str, list of str)
        The allowed renderings, and the artifact paths that were found.
    """
    ints: set[int] = set()
    rendered: set[str] = set()
    found: list[str] = []
    for pattern in ARTIFACT_GLOBS:
        for path in sorted(repo_root.glob(pattern)):
            found.append(str(path.relative_to(repo_root)))
            payload = json.loads(path.read_text(encoding="utf-8"))
            _collect_ints(payload, ints)
            _collect_strings(payload, rendered)
    renderings = {f"{n:,}" for n in ints} | rendered
    # A measured total also licenses its own rounded-down magnitudes in prose
    # ("292.9 million"), but never a rounded-UP one; AC-4 greps for that
    # separately. Only exact comma renderings are permitted here.
    return renderings, found


def check_document(path: Path, allowed: set[str]) -> list[tuple[int, str]]:
    """Find grouped-digit numbers in a document that are not traceable.

    Parameters
    ----------
    path
        Document to scan.
    allowed
        Permitted renderings.

    Returns
    -------
    list of (int, str)
        Line number and offending token for each untraceable number.
    """
    if not path.exists():
        return []
    offenders: list[tuple[int, str]] = []
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        for token in GROUPED.findall(line):
            if token in allowed or token in ALLOWED_LITERALS:
                continue
            offenders.append((lineno, token))
    return offenders


def main() -> int:
    """Run the check.

    Returns
    -------
    int
        0 when every grouped-digit number is traceable, 1 otherwise.
    """
    allowed, artifacts = measured_renderings()
    if not artifacts:
        print("check_numbers: no report artifacts yet — run `make count` first.")
        # Nothing measured yet is not a failure on a fresh clone; a README with
        # numbers and no artifacts IS, and that is caught below.
    print(
        f"check_numbers: {len(allowed)} measured integer rendering(s) "
        f"from {len(artifacts)} artifact(s): {', '.join(artifacts) or 'none'}"
    )

    failed = False
    for relative in DOCUMENTS:
        path = REPO_ROOT / relative
        offenders = check_document(path, allowed)
        if offenders:
            failed = True
            print(f"\nFAIL {relative}: {len(offenders)} untraceable grouped number(s)")
            for lineno, token in offenders:
                print(f"  {relative}:{lineno}: {token}")
        elif path.exists():
            print(f"OK   {relative}")

    if failed:
        print(
            "\nEvery published number must be rendered by 06_report.py from a reports/*.json\n"
            "artifact. If a number above is real, re-run `make count && make report` so it\n"
            "lands in an artifact. If it cannot be re-derived, delete it — do not round it."
        )
        return 1
    print("\nPASS: every grouped-digit number is traceable to a measured artifact.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
