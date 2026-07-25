#!/usr/bin/env python
"""Report the per-layer on-disk footprint of the lake.

Writes ``reports/lake_size.json`` so Table 1's ``On-disk (GB)`` column is
rendered from a measurement rather than typed. Nothing here estimates: every
number is a ``stat()`` sum.

Usage
-----
::

    make lake-size
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ingestion.config import get_settings
from lakehouse.layout import existing_partitions, layer_bytes
from lakehouse.runmeta import run_meta, write_json

LAYERS = ("bronze", "silver", "gold")
GB = 1024**3


def main() -> int:
    """Measure and print the lake footprint.

    Returns
    -------
    int
        Always 0.
    """
    settings = get_settings()
    root = settings.lake_path
    payload: dict[str, object] = {"run_meta": run_meta("n/a", "lake_size"), "lake_path": str(root)}
    layers: dict[str, dict[str, object]] = {}

    print(f"{'layer':<10} {'partitions':>11} {'bytes':>16} {'GB':>9}")
    total = 0
    for layer in LAYERS:
        size = layer_bytes(root, layer)  # type: ignore[arg-type]
        parts = existing_partitions(root, layer)  # type: ignore[arg-type]
        total += size
        layers[layer] = {"bytes": size, "gb": round(size / GB, 4), "partitions": len(parts)}
        print(f"{layer:<10} {len(parts):>11} {size:>16,} {size / GB:>9.3f}")

    catalogue = settings.db_path.stat().st_size if settings.db_path.exists() else 0
    layers["catalogue"] = {"bytes": catalogue, "gb": round(catalogue / GB, 4), "partitions": 0}
    print(f"{'nyc.duckdb':<10} {'-':>11} {catalogue:>16,} {catalogue / GB:>9.3f}")
    total += catalogue
    print(f"{'TOTAL':<10} {'':>11} {total:>16,} {total / GB:>9.3f}")

    payload["layers"] = layers
    payload["total_bytes"] = total
    payload["total_gb"] = round(total / GB, 4)
    write_json(settings.reports_dir / "lake_size.json", payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
