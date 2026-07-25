"""★ 2024-shaped and 2025-shaped inputs both conform, and a new column fails LOUDLY.

Drift axis 1 is that ``cbd_congestion_fee`` exists in 2025+ files only, because
the Manhattan CBD congestion charge took effect on 2025-01-05. A pipeline that
handles this by accident — say, by selecting ``*`` — works right up until someone
reads across the boundary, and then silently produces a column of zeros.

The second half of this file is the more important one: when the city adds a
column the conform layer has never seen, the build must **stop and name it**.
Silently dropping an unknown column converts an upstream schema change into an
omission nobody notices until a number moves.
"""

from __future__ import annotations

import pytest

from lakehouse.conform import fhvhv, green, yellow
from lakehouse.conform.unified import UNIFIED_COLUMN_NAMES, UnexpectedColumnError
from lakehouse.silver import conform_sql
from tests.lakehouse.test_conform import _fixture_relation

# Measured 2026-07-25 from the live footers: yellow 2023-06 has 19 columns and no
# cbd_congestion_fee; yellow 2025-06 has 20 and does.
YELLOW_2023 = frozenset(yellow.KNOWN_COLUMNS - {"cbd_congestion_fee", "airport_fee"})
YELLOW_2025 = frozenset(yellow.KNOWN_COLUMNS - {"airport_fee"})
GREEN_2024 = frozenset(green.KNOWN_COLUMNS - {"cbd_congestion_fee"})
GREEN_2025 = frozenset(green.KNOWN_COLUMNS)
FHVHV_2024 = frozenset(fhvhv.KNOWN_COLUMNS - {"cbd_congestion_fee"})
FHVHV_2025 = frozenset(fhvhv.KNOWN_COLUMNS)

VINTAGES = {
    "yellow-2023": ("yellow", YELLOW_2023),
    "yellow-2025": ("yellow", YELLOW_2025),
    "green-2024": ("green", GREEN_2024),
    "green-2025": ("green", GREEN_2025),
    "fhvhv-2024": ("fhvhv", FHVHV_2024),
    "fhvhv-2025": ("fhvhv", FHVHV_2025),
}


@pytest.mark.parametrize("label", sorted(VINTAGES))
def test_every_vintage_produces_the_identical_schema(con, label):
    service, columns = VINTAGES[label]
    sql = conform_sql(service, columns, _fixture_relation(columns))
    described = con.execute(f"DESCRIBE {sql}").fetchall()
    assert tuple(name for name, *_ in described) == UNIFIED_COLUMN_NAMES


def test_column_counts_match_the_measured_upstream_shapes():
    # The four shapes read from the live footers on 2026-07-25.
    assert len(YELLOW_2023) == 19
    assert len(YELLOW_2025) == 20
    assert len(GREEN_2025) == 21
    assert len(FHVHV_2025) == 25


def test_pre_2025_cbd_fee_is_null_not_zero(con):
    # NULL says "this feed vintage has no such concept". 0 would assert "no fee was
    # charged", which is a different and false claim, and it would quietly drag any
    # average of the column towards zero.
    sql = conform_sql("yellow", YELLOW_2023, _fixture_relation(YELLOW_2023))
    assert con.execute(f"SELECT cbd_congestion_fee FROM ({sql})").fetchone()[0] is None


def test_post_2025_cbd_fee_is_populated(con):
    sql = conform_sql("yellow", YELLOW_2025, _fixture_relation(YELLOW_2025))
    assert con.execute(f"SELECT cbd_congestion_fee FROM ({sql})").fetchone()[0] == pytest.approx(
        1.5
    )


def test_2023_and_2025_yellow_agree_on_every_other_column(con):
    old = conform_sql("yellow", YELLOW_2023, _fixture_relation(YELLOW_2023))
    new = conform_sql("yellow", YELLOW_2025, _fixture_relation(YELLOW_2025))
    columns = [c for c in UNIFIED_COLUMN_NAMES if c not in {"cbd_congestion_fee", "trip_id"}]
    projection = ", ".join(columns)
    assert (
        con.execute(f"SELECT {projection} FROM ({old})").fetchone()
        == con.execute(f"SELECT {projection} FROM ({new})").fetchone()
    )


# ── the loud-failure property (AC-7) ─────────────────────────────────────────
@pytest.mark.parametrize(
    ("service", "columns"),
    [("yellow", YELLOW_2025), ("green", GREEN_2025), ("fhvhv", FHVHV_2025)],
)
def test_an_unexpected_upstream_column_fails_by_name(service, columns):
    poisoned = frozenset(columns | {"brand_new_surcharge_2027"})
    module = {"yellow": yellow, "green": green, "fhvhv": fhvhv}[service]
    with pytest.raises(UnexpectedColumnError) as exc:
        module.select_expressions(poisoned)
    message = str(exc.value)
    assert "brand_new_surcharge_2027" in message, "the error must NAME the column"
    assert service in message
    assert "cfg/sources.yaml" in message, "the error must say what to do about it"


def test_several_unexpected_columns_are_all_named():
    poisoned = frozenset(YELLOW_2025 | {"col_a", "col_b", "col_c"})
    with pytest.raises(UnexpectedColumnError) as exc:
        yellow.select_expressions(poisoned)
    for name in ("col_a", "col_b", "col_c"):
        assert name in str(exc.value)


def test_lineage_columns_are_not_treated_as_drift():
    # bronze adds these three; they are expected and must not trip the guard.
    allowed = frozenset(YELLOW_2025 | {"_source_file", "_ingested_at", "_source_etag"})
    yellow.select_expressions(allowed)


def test_hive_partition_columns_are_not_treated_as_drift():
    allowed = frozenset(YELLOW_2025 | {"service", "year", "month"})
    yellow.select_expressions(allowed)
