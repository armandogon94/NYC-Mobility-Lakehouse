"""Hive path algebra. Pathlib only, zero-padded months, atomic staging names."""

from __future__ import annotations

import pytest

from lakehouse.layout import (
    existing_partitions,
    layer_bytes,
    layer_glob,
    partition_dir,
    partition_file,
    partition_tmp_file,
)


def test_partition_dir_shape(lake_root):
    got = partition_dir(lake_root, "bronze", "fhvhv", 2025, 3)
    assert got.relative_to(lake_root).parts == ("bronze", "service=fhvhv", "year=2025", "month=03")


def test_month_is_zero_padded_so_listing_order_is_chronological(lake_root):
    names = [partition_dir(lake_root, "silver", "yellow", 2025, m).name for m in (1, 9, 10, 12)]
    assert names == sorted(names) == ["month=01", "month=09", "month=10", "month=12"]


def test_tmp_file_is_the_final_name_plus_suffix(lake_root):
    final = partition_file(lake_root, "bronze", "green", 2024, 7)
    tmp = partition_tmp_file(lake_root, "bronze", "green", 2024, 7)
    assert tmp.name == final.name + ".tmp"
    assert tmp.parent == final.parent


@pytest.mark.parametrize("month", [0, 13])
def test_bad_month_rejected(lake_root, month):
    with pytest.raises(ValueError, match="month must be 1..12"):
        partition_dir(lake_root, "bronze", "yellow", 2025, month)


def test_path_traversal_in_service_is_rejected(lake_root):
    with pytest.raises(ValueError, match="must not contain"):
        partition_dir(lake_root, "bronze", "../../etc", 2025, 1)


def test_layer_glob_is_recursive(lake_root):
    assert layer_glob(lake_root, "silver").endswith("silver/**/*.parquet")


def test_existing_partitions_and_bytes_on_an_empty_lake(lake_root):
    assert existing_partitions(lake_root, "bronze") == []
    assert layer_bytes(lake_root, "bronze") == 0


def test_existing_partitions_round_trips(lake_root):
    for service, year, month in [("yellow", 2025, 6), ("fhvhv", 2024, 12)]:
        path = partition_file(lake_root, "bronze", service, year, month)
        path.parent.mkdir(parents=True)
        path.write_bytes(b"x" * 10)
    assert existing_partitions(lake_root, "bronze") == [
        ("fhvhv", 2024, 12),
        ("yellow", 2025, 6),
    ]
    assert layer_bytes(lake_root, "bronze") == 20
