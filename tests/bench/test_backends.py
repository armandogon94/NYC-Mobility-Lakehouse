"""Four ways of addressing the same rows, and only one of them opens a socket.

The comparison is only honest if the backends differ in storage layout and in
nothing else, so these tests pin the properties that keep them comparable: the
hive relation exposes the partition keys as integers, the flat relation carries
none, the remote relation is a list of explicit URLs rather than a glob (gotcha
G2), and ``touches_network`` is true for exactly one backend.
"""

from __future__ import annotations

import re

from bench.backends import (
    FLAT_DIRNAME,
    NATIVE_TABLE,
    build_backends,
    flat_relation,
    hive_relation,
    remote_relation,
)
from cfg.schema import load_scope, load_sources


def _scope(name: str = "smoke"):
    return load_scope(name)


def test_hive_relation_exposes_the_partition_keys_as_integers(tmp_path):
    relation = hive_relation(tmp_path, _scope())

    assert "hive_partitioning=true" in relation
    assert "union_by_name=true" in relation
    assert "CAST(year AS INTEGER)" in relation
    assert "CAST(month AS INTEGER)" in relation
    assert str(tmp_path / "silver") in relation
    assert "service IN ('yellow', 'green', 'fhvhv')" in relation
    assert "CAST(year AS INTEGER) = 2025" in relation
    assert "CAST(month AS INTEGER) = 6" in relation


def test_flat_relation_has_no_partition_keys_in_the_path(tmp_path):
    relation = flat_relation(tmp_path)

    assert relation == f"read_parquet('{tmp_path / FLAT_DIRNAME}/*.parquet')"
    assert "hive_partitioning" not in relation
    assert "service=" not in relation


def test_remote_relation_lists_explicit_urls_and_never_a_glob():
    scope = _scope()

    relation = remote_relation(scope, load_sources())
    urls = re.findall(r"'(https://[^']+)'", relation)

    assert len(urls) == len(scope.services) * len(scope.months)
    assert all(not any(ch in url for ch in "*?{") for url in urls), (
        "CloudFront exposes no LIST operation, so every file must be named (gotcha G2)"
    )


def test_remote_relation_conforms_every_service_in_the_scope():
    scope = _scope()

    relation = remote_relation(scope, load_sources())

    assert relation.count("UNION ALL") == len(scope.services) - 1
    for service in scope.services:
        assert f"{service}_tripdata_2025-06.parquet" in relation


def test_a_single_month_scope_projects_year_and_month_as_literals():
    relation = remote_relation(_scope(), load_sources())

    assert "2025 AS year, 6 AS month" in relation


def test_a_multi_month_scope_derives_year_and_month_from_the_pickup_timestamp():
    scope = _scope().model_copy(update={"months": ("2025-05", "2025-06")})

    relation = remote_relation(scope, load_sources())

    assert "2025 AS year, 5 AS month" in relation
    assert "2025 AS year, 6 AS month" in relation
    assert "extract('year' FROM pickup_ts)" not in relation


def test_build_backends_returns_them_in_the_order_requested(tmp_path):
    backends = build_backends(
        tmp_path,
        _scope(),
        load_sources(),
        wanted=("duckdb_native", "local_parquet_hive", "remote_httpfs"),
    )

    assert [b.name for b in backends] == [
        "duckdb_native",
        "local_parquet_hive",
        "remote_httpfs",
    ]


def test_build_backends_drops_names_it_does_not_know(tmp_path):
    backends = build_backends(
        tmp_path, _scope(), load_sources(), wanted=("local_parquet_hive", "redshift")
    )

    assert [b.name for b in backends] == ["local_parquet_hive"]


def test_only_the_remote_backend_touches_the_network(tmp_path):
    backends = build_backends(
        tmp_path,
        _scope(),
        load_sources(),
        wanted=(
            "remote_httpfs",
            "local_parquet_hive",
            "local_parquet_flat",
            "duckdb_native",
        ),
    )
    by_name = {b.name: b for b in backends}

    assert [b.name for b in backends if b.touches_network] == ["remote_httpfs"]
    assert by_name["remote_httpfs"].profile == "remote"
    assert {b.profile for b in backends if b.name != "remote_httpfs"} == {"local"}


def test_the_remote_backend_runs_at_the_scopes_rate_limit_thread_count(tmp_path):
    scope = _scope()

    backends = build_backends(
        tmp_path, scope, load_sources(), wanted=("remote_httpfs", "local_parquet_hive")
    )
    by_name = {b.name: b for b in backends}

    assert by_name["remote_httpfs"].threads == scope.remote_threads <= 2
    assert by_name["local_parquet_hive"].threads == scope.local_threads


def test_measured_footprints_are_carried_through_and_absent_ones_stay_none(tmp_path):
    backends = build_backends(
        tmp_path,
        _scope(),
        load_sources(),
        wanted=("remote_httpfs", "local_parquet_flat", "duckdb_native"),
        flat_bytes=4321,
        native_bytes=8765,
    )
    by_name = {b.name: b for b in backends}

    assert by_name["local_parquet_flat"].on_disk_bytes == 4321
    assert by_name["duckdb_native"].on_disk_bytes == 8765
    assert by_name["remote_httpfs"].on_disk_bytes is None, "upstream size is not a local footprint"


def test_the_native_backend_addresses_a_table_not_a_file(tmp_path):
    backends = build_backends(tmp_path, _scope(), load_sources(), wanted=("duckdb_native",))

    assert backends[0].relation == NATIVE_TABLE
    assert "read_parquet" not in backends[0].relation
