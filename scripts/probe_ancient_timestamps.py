#!/usr/bin/env python
"""Measure how many trips in a year's files carry a pickup timestamp outside that year.

This is the evidence behind the repo's headline data-quality claim, and it is a
**remote** measurement by design: the point is that the city's published files
contain these rows, not that some local copy does.

Cost is one projection-pushdown scan of a single column across the year's files.
DuckDB reads only the timestamp column chunks, so a twelve-file year costs far
less than downloading the files. It is still a real remote read, so it is a
separate script rather than part of ``make all``, and it is rate-shaped by
``threads=1``.

Usage
-----
::

    uv run python scripts/probe_ancient_timestamps.py --service yellow --year 2025
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cfg.schema import load_sources
from ingestion.config import get_settings
from ingestion.urls import build_urls
from lakehouse.runmeta import configure_logging, peak_rss_gb, run_meta, write_json
from lakehouse.session import session


def main() -> int:
    """Scan a service-year for out-of-year pickup timestamps.

    Returns
    -------
    int
        0 always; a zero count is a legitimate result, not a failure.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--service", default="yellow", choices=("yellow", "green", "fhvhv"))
    parser.add_argument("--year", type=int, default=2025)
    args = parser.parse_args()

    configure_logging("WARNING")
    sources = load_sources()
    settings = get_settings()
    spec = sources.by_service(args.service)
    urls = build_urls(sources, args.service, [(args.year, m) for m in range(1, 13)])
    url_list = ", ".join(f"'{u}'" for u in urls)

    started = time.perf_counter()
    # ONE scan. Group every month, then filter in Python: a second remote query to
    # get the total would double the cost and double the WAF exposure.
    # The comparison is on DATE, not on the string rendering — '2025-12-01 00:00:00'
    # sorts AFTER '2025-12-01' lexicographically, which silently reported all of
    # December as out-of-year on the first attempt.
    with session(None, profile="remote", memory_limit="8GB", threads=1) as con:
        rows = con.execute(
            f"""
            SELECT date_trunc('month', "{spec.pickup_col}") AS pickup_month, count(*) AS rows
            FROM read_parquet([{url_list}], union_by_name=true)
            GROUP BY 1
            ORDER BY 1
            """  # noqa: S608
        ).fetchall()
    elapsed = time.perf_counter() - started

    rows_total = sum(int(n) for _m, n in rows)
    out_of_year = [
        {"pickup_month": str(m), "rows": int(n)}
        for m, n in rows
        if m is None or m.year != args.year
    ]
    offending = sum(item["rows"] for item in out_of_year)

    payload = {
        "run_meta": run_meta("dev", "probe_ancient_timestamps"),
        "service": args.service,
        "year": args.year,
        "files_scanned": len(urls),
        "rows_total": rows_total,
        "rows_out_of_year": offending,
        "fail_rate": (offending / rows_total) if rows_total else 0.0,
        "out_of_year_months": out_of_year,
        "wall_seconds": round(elapsed, 2),
        "peak_rss_gb": round(peak_rss_gb(), 4),
    }
    write_json(
        settings.reports_dir / f"ancient_timestamps_{args.service}_{args.year}.json", payload
    )

    print(
        f"{args.service} {args.year}: {rows_total:,} rows across {len(urls)} files, "
        f"{elapsed:.1f} s, peak RSS {payload['peak_rss_gb']:.2f} GB"
    )
    if not out_of_year:
        print("no pickup timestamps outside the declared year — a null result, honestly reported")
        return 0
    print(f"{offending:,} rows ({payload['fail_rate'] * 100:.6f}%) fall outside {args.year}:")
    for item in out_of_year:
        print(f"  {item['pickup_month'][:7]}  {item['rows']:>6,}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
