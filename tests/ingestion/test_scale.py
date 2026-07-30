"""No other module in this repo may claim a row count, so this one is pinned.

The ci scope counts the committed fixture and opens no socket at all, which is
the path exercised here end to end. The remote path is exercised with the two
I/O boundaries replaced (``urlopen`` for the HEADs, the DuckDB session for the
footer counts) so that the parts worth testing stay real: which files a failed
probe removes from the count, how the per-file counts are joined back onto the
partition rows, and what the artifact ends up claiming.
"""

from __future__ import annotations

import json
import re
import urllib.request

import pytest

from cfg.schema import load_scope, load_sources
from ingestion import scale as scale_module
from ingestion.scale import IncompleteMeasurementError, measure_scope, write_scale

SAMPLE_ROWS_PER_SERVICE = 1000


def _ci_scope():
    return load_scope("ci")


def _remote_scope():
    # http_sleep_s=0: the pause is the WAF mitigation, not part of the logic.
    return load_scope("smoke").model_copy(update={"http_sleep_s": 0.0})


class _FakeHeadResponse:
    def __init__(self, status: int, headers: dict[str, str]) -> None:
        self.status = status
        self.headers = headers

    def __enter__(self) -> _FakeHeadResponse:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


class _FakeSession:
    """Stands in for a remote DuckDB session; answers count(*) from a canned map."""

    def __init__(self, rows_per_file: int) -> None:
        self._rows = rows_per_file
        self.queries: list[str] = []

    def __call__(self, *_args: object, **_kwargs: object) -> _FakeSession:
        return self

    def __enter__(self) -> _FakeSession:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def execute(self, sql: str) -> _FakeSession:
        self.queries.append(sql)
        self._last = re.findall(r"'(https://[^']+)'", sql)
        return self

    def fetchall(self) -> list[tuple[str, int]]:
        return [(url, self._rows) for url in self._last]


def test_the_ci_scope_counts_the_committed_fixture_without_a_socket(sample_dir):
    payload = measure_scope(_ci_scope(), load_sources(), sample_dir=sample_dir)

    assert payload["total_rows"] == 3 * SAMPLE_ROWS_PER_SERVICE
    assert payload["rows_by_service"] == {
        "yellow": SAMPLE_ROWS_PER_SERVICE,
        "green": SAMPLE_ROWS_PER_SERVICE,
        "fhvhv": SAMPLE_ROWS_PER_SERVICE,
    }
    assert payload["files_measured"] == 3
    assert payload["files_requested"] == 3


def test_the_sample_payload_points_at_the_fixture_not_at_cloudfront(sample_dir):
    payload = measure_scope(_ci_scope(), load_sources(), sample_dir=sample_dir)

    urls = [p["url"] for p in payload["partitions"]]
    assert urls == [
        "data/sample/yellow_sample.parquet",
        "data/sample/green_sample.parquet",
        "data/sample/fhvhv_sample.parquet",
    ]
    assert payload["etags"] == [], "a local fixture has no upstream revision"
    assert payload["source_bytes"] == 0


def test_a_missing_fixture_refuses_to_publish_an_incomplete_count(tmp_path):
    with pytest.raises(IncompleteMeasurementError, match="missing sample"):
        measure_scope(_ci_scope(), load_sources(), sample_dir=tmp_path)


def test_the_payload_records_the_scope_it_measured(sample_dir):
    scope = _ci_scope()

    payload = measure_scope(scope, load_sources(), sample_dir=sample_dir)

    assert payload["scope"]["name"] == "ci"
    assert payload["scope"]["source"] == "sample"
    assert payload["scope"]["n_files"] == scope.n_files
    assert payload["run_meta"]["stage"] == "count"
    assert payload["run_meta"]["scope"] == "ci"
    assert payload["wall_seconds"] >= 0.0
    assert payload["peak_rss_gb"] > 0.0


