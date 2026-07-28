"""An ablation is only an ablation if exactly one arm is the control.

Each builder holds everything constant except the variable under test, so these
tests pin the invariants that make the deltas mean anything: one control per
ablation, the same query on both sides of a storage comparison, and a matched
pair (not two different query shapes) for the projection ablation. The A2/A3/A4
copies get a real DuckDB partition, because the two things worth proving about
them are that they clean up after themselves and that each copy really carries
the storage property its label claims.
"""

from __future__ import annotations

import pytest

from bench.ablations import (
    ABLATION_DIR,
    Ablation,
    a1_partition_pruning,
    a5_projection,
    a6_threads,
    storage_variants,
)
from bench.backends import Backend
from lakehouse.layout import partition_file

HIVE = Backend(
    name="local_parquet_hive",
    relation="read_parquet('lake/silver/**/*.parquet', hive_partitioning=true)",
    profile="local",
    threads=8,
    on_disk_bytes=1_000_000,
    touches_network=False,
)
FLAT = Backend(
    name="local_parquet_flat",
    relation="read_parquet('lake/silver_flat/*.parquet')",
    profile="local",
    threads=8,
    on_disk_bytes=1_100_000,
    touches_network=False,
)


def _controls(ablation: Ablation) -> list[str]:
    return [v.label for v in ablation.variants if v.is_control]


def test_a1_isolates_layout_by_measuring_the_same_query_on_both_sides():
    ablation = a1_partition_pruning(HIVE, FLAT)

    assert ablation.ablation_id == "a1_partition_pruning"
    assert {v.query for v in ablation.variants} == {"q2_partition_point"}
    assert len(_controls(ablation)) == 1


def test_a1_treats_the_flat_layout_as_the_control():
    ablation = a1_partition_pruning(HIVE, FLAT)
    control, variant = ablation.variants

    assert control.is_control and control.backend is FLAT
    assert not variant.is_control and variant.backend is HIVE


def test_a1_carries_both_footprints_so_the_table_can_show_the_cost_of_pruning():
    ablation = a1_partition_pruning(HIVE, FLAT)

    assert [v.on_disk_bytes for v in ablation.variants] == [1_100_000, 1_000_000]


def test_a5_compares_a_matched_pair_not_two_different_query_shapes():
    ablation = a5_projection(HIVE)

    assert [v.query for v in ablation.variants] == ["q9_projection_wide", "q10_projection_narrow"]
    assert _controls(ablation) == ["wide projection, 13 columns (control)"]


def test_a5_records_why_the_earlier_version_of_this_ablation_was_wrong():
    ablation = a5_projection(HIVE)

    assert "matched pair" in ablation.hypothesis.lower()
    assert "REGRESSION" in ablation.hypothesis, "the spurious result is documented, not deleted"


def test_a6_measures_one_arm_per_thread_count():
    ablation = a6_threads(HIVE, (1, 2, 4, 8, 10))

    assert [v.threads for v in ablation.variants] == [1, 2, 4, 8, 10]
    assert [v.label for v in ablation.variants] == [
        "threads=1",
        "threads=2",
        "threads=4",
        "threads=8",
        "threads=10",
    ]
    assert {v.query for v in ablation.variants} == {"q1_full_scan_agg"}


def test_a6_takes_the_first_point_in_the_grid_as_the_control():
    ablation = a6_threads(HIVE, (2, 4, 8))

    assert _controls(ablation) == ["threads=2"]


def test_a6_states_the_expected_flattening_before_anything_is_measured():
    ablation = a6_threads(HIVE, (1, 2))

    assert "not a result until measured" in ablation.hypothesis.lower()


@pytest.mark.parametrize(
    "ablation",
    [
        a1_partition_pruning(HIVE, FLAT),
        a5_projection(HIVE),
        a6_threads(HIVE, (1, 2, 4)),
    ],
    ids=lambda a: a.ablation_id,
)
def test_every_ablation_has_exactly_one_control_and_states_a_hypothesis(ablation):
    assert len(_controls(ablation)) == 1
    assert ablation.question.endswith("?")
    assert ablation.hypothesis.strip()
    assert ablation.lower_is_better is True


def test_variants_are_frozen_so_a_harness_cannot_rewrite_a_measured_arm():
    variant = a1_partition_pruning(HIVE, FLAT).variants[0]

    with pytest.raises(AttributeError):
        variant.label = "something else"


