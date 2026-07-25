"""URL construction: no globs, zero-padded months, correct host.

Gotcha G2 is a measured failure: ``yellow_tripdata_2026-0{1,2,3}.parquet`` raises
``HTTP 0 Internal Server Error`` because CloudFront has no LIST operation. These
tests are the guard that keeps a convenience glob from being reintroduced.
"""

from __future__ import annotations

import pytest

from cfg.schema import load_scope, load_sources
from ingestion.urls import GLOB_METACHARACTERS, GlobInUrlError, build_url, build_urls, scope_urls

HOST = "d37ci6vzurychx.cloudfront.net"


@pytest.fixture(scope="module")
def sources():
    return load_sources()


def test_month_is_zero_padded(sources):
    url = build_url(sources, "yellow", 2025, 6)
    assert url.endswith("yellow_tripdata_2025-06.parquet")
    assert "2025-6." not in url


def test_url_points_at_the_cloudfront_asset_host(sources):
    # nyc.gov 403s non-browser user agents and must never be scraped; the
    # CloudFront pattern is hardcoded on purpose.
    assert build_url(sources, "fhvhv", 2025, 3).startswith(f"https://{HOST}/trip-data/")


@pytest.mark.parametrize("service", ["yellow", "green", "fhvhv"])
def test_no_glob_metacharacter_ever_reaches_a_url(sources, service):
    for year in (2022, 2025, 2026):
        for month in range(1, 13):
            url = build_url(sources, service, year, month)
            for meta in GLOB_METACHARACTERS:
                assert meta not in url, f"glob metacharacter {meta!r} in {url!r}"


def test_every_scope_produces_glob_free_urls(sources):
    for name in ("smoke", "dev", "full"):
        for _service, _year, _month, url in scope_urls(sources, load_scope(name)):
            assert not any(m in url for m in GLOB_METACHARACTERS)


def test_scope_urls_are_unique(sources):
    urls = [u for *_rest, u in scope_urls(sources, load_scope("full"))]
    assert len(urls) == len(set(urls)) == 159


def test_build_urls_preserves_order(sources):
    urls = build_urls(sources, "yellow", [(2025, 1), (2025, 2), (2024, 12)])
    assert [u.rsplit("_", 1)[-1] for u in urls] == [
        "2025-01.parquet",
        "2025-02.parquet",
        "2024-12.parquet",
    ]


@pytest.mark.parametrize("month", [0, 13, -1, 99])
def test_month_out_of_range_is_rejected(sources, month):
    with pytest.raises(ValueError, match="month must be 1..12"):
        build_url(sources, "yellow", 2025, month)


def test_unknown_service_is_rejected(sources):
    with pytest.raises(KeyError):
        build_url(sources, "purple", 2025, 6)


def test_a_glob_in_the_template_is_caught_loudly(sources):
    # Simulate the exact mistake: someone "optimises" the template into a brace
    # expansion. The failure must be named and immediate, not an HTTP 0 later.
    poisoned = sources.model_copy(
        update={
            "services": tuple(
                spec.model_copy(
                    update={"filename_template": "{service}_tripdata_{year}-{month:02d}*.parquet"}
                )
                if spec.service == "yellow"
                else spec
                for spec in sources.services
            )
        }
    )
    with pytest.raises(GlobInUrlError, match="glob metacharacter"):
        build_url(poisoned, "yellow", 2025, 6)
