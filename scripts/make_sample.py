#!/usr/bin/env python
"""Regenerate ``data/sample/``: the only committed trip data in the repository.

**This is the only script allowed to write into ``data/sample/``.** Run it rarely,
and never in CI.

The sample is not a random slice. It deliberately preserves dirty rows: trips with
a pickup timestamp outside the file's month, negative totals, zero distance with a
nonzero fare, null passenger counts, and dropoff-before-pickup, because a
data-quality test suite that has never been shown a row it should reject is not a
test suite.

Reads from the **already-landed bronze layer** rather than from the network, so
regenerating the sample costs nothing and cannot trip the upstream rate limit.

Usage
-----
::

    uv run python scripts/make_sample.py --rows 1000 --keep-dirty-rows 5
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cfg.schema import load_scope, load_sources
from ingestion.config import get_settings
from ingestion.urls import build_url
from lakehouse.layout import partition_file
from lakehouse.runmeta import configure_logging, run_meta
from lakehouse.session import session

#: Per-service predicates that identify a genuinely dirty row worth preserving.
#: Written against the BRONZE column names, which differ per service; that is the
#: whole point of the conform layer, and the sample has to exercise it.
DIRTY_PREDICATES: dict[str, str] = {
    "yellow": (
        "date_trunc('month', tpep_pickup_datetime) <> make_date({year}, {month}, 1) "
        "OR total_amount < 0 "
        "OR (trip_distance = 0 AND total_amount > 0) "
        "OR passenger_count IS NULL "
        "OR tpep_dropoff_datetime <= tpep_pickup_datetime"
    ),
    "green": (
        "date_trunc('month', lpep_pickup_datetime) <> make_date({year}, {month}, 1) "
        "OR total_amount < 0 "
        "OR (trip_distance = 0 AND total_amount > 0) "
        "OR passenger_count IS NULL "
        "OR lpep_dropoff_datetime <= lpep_pickup_datetime"
    ),
    "fhvhv": (
        "date_trunc('month', pickup_datetime) <> make_date({year}, {month}, 1) "
        "OR base_passenger_fare < 0 "
        "OR (trip_miles = 0 AND base_passenger_fare > 0) "
        "OR dropoff_datetime <= pickup_datetime"
    ),
}


def sha256_file(path: Path) -> str:
    """Compute the sha256 of a file."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    """Regenerate the committed sample from bronze.

    Returns
    -------
    int
        0 on success, 1 if bronze has not been landed.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=1000, help="rows per service")
    parser.add_argument(
        "--keep-dirty-rows",
        type=int,
        default=5,
        help="minimum dirty rows to preserve per service, so the DQ tests bite",
    )
    parser.add_argument("--scope", default="smoke")
    args = parser.parse_args()

    configure_logging("WARNING")
    settings = get_settings()
    scope = load_scope(args.scope)
    if len(scope.months) != 1:
        print(
            "sample generation requires a one-month scope; a multi-month scope "
            "would overwrite each service's output with the final month"
        )
        return 2
    sources = load_sources()
    sample_dir = settings.sample_dir
    sample_dir.mkdir(parents=True, exist_ok=True)

    manifest: dict[str, Any] = {
        "run_meta": run_meta(args.scope, "make_sample"),
        "policy": (
            "Derived sample committed under the source's open-data terms. MIT covers the "
            "CODE ONLY; see the NOTE ON DATA section of LICENSE and "
            "docs/adr/0002-data-provenance-and-redistribution.md. Dirty rows are preserved "
            "deliberately so the data-quality tests have something real to catch."
        ),
        "rows_per_service": args.rows,
        "min_dirty_rows_per_service": args.keep_dirty_rows,
        "files": [],
    }

    with session(settings.db_path, profile="local", memory_limit="4GB", threads=4) as con:
        for service, year, month in scope.partitions():
            source = partition_file(settings.lake_path, "bronze", service, year, month)
            if not source.exists():
                print(f"skip {service}: no bronze partition at {source}")
                continue

            dirty = DIRTY_PREDICATES[service].format(year=year, month=month)
            destination = sample_dir / f"{service}_sample.parquet"
            # Dirty rows first, then clean rows to fill the quota. `UNION ALL` on two
            # LIMITed subqueries keeps the dirty rows regardless of physical order.
            query = f"""
            COPY (
                SELECT * EXCLUDE (_source_file, _ingested_at, _source_etag) FROM (
                    SELECT * FROM read_parquet('{source}') WHERE {dirty}
                    LIMIT {max(args.keep_dirty_rows * 4, 40)}
                )
                UNION ALL
                SELECT * EXCLUDE (_source_file, _ingested_at, _source_etag) FROM (
                    SELECT * FROM read_parquet('{source}') WHERE NOT ({dirty})
                    LIMIT {args.rows}
                )
                LIMIT {args.rows}
            ) TO '{destination}' (FORMAT parquet, COMPRESSION zstd, COMPRESSION_LEVEL 3)
            """
            con.execute(query)

            rows = con.execute(
                "SELECT count(*) FROM read_parquet(?)", [str(destination)]
            ).fetchone()
            dirty_kept = con.execute(
                f"SELECT count(*) FROM read_parquet('{destination}') WHERE {dirty}"
            ).fetchone()
            n_rows = int(rows[0]) if rows else 0
            n_dirty = int(dirty_kept[0]) if dirty_kept else 0

            manifest["files"].append(
                {
                    "file": destination.name,
                    "service": service,
                    "source_url": build_url(sources, service, year, month),
                    "source_partition": f"{service}/{year}-{month:02d}",
                    "rows": n_rows,
                    "dirty_rows_preserved": n_dirty,
                    "bytes": destination.stat().st_size,
                    "sha256": sha256_file(destination),
                    "extraction": (
                        "dirty rows first (see DIRTY_PREDICATES in scripts/make_sample.py), "
                        f"then clean rows to fill {args.rows}; lineage columns dropped"
                    ),
                }
            )
            status = "OK " if n_dirty >= args.keep_dirty_rows else "LOW"
            print(
                f"{status} {destination.name:<26} {n_rows:>5,} rows, "
                f"{n_dirty:>3} dirty, {destination.stat().st_size / 1024:.0f} KB"
            )

    if not manifest["files"]:
        print("no bronze partitions found; run `make ingest SCOPE=smoke` first")
        return 1

    (sample_dir / "MANIFEST.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    total = sum(f["bytes"] for f in manifest["files"])
    print(f"\n{len(manifest['files'])} file(s), {total / 1024:.0f} KB total, MANIFEST.json written")
    low = [f for f in manifest["files"] if f["dirty_rows_preserved"] < args.keep_dirty_rows]
    if low:
        print(
            f"WARNING: {len(low)} service(s) preserved fewer than {args.keep_dirty_rows} "
            "dirty rows; the DQ tests will have less to catch at SCOPE=ci"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
