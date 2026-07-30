"""★ CONTRACT: each service conforms to UNIFIED_TRIP_SCHEMA exactly.

Names, order and dtypes are all part of the contract. A test that only checked
names would pass while a column silently changed type under it, so this file
executes the generated SQL against a synthetic fixture and inspects the result
schema DuckDB actually produces.
"""

from __future__ import annotations

import pytest

from lakehouse.conform import fhvhv, green, unified, yellow
from lakehouse.conform.unified import (
    UNIFIED_COLUMN_NAMES,
    UNIFIED_TRIP_SCHEMA,
    UNIFIED_TYPES,
    MissingRequiredColumnError,
)
from lakehouse.silver import conform_sql

# Column sets as measured from the live Parquet footers on 2026-07-25.
YELLOW_2025 = frozenset(yellow.KNOWN_COLUMNS - {"airport_fee"})
YELLOW_2023 = frozenset(YELLOW_2025 - {"cbd_congestion_fee"})
GREEN_2025 = frozenset(green.KNOWN_COLUMNS)
FHVHV_2025 = frozenset(fhvhv.KNOWN_COLUMNS)

MODULES = {
    "yellow": (yellow, YELLOW_2025),
    "green": (green, GREEN_2025),
    "fhvhv": (fhvhv, FHVHV_2025),
}


def _fixture_relation(columns: frozenset[str]) -> str:
    """One synthetic row carrying every named column, typed plausibly."""
    parts = []
    for name in sorted(columns):
        if "datetime" in name:
            parts.append(f"TIMESTAMP '2025-06-15 08:30:00' AS \"{name}\"")
        elif name in {"PULocationID", "DOLocationID"}:
            parts.append(f'42 AS "{name}"')
        elif name in {"trip_time", "passenger_count", "VendorID", "RatecodeID", "payment_type"}:
            parts.append(f'2 AS "{name}"')
        elif name.endswith("_flag") or name.endswith("_num"):
            parts.append(f"'N' AS \"{name}\"")
        else:
            parts.append(f'1.5 AS "{name}"')
    return "(SELECT " + ", ".join(parts) + ")"


# ── the frozen schema itself ─────────────────────────────────────────────────
def test_schema_has_exactly_sixteen_columns():
    assert len(UNIFIED_TRIP_SCHEMA) == 16


def test_schema_order_is_frozen():
    assert UNIFIED_COLUMN_NAMES == (
        "service",
        "trip_id",
        "pickup_ts",
        "dropoff_ts",
        "pu_location_id",
        "do_location_id",
        "trip_miles",
        "trip_seconds",
        "base_fare",
        "tips",
        "tolls",
        "surcharges",
        "cbd_congestion_fee",
        "total_amount",
        "driver_pay",
        "passenger_count",
    )


def test_every_column_documents_its_units_or_domain():
    for column in UNIFIED_TRIP_SCHEMA:
        assert len(column.description) > 20, f"{column.name} has no usable description"


def test_null_by_construction_is_declared_for_both_asymmetric_columns():
    by_name = {c.name: c for c in UNIFIED_TRIP_SCHEMA}
    assert by_name["driver_pay"].null_by_construction == ("yellow", "green")
    assert by_name["passenger_count"].null_by_construction == ("fhvhv",)


# ── each service produces the exact schema ───────────────────────────────────
@pytest.mark.parametrize("service", ["yellow", "green", "fhvhv"])
def test_service_produces_exact_names_and_order(con, service):
    _module, columns = MODULES[service]
    sql = conform_sql(service, columns, _fixture_relation(columns))
    described = con.execute(f"DESCRIBE {sql}").fetchall()
    assert tuple(name for name, *_ in described) == UNIFIED_COLUMN_NAMES


@pytest.mark.parametrize("service", ["yellow", "green", "fhvhv"])
def test_service_produces_exact_dtypes(con, service):
    _module, columns = MODULES[service]
    sql = conform_sql(service, columns, _fixture_relation(columns))
    described = con.execute(f"DESCRIBE {sql}").fetchall()
    for name, dtype, *_ in described:
        assert dtype == UNIFIED_TYPES[name], f"{service}.{name}: {dtype} != {UNIFIED_TYPES[name]}"


@pytest.mark.parametrize("service", ["yellow", "green", "fhvhv"])
def test_service_label_is_the_service(con, service):
    _module, columns = MODULES[service]
    sql = conform_sql(service, columns, _fixture_relation(columns))
    assert con.execute(f"SELECT service FROM ({sql})").fetchone()[0] == service