def _seed_silver_partition(con, lake_root):
    """Write a small, real silver partition for the A2/A3/A4 copies to read.

    ``pu_location_id`` deliberately lands out of order. ``(range * 37) % 500`` is a
    permutation of 0..499 because 37 and 500 are coprime, so the column holds the
    same values an ascending fixture would, in an order no A4 arm can inherit for
    free. With an already-ascending fixture the sorted copy reads back sorted
    whether or not the ORDER BY ran, which is the difference between testing the
    sort and testing ``range``.
    """
    destination = partition_file(lake_root, "silver", "yellow", 2025, 6)
    destination.parent.mkdir(parents=True, exist_ok=True)
    con.execute(
        f"COPY (SELECT (range * 37) % 500 AS pu_location_id, range * 1.5 AS total_amount "
        f"FROM range(500)) TO '{destination}' (FORMAT parquet)"
    )
    return destination


def _pu_location_ids(con, relation):
    return [row[0] for row in con.execute(f"SELECT pu_location_id FROM {relation}").fetchall()]


def test_storage_variants_builds_the_three_copy_based_ablations(con, lake_root):
    _seed_silver_partition(con, lake_root)

    with storage_variants(con, lake_root, threads=2) as ablations:
        assert set(ablations) == {"a2_compression", "a3_row_group_size", "a4_sort_within_partition"}
        assert [v.label for v in ablations["a2_compression"].variants] == [
            "zstd",
            "snappy",
            "uncompressed",
        ]
        assert _controls(ablations["a2_compression"]) == ["zstd"]
        # The middle row-group size is the control: the question is whether finer
        # or coarser groups move the needle query, not whether the smallest wins.
        assert _controls(ablations["a3_row_group_size"]) == ["row_group_size=1,000,000"]
        assert _controls(ablations["a4_sort_within_partition"]) == ["insertion order (control)"]


def test_storage_variants_measures_each_copy_on_disk(con, lake_root):
    _seed_silver_partition(con, lake_root)

    with storage_variants(con, lake_root, threads=2) as ablations:
        for ablation in ablations.values():
            for variant in ablation.variants:
                assert variant.on_disk_bytes and variant.on_disk_bytes > 0
                assert variant.backend.threads == 2
                assert variant.backend.touches_network is False


def test_the_needle_query_is_what_a3_and_a4_are_measured_with(con, lake_root):
    _seed_silver_partition(con, lake_root)

    with storage_variants(con, lake_root, threads=2) as ablations:
        assert {v.query for v in ablations["a3_row_group_size"].variants} == {"q8_needle"}
        assert {v.query for v in ablations["a4_sort_within_partition"].variants} == {"q8_needle"}
        assert {v.query for v in ablations["a2_compression"].variants} == {"q1_full_scan_agg"}


def test_the_copies_are_deleted_when_the_block_ends(con, lake_root):
    _seed_silver_partition(con, lake_root)

    scratch = lake_root / ABLATION_DIR

    with storage_variants(con, lake_root, threads=2):
        assert len(list(scratch.glob("*.parquet"))) == 8, "3 codecs + 3 row-group sizes + 2 sorts"

    assert not scratch.exists(), "a benchmark that fills the disk it measures is not a benchmark"


def test_the_copies_are_deleted_even_when_the_body_raises(con, lake_root):
    _seed_silver_partition(con, lake_root)
    scratch = lake_root / ABLATION_DIR

    with pytest.raises(RuntimeError, match="boom"), storage_variants(con, lake_root, threads=2):
        raise RuntimeError("boom")

    assert not scratch.exists()


def test_the_sorted_copy_is_sorted_and_the_control_copy_is_not(con, lake_root):
    """A4 compares clustering against no clustering, so both arms are checked.

    Asserting only that the sorted arm comes back ascending is not enough: it
    passes on any fixture that was already ascending. Reading the control too is
    what makes the assertion depend on the ORDER BY rather than on the seed.
    """
    _seed_silver_partition(con, lake_root)

    with storage_variants(con, lake_root, threads=2) as ablations:
        control, clustered = ablations["a4_sort_within_partition"].variants
        as_landed = _pu_location_ids(con, control.backend.relation)
        on_sort_key = _pu_location_ids(con, clustered.backend.relation)

    assert as_landed != sorted(as_landed), "the control arm must keep insertion order"
    assert on_sort_key == sorted(on_sort_key), "the variant arm must be clustered"
    assert sorted(as_landed) == on_sort_key, (
        "same rows, different order, or A4 measures two datasets"
    )
