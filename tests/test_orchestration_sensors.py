"""Dagster sensor requests must not deduplicate recovery work."""

from ingestion.manifest import ManifestRow, State
from orchestration.sensors import _run_key_for_request

PARTITION_KEY = "2025-06-01|yellow"


def _row(state: State, etag: str | None = "etag-1") -> ManifestRow:
    return ManifestRow(
        service="yellow",
        year=2025,
        month=6,
        url="https://example.invalid/yellow.parquet",
        state=state,
        etag=etag,
    )


def test_new_partition_gets_a_stable_etag_run_key():
    assert _run_key_for_request(PARTITION_KEY, None, "etag-1") == f"{PARTITION_KEY}-etag-1"


def test_restatement_gets_a_new_stable_etag_run_key():
    assert _run_key_for_request(PARTITION_KEY, _row(State.VERIFIED), "etag-2") == (
        f"{PARTITION_KEY}-etag-2"
    )


def test_missing_file_recovery_with_unchanged_etag_is_not_deduplicated():
    assert _run_key_for_request(PARTITION_KEY, _row(State.SKIPPED_UNCHANGED), "etag-1") is None


def test_failed_partition_retry_with_unchanged_etag_is_not_deduplicated():
    assert _run_key_for_request(PARTITION_KEY, _row(State.FAILED), "etag-1") is None
