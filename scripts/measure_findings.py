#!/usr/bin/env python
"""Measure Table 6 — the three business questions — from the gold marts.

Every row carries a **caveat**. The evaluated congestion-pricing scope contains
only June 2025, entirely after the charge took effect, so that block reports
single-period observations and a charged-vs-uncharged selection comparison — never
a fabricated pre/post comparison.

Usage
-----
::

    uv run python scripts/measure_findings.py --scope smoke
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ingestion.config import get_settings
from lakehouse.runmeta import configure_logging, run_meta, write_json
from lakehouse.session import session

DESCRIPTIVE = (
    "Only June 2025 is observed, entirely after the charge took effect; no pre-period "
    "exists in this lake. No control group or seasonality adjustment is available. "
    "This is descriptive only, NOT a causal estimate."
)
SELECTION_BIAS = (
    "The charged and uncharged groups differ in trip length and geography by selection; "
    "selection bias prevents attributing their fare gap to the fee. "
)


def main() -> int:
    """Compute the findings and write ``reports/findings.json``.

    Returns
    -------
    int
        0 on success, 1 when the marts are missing.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scope", default="smoke")
    args = parser.parse_args()

    configure_logging("WARNING")
    settings = get_settings()
    if not settings.db_path.exists():
        print("no lake catalogue — run `make all SCOPE=...` first")
        return 1

    rows: list[dict[str, Any]] = []
    with session(settings.db_path, profile="local", threads=4, read_only=True) as con:
        # Q1 — where and when is demand?
        busiest = con.execute(
            """
            SELECT pu_zone, pu_borough, sum(trips) AS trips
            FROM gold.mart_zone_hour_demand
            GROUP BY 1, 2 ORDER BY trips DESC LIMIT 1
            """
        ).fetchone()
        peak_hour = con.execute(
            """
            SELECT pickup_hour, sum(trips) AS trips
            FROM gold.mart_zone_hour_demand
            GROUP BY 1 ORDER BY trips DESC LIMIT 1
            """
        ).fetchone()
        quiet_hour = con.execute(
            """
            SELECT pickup_hour, sum(trips) AS trips
            FROM gold.mart_zone_hour_demand
            GROUP BY 1 ORDER BY trips ASC LIMIT 1
            """
        ).fetchone()
        if busiest and peak_hour and quiet_hour:
            rows.append(
                {
                    "question": "Q1 where and when is demand?",
                    "metric": f"busiest pickup zone ({busiest[0]}, {busiest[1]})",
                    "observed": f"{int(busiest[2]):,} trips",
                    "delta": "—",
                    "delta_pct": None,
                    "caveat": "single month at this scope; ranking may not hold across seasons",
                }
            )
            rows.append(
                {
                    "question": "Q1 where and when is demand?",
                    "metric": "trips in the busiest hour of day vs the quietest",
                    "observed": (
                        f"busiest — hour {int(peak_hour[0]):02d}: {int(peak_hour[1]):,}; "
                        f"quietest — hour {int(quiet_hour[0]):02d}: {int(quiet_hour[1]):,}"
                    ),
                    "delta": f"{int(peak_hour[1]) - int(quiet_hour[1]):,}",
                    "delta_pct": (
                        (int(peak_hour[1]) - int(quiet_hour[1])) / int(quiet_hour[1])
                        if quiet_hour[1]
                        else None
                    ),
                    "caveat": "hour-of-day totals aggregated over the whole scope; not a time series",
                }
            )

        # Q2 — the CBD congestion charge. Descriptive, and labelled as such.
        cbd = con.execute(
            """
            SELECT
                sum(trips)                                   AS trips,
                sum(trips_charged_cbd)                       AS charged,
                sum(cbd_fee_collected)                       AS collected,
                sum(revenue) / nullif(sum(trips), 0)         AS avg_fare_all,
                sum(revenue) FILTER (WHERE charged_cbd_fee)
                  / nullif(sum(trips) FILTER (WHERE charged_cbd_fee), 0) AS avg_fare_charged,
                sum(revenue) FILTER (WHERE NOT charged_cbd_fee)
                  / nullif(sum(trips) FILTER (WHERE NOT charged_cbd_fee), 0) AS avg_fare_uncharged
            FROM gold.mart_congestion_pricing_impact
            """
        ).fetchone()
        if cbd and cbd[0]:
            trips, charged, collected = int(cbd[0]), int(cbd[1] or 0), float(cbd[2] or 0.0)
            uncharged_fare = float(cbd[5]) if cbd[5] else None
            charged_fare = float(cbd[4]) if cbd[4] else None
            rows.append(
                {
                    "question": "Q2 observed CBD congestion-charge metrics",
                    "metric": (f"share of trips carrying a nonzero CBD fee ({charged:,} trips)"),
                    "observed": f"{charged / trips * 100:.2f}% of {trips:,}",
                    "delta": "—",
                    "delta_pct": None,
                    "caveat": DESCRIPTIVE,
                }
            )
            if charged_fare and uncharged_fare:
                rows.append(
                    {
                        "question": "Q2 observed CBD congestion-charge metrics",
                        "metric": "average total fare, CBD-charged vs not charged",
                        "observed": (
                            f"CBD-charged trips — ${charged_fare:.2f} (CBD fee charged); "
                            f"CBD-uncharged trips — ${uncharged_fare:.2f} (no CBD fee)"
                        ),
                        "delta": f"${charged_fare - uncharged_fare:+.2f}",
                        "delta_pct": (charged_fare - uncharged_fare) / uncharged_fare,
                        "caveat": SELECTION_BIAS + DESCRIPTIVE,
                    }
                )
            rows.append(
                {
                    "question": "Q2 observed CBD congestion-charge metrics",
                    "metric": "CBD fee revenue collected in the scope",
                    "observed": f"${collected:,.2f}",
                    "delta": "—",
                    "delta_pct": None,
                    "caveat": "Sum of a published per-trip fee column. " + DESCRIPTIVE,
                }
            )

        # Q3 — driver pay share.
        driver = con.execute(
            """
            SELECT sum(driver_payout) / nullif(sum(passenger_revenue), 0) AS share,
                   sum(trips) AS trips,
                   sum(passenger_revenue) AS revenue,
                   sum(driver_payout) AS payout
            FROM gold.mart_driver_economics
            """
        ).fetchone()
        if driver and driver[0]:
            share = float(driver[0])
            rows.append(
                {
                    "question": "Q3 what share of an fhvhv fare reaches the driver?",
                    "metric": f"driver_pay / total_amount over {int(driver[1]):,} fhvhv trips",
                    "observed": f"{share * 100:.2f}%",
                    "delta": "—",
                    "delta_pct": None,
                    "caveat": (
                        "the fhvhv total is DERIVED from published components (the feed has no "
                        "total_amount column), so the denominator is arithmetic, not a published "
                        "figure. yellow and green publish no driver_pay at all and are excluded "
                        "rather than counted as zero."
                    ),
                }
            )

    if not rows:
        print("marts are empty — run `make marts SCOPE=...` first")
        return 1

    payload = {"run_meta": run_meta(args.scope, "measure_findings"), "rows": rows}
    write_json(settings.reports_dir / "findings.json", payload)
    for row in rows:
        print(f"{row['question'][:40]:<42} {row['metric'][:44]:<46} {row['observed']}")
    print(f"\n{len(rows)} finding(s) written; every one carries a caveat.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