# ── null-by-construction contract (DQ rule 14) ───────────────────────────────
@pytest.mark.parametrize("service", ["yellow", "green"])
def test_street_hail_services_never_invent_driver_pay(con, service):
    _module, columns = MODULES[service]
    sql = conform_sql(service, columns, _fixture_relation(columns))
    assert con.execute(f"SELECT driver_pay FROM ({sql})").fetchone()[0] is None


def test_fhvhv_never_invents_passenger_count(con):
    sql = conform_sql("fhvhv", FHVHV_2025, _fixture_relation(FHVHV_2025))
    assert con.execute(f"SELECT passenger_count FROM ({sql})").fetchone()[0] is None


def test_fhvhv_publishes_driver_pay(con):
    sql = conform_sql("fhvhv", FHVHV_2025, _fixture_relation(FHVHV_2025))
    assert con.execute(f"SELECT driver_pay FROM ({sql})").fetchone()[0] == 1.5


# ── the derived fhvhv total ──────────────────────────────────────────────────
def test_fhvhv_total_is_derived_from_components(con):
    # fhvhv publishes no total_amount. base 1.5 + tolls 1.5 + (bcf 1.5 + sales_tax 1.5
    # + congestion 1.5 + airport 1.5) + tips 1.5 + cbd 1.5 = 12.0
    sql = conform_sql("fhvhv", FHVHV_2025, _fixture_relation(FHVHV_2025))
    assert con.execute(f"SELECT total_amount FROM ({sql})").fetchone()[0] == pytest.approx(12.0)


def test_yellow_total_is_taken_verbatim(con):
    sql = conform_sql("yellow", YELLOW_2025, _fixture_relation(YELLOW_2025))
    assert con.execute(f"SELECT total_amount FROM ({sql})").fetchone()[0] == pytest.approx(1.5)


# ── drift axis 2: case ───────────────────────────────────────────────────────
def test_yellow_reads_capital_a_airport_fee():
    exprs = yellow.select_expressions(YELLOW_2025)
    assert '"Airport_fee"' in exprs["surcharges"]


def test_fhvhv_reads_lowercase_airport_fee():
    exprs = fhvhv.select_expressions(FHVHV_2025)
    assert '"airport_fee"' in exprs["surcharges"]


def test_green_has_no_airport_fee_at_all():
    exprs = green.select_expressions(GREEN_2025)
    assert "irport" not in exprs["surcharges"], "green publishes no airport fee in any vintage"


# ── dropped columns are declared, not silently ignored ───────────────────────
def test_green_declares_its_dropped_columns():
    assert green.DROPPED_COLUMNS == {"ehail_fee", "trip_type"}


def test_fhvhv_declares_its_dropped_columns():
    assert len(fhvhv.DROPPED_COLUMNS) == 10
    assert "on_scene_datetime" in fhvhv.DROPPED_COLUMNS


# ── trip_id determinism, the basis of the idempotency claim ──────────────────
def test_trip_id_is_deterministic_across_calls(con):
    sql = conform_sql("yellow", YELLOW_2025, _fixture_relation(YELLOW_2025))
    first = con.execute(f"SELECT trip_id FROM ({sql})").fetchone()[0]
    second = con.execute(f"SELECT trip_id FROM ({sql})").fetchone()[0]
    assert first == second


def test_trip_id_is_not_a_row_number():
    # A row number would make DQ rule 13 vacuous and would break idempotency the
    # moment a file is re-read in a different order.
    expression = unified.trip_id_expression()
    assert "row_number" not in expression.lower()
    assert expression.startswith("md5(")


def test_trip_id_fingerprints_every_unified_business_field():
    expected = set(unified.UNIFIED_COLUMN_NAMES) - {"trip_id"}

    assert set(unified.TRIP_ID_KEY) == expected


def test_trip_id_differs_across_services(con):
    ids = set()
    for service, (_m, columns) in MODULES.items():
        sql = conform_sql(service, columns, _fixture_relation(columns))
        ids.add(con.execute(f"SELECT trip_id FROM ({sql})").fetchone()[0])
    assert len(ids) == 3


# ── build_select contract errors ─────────────────────────────────────────────
def test_build_select_rejects_a_missing_column():
    with pytest.raises(ValueError, match="missing"):
        unified.build_select("yellow", {"service": "'yellow'"})


def test_missing_required_source_column_fails_by_name():
    with pytest.raises(MissingRequiredColumnError, match="total_amount"):
        yellow.select_expressions(frozenset(YELLOW_2025 - {"total_amount"}))
