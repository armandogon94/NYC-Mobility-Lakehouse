#!/usr/bin/env python
"""Measure Table 6, the three business questions, from the gold marts.

Every row carries a **caveat**. The evaluated congestion-pricing scope contains
only June 2025, entirely after the charge took effect, so that block reports
single-period observations and a charged-vs-uncharged selection comparison, never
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

from cfg.schema import ScopeConfig
from lakehouse.cli import add_common_args, build_context
from lakehouse.runmeta import configure_logging, run_meta, write_json
from lakehouse.session import session
from lakehouse.silver import scope_predicate

SELECTION_BIAS = (
    "The charged and uncharged groups differ in trip length and geography by selection; "
    "selection bias prevents attributing their fare gap to the fee. "
)


def _descriptive_caveat(scope: ScopeConfig) -> str:
    """Describe the measured window without assuming a particular scope."""
    months = ", ".join(scope.months)
    return (
        f"The measured scope contains months {months}. No control group or seasonality "
        "adjustment is available. This is descriptive only, NOT a causal estimate."
    )


def _measure_rows(con: Any, scope: ScopeConfig) -> list[dict[str, Any]]:
    """Compute every finding over exactly the effective service/month scope."""
    predicate = scope_predicate(scope)
    descriptive = _descriptive_caveat(scope)
    rows: list[dict[str, Any]] = []

    # Q1: where and when is demand?
    busiest = con.execute(
        f"""
            SELECT pu_zone, pu_borough, sum(trips) AS trips
            FROM gold.mart_zone_hour_demand
            WHERE {predicate}
            GROUP BY 1, 2 ORDER BY trips DESC LIMIT 1
            """
    ).fetchone()
    peak_hour = con.execute(
        f"""
            SELECT pickup_hour, sum(trips) AS trips
            FROM gold.mart_zone_hour_demand
            WHERE {predicate}
            GROUP BY 1 ORDER BY trips DESC LIMIT 1
            """
    ).fetchone()
    quiet_hour = con.execute(
        f"""
            SELECT pickup_hour, sum(trips) AS trips
            FROM gold.mart_zone_hour_demand
            WHERE {predicate}
            GROUP BY 1 ORDER BY trips ASC LIMIT 1
            """
    ).fetchone()
    if busiest and peak_hour and quiet_hour:
        rows.append(
            {
                "question": "Q1 where and when is demand?",
                "metric": f"busiest pickup zone ({busiest[0]}, {busiest[1]})",
                "observed": f"{int(busiest[2]):,} trips",
                "delta": "n/a",
                "delta_pct": None,
                "caveat": (
                    f"scope months: {', '.join(scope.months)}; ranking may not hold "
                    "across other seasons"
                ),
            }
        )
        quiet_trips = int(quiet_hour[1])
        peak_trips = int(peak_hour[1])
        rows.append(
            {
                "question": "Q1 where and when is demand?",
                "metric": "trips in the busiest hour of day vs the quietest",
                "observed": (
                    f"busiest: hour {int(peak_hour[0]):02d}: {peak_trips:,}; "
                    f"quietest: hour {int(quiet_hour[0]):02d}: {quiet_trips:,}"
                ),
                "delta": f"{peak_trips - quiet_trips:,}",
                "delta_pct": ((peak_trips - quiet_trips) / quiet_trips if quiet_trips else None),
                "caveat": "hour-of-day totals aggregated over the scope; not a time series",
            }
        )

    # Q2: CBD congestion charge, descriptive and labelled as such.
    cbd = con.execute(
        f"""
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
        WHERE {predicate}
        """
    ).fetchone()
    if cbd and cbd[0]:
        trips = int(cbd[0])
        charged = int(cbd[1] or 0)
        collected = float(cbd[2]) if cbd[2] is not None else None
        uncharged_fare = float(cbd[5]) if cbd[5] is not None else None
        charged_fare = float(cbd[4]) if cbd[4] is not None else None
        rows.append(
            {
                "question": "Q2 observed CBD congestion-charge metrics",
                "metric": (f"share of trips carrying a nonzero CBD fee ({charged:,} trips)"),
                "observed": f"{charged / trips * 100:.2f}% of {trips:,}",
                "delta": "n/a",
                "delta_pct": None,
                "caveat": descriptive,
            }
        )
        if charged_fare is not None and uncharged_fare not in {None, 0.0}:
            rows.append(
                {
                    "question": "Q2 observed CBD congestion-charge metrics",
                    "metric": "average total fare, CBD-charged vs not charged",
                    "observed": (
                        f"CBD-charged trips: ${charged_fare:.2f} (CBD fee charged); "
                        f"CBD-uncharged trips: ${uncharged_fare:.2f} (no CBD fee)"
                    ),
                    "delta": f"${charged_fare - uncharged_fare:+.2f}",
                    "delta_pct": (charged_fare - uncharged_fare) / uncharged_fare,
                    "caveat": SELECTION_BIAS + descriptive,
                }
            )
        rows.append(
            {
                "question": "Q2 observed CBD congestion-charge metrics",
                "metric": "CBD fee revenue collected in the scope",
                "observed": (f"${collected:,.2f}" if collected is not None else "not measured"),
                "delta": "n/a",
                "delta_pct": None,
                "caveat": "Sum of a published per-trip fee column. " + descriptive,
            }
        )

    # Q3: driver pay share.
    driver = con.execute(
        f"""
        SELECT sum(driver_payout) / nullif(sum(passenger_revenue), 0) AS share,
               sum(trips) AS trips,
               sum(passenger_revenue) AS revenue,
               sum(driver_payout) AS payout
        FROM gold.mart_driver_economics
        WHERE {predicate}
        """
    ).fetchone()
    if driver and driver[0] is not None:
        share = float(driver[0])
        rows.append(
            {
                "question": "Q3 what share of an fhvhv fare reaches the driver?",
                "metric": f"driver_pay / total_amount over {int(driver[1]):,} fhvhv trips",
                "observed": f"{share * 100:.2f}%",
                "delta": "n/a",
                "delta_pct": None,
                "caveat": (
                    "the fhvhv total is DERIVED from published components (the feed has no "
                    "total_amount column), so the denominator is arithmetic, not a published "
                    "figure. yellow and green publish no driver_pay at all and are excluded "
                    "rather than counted as zero."
                ),
            }
        )
    return rows


def main(args: argparse.Namespace) -> int:
    """Compute the findings and write ``reports/findings.json``."""
    configure_logging("WARNING")
    ctx = build_context(args)
    if not ctx.settings.db_path.exists():
        print("no lake catalogue: run `make all SCOPE=...` first")
        return 1

    with session(
        ctx.settings.db_path,
        profile="local",
        memory_limit=ctx.settings.duckdb_memory_limit,
        threads=ctx.scope.local_threads,
        read_only=True,
    ) as con:
        rows = _measure_rows(con, ctx.scope)

    if not rows:
        print("marts are empty: run `make marts SCOPE=...` first")
        return 1

    payload = {
        "run_meta": run_meta(
            ctx.scope.name,
            "measure_findings",
            services=list(ctx.scope.services),
            months=list(ctx.scope.months),
        ),
        "rows": rows,
    }
    write_json(ctx.reports_dir / "findings.json", payload)
    for row in rows:
        print(f"{row['question'][:40]:<42} {row['metric'][:44]:<46} {row['observed']}")
    print(f"\n{len(rows)} finding(s) written; every one carries a caveat.")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    add_common_args(parser)
    raise SystemExit(main(parser.parse_args()))