def test_the_remote_path_records_the_etag_of_every_file_it_counted(monkeypatch, tmp_path):
    scope = _remote_scope()
    etags = iter(['"e-yellow"', '"e-green"', '"e-fhvhv"'])
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda request, timeout=None: _FakeHeadResponse(
            200, {"Content-Length": "1024", "ETag": next(etags)}
        ),
    )
    monkeypatch.setattr(scale_module, "session", _FakeSession(rows_per_file=250))

    payload = measure_scope(scope, load_sources(), sample_dir=tmp_path)

    assert payload["total_rows"] == 3 * 250
    assert payload["etags"] == ["e-fhvhv", "e-green", "e-yellow"]
    assert payload["source_bytes"] == 3 * 1024


def test_a_file_the_probe_could_not_see_refuses_to_publish_a_partial_total(monkeypatch, tmp_path):
    scope = _remote_scope()
    statuses = iter([200, 403, 200])
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda request, timeout=None: _FakeHeadResponse(next(statuses), {"Content-Length": "8"}),
    )
    fake = _FakeSession(rows_per_file=100)
    monkeypatch.setattr(scale_module, "session", fake)

    with pytest.raises(IncompleteMeasurementError, match="probe failed"):
        measure_scope(scope, load_sources(), sample_dir=tmp_path)

    assert fake.queries == [], "no partial count should run after an incomplete probe"


def test_a_remote_count_missing_one_requested_url_refuses_to_publish(monkeypatch, tmp_path):
    scope = _remote_scope()
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda request, timeout=None: _FakeHeadResponse(200, {"Content-Length": "8"}),
    )
    fake = _FakeSession(rows_per_file=100)
    original_fetchall = fake.fetchall

    def incomplete_fetchall() -> list[tuple[str, int]]:
        return original_fetchall()[:-1]

    fake.fetchall = incomplete_fetchall  # type: ignore[method-assign]
    monkeypatch.setattr(scale_module, "session", fake)

    with pytest.raises(IncompleteMeasurementError, match="row count missing"):
        measure_scope(scope, load_sources(), sample_dir=tmp_path)


def test_skipping_the_probe_is_recorded_in_the_artifact(monkeypatch, tmp_path):
    scope = _remote_scope()
    monkeypatch.setattr(scale_module, "session", _FakeSession(rows_per_file=7))

    def explode(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("probe=False must issue no HEAD requests")

    monkeypatch.setattr(urllib.request, "urlopen", explode)

    payload = measure_scope(scope, load_sources(), sample_dir=tmp_path, probe=False)

    assert payload["run_meta"]["probe"] is False
    assert payload["etags"] == []
    assert payload["total_rows"] == 21


def test_one_query_counts_every_file_of_a_service(monkeypatch, tmp_path):
    scope = _remote_scope().model_copy(update={"months": ("2025-05", "2025-06")})
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda request, timeout=None: _FakeHeadResponse(200, {}),
    )
    fake = _FakeSession(rows_per_file=10)
    monkeypatch.setattr(scale_module, "session", fake)

    measure_scope(scope, load_sources(), sample_dir=tmp_path)

    assert len(fake.queries) == len(scope.services), "one query per service, not one per file"


def test_write_scale_publishes_both_the_canonical_and_the_per_scope_artifact(sample_dir, tmp_path):
    payload = measure_scope(_ci_scope(), load_sources(), sample_dir=sample_dir)

    canonical, per_scope = write_scale(payload, tmp_path)

    assert canonical == tmp_path / "scale.json"
    assert per_scope == tmp_path / "scale_ci.json"
    assert json.loads(canonical.read_text()) == json.loads(per_scope.read_text())


def test_a_second_scope_does_not_overwrite_the_first_ones_number(sample_dir, tmp_path):
    ci = measure_scope(_ci_scope(), load_sources(), sample_dir=sample_dir)
    write_scale(ci, tmp_path)
    other = dict(ci, scope=dict(ci["scope"], name="smoke"), total_rows=292903661)

    write_scale(other, tmp_path)

    assert json.loads((tmp_path / "scale_ci.json").read_text())["total_rows"] == 3000
    assert json.loads((tmp_path / "scale_smoke.json").read_text())["total_rows"] == 292903661
    assert json.loads((tmp_path / "scale.json").read_text())["total_rows"] == 292903661
