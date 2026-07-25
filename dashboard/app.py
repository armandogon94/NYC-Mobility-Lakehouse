"""Streamlit read path — gold marts only, through a READ-ONLY connection.

This module imports nothing from ``ingestion``, ``lakehouse`` or ``dq``, and
``tests/test_architecture.py`` asserts that with an AST import graph. The lake on
disk is the only contract between the write path and the read path, so the
dashboard opens DuckDB directly, read-only, and can therefore not write to the
lake even by accident.

Three tabs, one per business question. Run with::

    make dashboard          # binds 127.0.0.1:3260, never Streamlit's default 8501
"""

from __future__ import annotations

import os
from pathlib import Path

import duckdb
import streamlit as st

REPO_ROOT = Path(__file__).resolve().parent.parent
LAKE_PATH = Path(os.getenv("LAKE_PATH", str(REPO_ROOT / "data" / "lake")))
DB_PATH = LAKE_PATH / "nyc.duckdb"

st.set_page_config(page_title="NYC Mobility Lakehouse", layout="wide")


@st.cache_resource
def connect() -> duckdb.DuckDBPyConnection:
    """Open a read-only connection to the lake catalogue.

    Returns
    -------
    duckdb.DuckDBPyConnection
        A read-only connection. Read-only is not a convention here: it makes the
        read path physically unable to modify the lake.
    """
    return duckdb.connect(str(DB_PATH), read_only=True)


@st.cache_data(ttl=300)
def query(sql: str) -> object:
    """Run a query and return a dataframe.

    Parameters
    ----------
    sql
        SQL to execute against the gold marts.

    Returns
    -------
    object
        A pandas dataframe.
    """
    return connect().execute(sql).df()


st.title("NYC Mobility Lakehouse")
st.caption(
    "Gold marts only, read-only connection. Every figure here is the same data the "
    "published tables are rendered from — see reports/RESULTS.md."
)

if not DB_PATH.exists():
    st.error(f"No lake at `{DB_PATH}`. Build one first:\n\n```bash\nmake all SCOPE=smoke\n```")
    st.stop()

congestion, service_mix, driver = st.tabs(
    ["CBD congestion charge", "Service mix", "Driver economics"]
)

with congestion:
    st.subheader("Observed CBD congestion-charge metrics")
    st.warning(
        "**Descriptive, not causal.** The evaluated lake contains only June 2025, "
        "entirely after the charge took effect; there is no observed pre-period. The "
        "charged-vs-uncharged split is selection-biased by trip length and geography. "
        "A credible causal estimate would need an observed pre-period plus a comparison "
        "area or synthetic control that this dataset alone cannot supply.",
        icon="⚠️",
    )
    rows = query(
        """
        SELECT service,
               charged_cbd_fee                          AS cbd_fee_charged,
               sum(trips)                               AS trips,
               round(sum(revenue), 2)                   AS revenue,
               round(sum(revenue) / nullif(sum(trips), 0), 2) AS avg_fare,
               round(sum(cbd_fee_collected), 2)         AS cbd_fee_collected
        FROM gold.mart_congestion_pricing_impact
        GROUP BY 1, 2
        ORDER BY 1, 2
        """
    )
    st.dataframe(rows, width="stretch")
    st.caption(
        "CBD-charged trips are longer and more central by selection, so selection bias "
        "prevents attributing the fare gap between these groups to the fee."
    )

with service_mix:
    st.subheader("Yellow vs green vs fhvhv")
    mix = query(
        """
        SELECT service, year, month, trips,
               round(trip_share * 100, 2)    AS trip_share_pct,
               round(revenue_share * 100, 2) AS revenue_share_pct,
               round(avg_fare, 2)            AS avg_fare
        FROM gold.mart_service_mix
        ORDER BY year, month, trips DESC
        """
    )
    st.dataframe(mix, width="stretch")
    st.bar_chart(mix.set_index("service")["trips"])

with driver:
    st.subheader("What share of an fhvhv passenger fare reaches the driver?")
    st.info(
        "fhvhv only. yellow and green publish no `driver_pay` column at all, so a row "
        "for them here would be a fabricated zero rather than a measurement — DQ rule 14 "
        "asserts the conform layer never invents that value.",
        icon="🔎",
    )
    econ = query(
        """
        SELECT pu_borough, trips,
               round(passenger_revenue, 2)          AS passenger_revenue,
               round(driver_payout, 2)              AS driver_payout,
               round(driver_pay_share * 100, 2)     AS driver_pay_share_pct
        FROM gold.mart_driver_economics
        ORDER BY trips DESC
        """
    )
    st.dataframe(econ, width="stretch")
