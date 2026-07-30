"""bytes_read is what separates this benchmark from a stopwatch.

The one invariant that matters more than the parsing: a measurement the profiler
did not report comes back as ``None``, never as 0. A 0 in the bytes-read column
would be a false claim that pruning fired. DuckDB's profiling JSON has changed
shape across minor versions, so the walk probes keys rather than assuming them,
and these tests cover both shapes plus the two unusable-file paths. The last test
runs the profiler for real, so a rename upstream fails the build instead of
quietly emptying the column.
"""

from __future__ import annotations

import json

from bench.profile import disable_profiling, enable_profiling, measure_bytes_read, read_profile


def test_a_missing_profile_reports_absent_not_zero(tmp_path):
    assert read_profile(tmp_path / "never_written.json") == {
        "bytes_read": None,
        "rows_scanned": None,
    }


def test_an_unparseable_profile_reports_absent_not_zero(tmp_path):
    path = tmp_path / "truncated.json"
    path.write_text('{"children": [', encoding="utf-8")

    assert read_profile(path) == {"bytes_read": None, "rows_scanned": None}


def test_a_profile_without_byte_counters_reports_none_rather_than_zero(tmp_path):
    path = tmp_path / "profile.json"
    path.write_text(json.dumps({"operator_type": "PROJECTION", "children": []}), encoding="utf-8")

    assert read_profile(path)["bytes_read"] is None


def test_numeric_byte_counters_are_summed_across_the_whole_tree(tmp_path):
    path = tmp_path / "profile.json"
    path.write_text(
        json.dumps(
            {
                "operator_cardinality": 1200,
                "children": [
                    {"bytes_scanned": 1000, "children": []},
                    {"children": [{"total_bytes_read": 500}]},
                ],
            }
        ),
        encoding="utf-8",
    )

    assert read_profile(path) == {"bytes_read": 1500, "rows_scanned": 1200}


def test_string_byte_counters_under_extra_info_are_read_too(tmp_path):
    path = tmp_path / "profile.json"
    path.write_text(
        json.dumps({"children": [{"extra_info": {"bytes_read": "2048"}}]}),
        encoding="utf-8",
    )

    assert read_profile(path)["bytes_read"] == 2048


def test_zero_and_non_numeric_counters_are_ignored(tmp_path):
    path = tmp_path / "profile.json"
    path.write_text(
        json.dumps(
            {
                "bytes_scanned": 0,
                "children": [{"extra_info": {"bytes_read": "n/a"}}],
            }
        ),
        encoding="utf-8",
    )

    assert read_profile(path)["bytes_read"] is None


def test_rows_scanned_falls_back_to_cardinality(tmp_path):
    path = tmp_path / "profile.json"
    path.write_text(json.dumps({"cardinality": 77}), encoding="utf-8")

    assert read_profile(path)["rows_scanned"] == 77


def test_rows_scanned_prefers_duckdb_cumulative_scan_counter(tmp_path):
    path = tmp_path / "profile.json"
    path.write_text(
        json.dumps(
            {
                "cumulative_rows_scanned": 1234,
                "operator_cardinality": 1,
                "children": [{"operator_rows_scanned": 1234}],
            }
        ),
        encoding="utf-8",
    )

    assert read_profile(path)["rows_scanned"] == 1234


def test_rows_scanned_is_none_when_the_profiler_reports_neither_key(tmp_path):
    path = tmp_path / "profile.json"
    path.write_text(json.dumps({"result": "ok"}), encoding="utf-8")

    assert read_profile(path)["rows_scanned"] is None


def test_a_real_duckdb_profile_yields_a_byte_count(con, tmp_path):
    """The one test here that reads DuckDB's own JSON rather than a fixture.

    Every other parse test above feeds ``read_profile`` a shape written by hand,
    so all of them keep passing if DuckDB renames its counters and the published
    bytes-read column silently degrades to "unavailable" for every query. Only a
    real profile can catch that, which makes this the canary for ``_BYTE_KEYS``.
    """
    parquet = tmp_path / "scan_me.parquet"
    con.execute(
        f"COPY (SELECT range AS n, repeat('x', 64) AS pad FROM range(50000)) "
        f"TO '{parquet}' (FORMAT parquet)"
    )
    scratch = tmp_path / "profiles" / "q.json"

    counters = measure_bytes_read(con, f"SELECT sum(n) FROM read_parquet('{parquet}')", scratch)

    assert scratch.exists(), "the profiler wrote where it was told to"
    assert counters["bytes_read"] is not None, (
        "DuckDB reported no counter this module recognises; _BYTE_KEYS has gone stale "
        "and Table 2's bytes-read column would publish as unavailable"
    )
    assert counters["bytes_read"] > 0


def test_profiling_is_turned_off_again_so_the_timed_repeats_are_clean(con, tmp_path):
    scratch = tmp_path / "q.json"
    enable_profiling(con, scratch)
    con.execute("SELECT 1").fetchall()
    disable_profiling(con)
    scratch.unlink()

    con.execute("SELECT 2").fetchall()

    assert not scratch.exists(), "a disabled profiler must not keep writing"
