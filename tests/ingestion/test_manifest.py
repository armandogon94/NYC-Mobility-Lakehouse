"""The manifest state machine and the incrementality decision.

`needs_landing` is the whole of the repo's incrementality logic. If it is wrong,
Table 5's "re-run, no changes -> 0 rows written" row is a lie, so it gets the most
test attention in the file.
"""

from __future__ import annotations

import pytest

from ingestion.manifest import (
    IllegalTransitionError,
    Manifest,
    ManifestRow,
    State,
    assert_transition,
)

KEY = ("yellow", 2025, 6)
URL = "https://d37ci6vzurychx.cloudfront.net/trip-data/yellow_tripdata_2025-06.parquet"


def row(state, **kw):
    base = {"service": KEY[0], "year": KEY[1], "month": KEY[2], "url": URL, "state": state}
    base.update(kw)
    return ManifestRow(**base)


# ── state machine ────────────────────────────────────────────────────────────
def test_new_partition_may_enter_as_discovered():
    assert_transition(None, State.DISCOVERED)


def test_new_partition_may_enter_as_failed():
    # Regression: the very first HEAD can land in the CloudFront WAF penalty box.
    # That outcome must be RECORDABLE, or the run crashes instead of resuming.
    # This actually happened on 2026-07-25 and crashed a smoke ingest.
    assert_transition(None, State.FAILED)


def test_new_partition_may_not_enter_as_verified():
    with pytest.raises(IllegalTransitionError, match="DISCOVERED or FAILED"):
        assert_transition(None, State.VERIFIED)


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (State.DISCOVERED, State.CLAIMED),
        (State.DISCOVERED, State.SKIPPED_UNCHANGED),
        (State.CLAIMED, State.LANDED),
        (State.CLAIMED, State.FAILED),
        (State.LANDED, State.VERIFIED),
        (State.FAILED, State.CLAIMED),
        (State.VERIFIED, State.CLAIMED),
        # A present partition may be skipped on every consecutive no-change run.
        (State.SKIPPED_UNCHANGED, State.SKIPPED_UNCHANGED),
    ],
)
def test_legal_transitions(current, target):
    assert_transition(current, target)


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (State.DISCOVERED, State.VERIFIED),
        (State.DISCOVERED, State.LANDED),
        (State.CLAIMED, State.VERIFIED),
        (State.SKIPPED_UNCHANGED, State.VERIFIED),
    ],
)
def test_illegal_transitions_are_named(current, target):
    with pytest.raises(IllegalTransitionError, match="not a legal transition"):
        assert_transition(current, target)


# ── upsert / read ────────────────────────────────────────────────────────────
def test_upsert_then_get_round_trips(con):
    m = Manifest(con)
    m.upsert(row(State.DISCOVERED, etag="abc", content_length=123))
    got = m.get(*KEY)
    assert got is not None
    assert got.state is State.DISCOVERED
    assert got.etag == "abc"
    assert got.content_length == 123


def test_get_returns_none_for_unknown_partition(con):
    assert Manifest(con).get("green", 1999, 1) is None


def test_upsert_is_an_upsert_not_an_insert(con):
    m = Manifest(con)
    m.upsert(row(State.DISCOVERED, etag="abc"))
    m.upsert(row(State.CLAIMED, etag="abc", attempts=1))
    m.upsert(row(State.LANDED, etag="abc", rows_landed=10, bytes_written=99, attempts=1))
    assert con.execute("SELECT count(*) FROM meta._ingest_manifest").fetchone()[0] == 1
    got = m.get(*KEY)
    assert got.state is State.LANDED
    assert got.rows_landed == 10


def test_rows_landed_survives_a_later_state_only_update(con):
    m = Manifest(con)
    m.upsert(row(State.DISCOVERED))
    m.upsert(row(State.CLAIMED))
    m.upsert(row(State.LANDED, rows_landed=42, bytes_written=7))
    m.upsert(row(State.VERIFIED))
    got = m.get(*KEY)
    assert got.rows_landed == 42, "coalesce() must not erase a measured count"
    assert got.bytes_written == 7


# ── incrementality: the decision that makes Table 5 true ─────────────────────
def test_unseen_partition_needs_landing(con):
    land, reason = Manifest(con).needs_landing(*KEY, "etag-1", partition_exists=False)
    assert land is True
    assert "never landed" in reason


def test_verified_partition_with_unchanged_etag_is_skipped(con):
    m = Manifest(con)
    m.upsert(row(State.DISCOVERED, etag="etag-1"))
    m.upsert(row(State.CLAIMED, etag="etag-1"))
    m.upsert(row(State.LANDED, etag="etag-1", rows_landed=5))
    m.upsert(row(State.VERIFIED, etag="etag-1", rows_landed=5))
    land, reason = m.needs_landing(*KEY, "etag-1", partition_exists=True)
    assert land is False
    assert "unchanged" in reason


