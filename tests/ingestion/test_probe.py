"""A probe loop must survive a bad file and must never hammer the WAF.

``head`` reports an HTTP-level failure in its result rather than raising, because
a 159-file probe loop that aborts on file 12 is useless. ``probe_all`` sleeps
between requests, which is the measured mitigation for the CloudFront penalty
box (gotcha G1). Both are exercised here against a fake ``urlopen``; the autouse
socket guard in conftest keeps the real host unreachable.
"""

from __future__ import annotations

import urllib.error
import urllib.request

from ingestion.probe import ProbeResult, head, probe_all

URL = "https://d37ci6vzurychx.cloudfront.net/trip-data/yellow_tripdata_2025-06.parquet"


class _FakeResponse:
    def __init__(self, status: int, headers: dict[str, str]) -> None:
        self.status = status
        self.headers = headers

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


def _responding(status: int, headers: dict[str, str], seen: list[str] | None = None):
    def fake_urlopen(request, timeout=None):
        if seen is not None:
            seen.append(request.full_url)
        return _FakeResponse(status, headers)

    return fake_urlopen


def _raising(exc: Exception):
    def fake_urlopen(request, timeout=None):
        raise exc

    return fake_urlopen


def test_head_reports_length_etag_and_last_modified(monkeypatch):
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        _responding(
            200,
            {
                "Content-Length": "512034141",
                "ETag": '"9a1f0c3d5e"',
                "Last-Modified": "Tue, 15 Jul 2025 09:12:33 GMT",
            },
        ),
    )

    result = head(URL)

    assert result.ok
    assert result.status == 200
    assert result.content_length == 512034141
    assert result.etag == "9a1f0c3d5e", "surrounding quotes are stripped"
    assert result.last_modified == "Tue, 15 Jul 2025 09:12:33 GMT"
    assert result.error is None


def test_head_issues_a_head_not_a_get(monkeypatch):
    captured: list[str] = []

    def fake_urlopen(request, timeout=None):
        captured.append(request.get_method())
        return _FakeResponse(200, {})

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    head(URL)

    assert captured == ["HEAD"], "a probe must read no data"


def test_head_reports_absent_headers_as_none_rather_than_zero(monkeypatch):
    monkeypatch.setattr(urllib.request, "urlopen", _responding(200, {}))

    result = head(URL)

    assert result.content_length is None
    assert result.etag is None
    assert result.last_modified is None


def test_head_turns_an_http_error_into_a_result_instead_of_raising(monkeypatch):
    error = urllib.error.HTTPError(URL, 403, "Forbidden", {}, None)
    monkeypatch.setattr(urllib.request, "urlopen", _raising(error))

    result = head(URL)

    assert result.status == 403
    assert not result.ok
    assert "403" in (result.error or "")


def test_head_turns_a_transport_failure_into_status_zero(monkeypatch):
    monkeypatch.setattr(urllib.request, "urlopen", _raising(urllib.error.URLError("dns is down")))

    result = head(URL)

    assert result.status == 0
    assert not result.ok
    assert "URLError" in (result.error or "")


def test_head_survives_a_timeout(monkeypatch):
    monkeypatch.setattr(urllib.request, "urlopen", _raising(TimeoutError("timed out")))

    result = head(URL)

    assert result.status == 0
    assert "TimeoutError" in (result.error or "")


def test_probe_all_sleeps_between_requests_but_not_before_the_first(monkeypatch):
    monkeypatch.setattr(urllib.request, "urlopen", _responding(200, {"Content-Length": "10"}))
    slept: list[float] = []

    results = probe_all([URL, URL, URL], sleep_s=5.0, sleep=slept.append)

    assert len(results) == 3
    assert slept == [5.0, 5.0], "n-1 pauses for n files"


def test_probe_all_preserves_input_order_including_failures(monkeypatch):
    seen: list[str] = []
    responses = iter(
        [
            _FakeResponse(200, {"ETag": '"aaa"'}),
            urllib.error.HTTPError(URL, 404, "Not Found", {}, None),
            _FakeResponse(200, {"ETag": '"ccc"'}),
        ]
    )

    def fake_urlopen(request, timeout=None):
        seen.append(request.full_url)
        nxt = next(responses)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    urls = [URL.replace("2025-06", f"2025-0{n}") for n in (4, 5, 6)]

    results = probe_all(urls, sleep_s=0.0)

    assert seen == urls
    assert [r.status for r in results] == [200, 404, 200]
    assert [r.etag for r in results] == ["aaa", None, "ccc"]


def test_probe_all_does_not_sleep_when_the_pause_is_disabled(monkeypatch):
    monkeypatch.setattr(urllib.request, "urlopen", _responding(200, {}))
    slept: list[float] = []

    probe_all([URL, URL], sleep_s=0.0, sleep=slept.append)

    assert slept == []


def test_probe_result_is_only_ok_on_200():
    assert ProbeResult(url=URL, status=200).ok
    assert not ProbeResult(url=URL, status=206).ok
    assert not ProbeResult(url=URL, status=0).ok