def test_etag_change_forces_a_re_land(con):
    m = Manifest(con)
    m.upsert(row(State.DISCOVERED, etag="etag-1"))
    m.upsert(row(State.CLAIMED, etag="etag-1"))
    m.upsert(row(State.LANDED, etag="etag-1", rows_landed=5))
    m.upsert(row(State.VERIFIED, etag="etag-1", rows_landed=5))
    land, reason = m.needs_landing(*KEY, "etag-2", partition_exists=True)
    assert land is True
    assert "restatement" in reason


def test_etag_change_forces_a_re_land_from_skipped_unchanged(con):
    m = Manifest(con)
    m.upsert(row(State.DISCOVERED, etag="etag-1"))
    m.upsert(row(State.CLAIMED, etag="etag-1"))
    m.upsert(row(State.LANDED, etag="etag-1", rows_landed=5))
    m.upsert(row(State.VERIFIED, etag="etag-1", rows_landed=5))
    m.upsert(row(State.SKIPPED_UNCHANGED, etag="etag-1"))

    land, reason = m.needs_landing(*KEY, "etag-2", partition_exists=True)

    assert land is True
    assert reason == "etag changed upstream (etag-1 -> etag-2): city restatement"


def test_etag_change_reason_wins_when_terminal_parquet_is_also_missing(con):
    m = Manifest(con)
    m.upsert(row(State.DISCOVERED, etag="etag-1"))
    m.upsert(row(State.CLAIMED, etag="etag-1"))
    m.upsert(row(State.LANDED, etag="etag-1", rows_landed=5))
    m.upsert(row(State.VERIFIED, etag="etag-1", rows_landed=5))

    land, reason = m.needs_landing(*KEY, "etag-2", partition_exists=False)

    assert land is True
    assert reason == "etag changed upstream (etag-1 -> etag-2): city restatement"


def test_failed_partition_is_retried(con):
    m = Manifest(con)
    m.upsert(row(State.FAILED, error="HTTP 403"), validate=False)
    land, reason = m.needs_landing(*KEY, "etag-1", partition_exists=False)
    assert land is True
    assert "FAILED" in reason


def test_force_overrides_a_clean_skip(con):
    m = Manifest(con)
    m.upsert(row(State.DISCOVERED, etag="e"))
    m.upsert(row(State.CLAIMED, etag="e"))
    m.upsert(row(State.LANDED, etag="e", rows_landed=1))
    m.upsert(row(State.VERIFIED, etag="e", rows_landed=1))
    land, reason = m.needs_landing(*KEY, "e", partition_exists=True, force=True)
    assert land is True
    assert "--force" in reason


def test_no_etag_on_either_side_cannot_prove_unchanged(con):
    m = Manifest(con)
    m.upsert(row(State.DISCOVERED))
    m.upsert(row(State.CLAIMED))
    m.upsert(row(State.LANDED, rows_landed=1))
    m.upsert(row(State.VERIFIED, rows_landed=1))
    land, reason = m.needs_landing(*KEY, None, partition_exists=True)
    assert land is True, "absence of evidence is not evidence of sameness"
    assert "cannot prove" in reason


def test_no_etag_reason_wins_when_terminal_parquet_is_also_missing(con):
    m = Manifest(con)
    m.upsert(row(State.DISCOVERED))
    m.upsert(row(State.CLAIMED))
    m.upsert(row(State.LANDED, rows_landed=1))
    m.upsert(row(State.VERIFIED, rows_landed=1))

    land, reason = m.needs_landing(*KEY, None, partition_exists=False)

    assert land is True
    assert reason == "etag missing on one or both sides; cannot prove the file is unchanged"


@pytest.mark.parametrize(
    ("recorded", "observed"),
    [("etag-1", None), (None, "etag-1")],
)
def test_one_missing_etag_cannot_prove_unchanged(con, recorded, observed):
    m = Manifest(con)
    m.upsert(row(State.DISCOVERED, etag=recorded))
    m.upsert(row(State.CLAIMED, etag=recorded))
    m.upsert(row(State.LANDED, etag=recorded, rows_landed=1))
    m.upsert(row(State.VERIFIED, etag=recorded, rows_landed=1))

    land, reason = m.needs_landing(*KEY, observed, partition_exists=True)

    assert land is True
    assert "cannot prove" in reason


# ── reporting helpers ────────────────────────────────────────────────────────
def test_state_counts_aggregates(con):
    m = Manifest(con)
    m.upsert(row(State.DISCOVERED))
    m.upsert(ManifestRow("green", 2025, 6, URL, State.DISCOVERED))
    m.upsert(ManifestRow("fhvhv", 2025, 6, URL, State.FAILED), validate=False)
    assert m.state_counts() == {"DISCOVERED": 2, "FAILED": 1}


def test_orphan_tmp_files_empty_on_a_clean_lake(lake_root, con):
    assert Manifest(con).orphan_tmp_files(lake_root) == []


def test_orphan_tmp_files_finds_a_torn_write(lake_root, con):
    part = lake_root / "bronze" / "service=yellow" / "year=2025" / "month=06"
    part.mkdir(parents=True)
    (part / "part-0.parquet.tmp").write_bytes(b"partial")
    assert len(Manifest(con).orphan_tmp_files(lake_root)) == 1
