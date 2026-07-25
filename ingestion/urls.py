"""URL construction for the upstream CloudFront asset host.

Gotcha G2, measured: **brace and wildcard globs do not work over HTTPS.**
``yellow_tripdata_2026-0{1,2,3}.parquet`` raises ``HTTP 0 Internal Server
Error`` because CloudFront exposes no LIST operation, so DuckDB cannot expand
the pattern. Every remote read in this repo is therefore handed an explicit,
Python-generated list of URLs.

``tests/ingestion/test_urls.py`` asserts that no ``{``, ``}``, ``*`` or ``?``
ever reaches a URL produced by this module.
"""

from __future__ import annotations

from cfg.schema import ScopeConfig, SourcesConfig

GLOB_METACHARACTERS: tuple[str, ...] = ("{", "}", "*", "?", "[", "]")


class GlobInUrlError(ValueError):
    """Raised when a constructed URL contains a glob metacharacter (gotcha G2)."""


def _assert_no_glob(url: str) -> str:
    """Reject any URL carrying a glob metacharacter.

    Parameters
    ----------
    url
        Candidate URL.

    Returns
    -------
    str
        The same URL, unchanged.

    Raises
    ------
    GlobInUrlError
        If the URL contains ``{``, ``}``, ``*``, ``?``, ``[`` or ``]``.
    """
    found = [ch for ch in GLOB_METACHARACTERS if ch in url]
    if found:
        raise GlobInUrlError(
            f"URL contains glob metacharacter(s) {found}: {url!r}. "
            "CloudFront has no LIST operation; HTTPS globs raise "
            "'HTTP 0 Internal Server Error' (gotcha G2). Pass an explicit list."
        )
    return url


def build_url(sources: SourcesConfig, service: str, year: int, month: int) -> str:
    """Build the URL for one ``(service, year, month)`` partition.

    Parameters
    ----------
    sources
        Validated ``cfg/sources.yaml``.
    service
        One of ``yellow``, ``green``, ``fhvhv``.
    year
        Four-digit year.
    month
        Month, 1–12. Zero-padded in the filename — the upstream host is strict.

    Returns
    -------
    str
        Fully qualified HTTPS URL.

    Raises
    ------
    ValueError
        If ``month`` is outside 1–12.
    """
    if not 1 <= month <= 12:
        raise ValueError(f"month must be 1..12, got {month}")
    spec = sources.by_service(service)
    filename = spec.filename_template.format(service=service, year=year, month=month)
    return _assert_no_glob(f"{sources.base_url}{filename}")


def build_urls(sources: SourcesConfig, service: str, months: list[tuple[int, int]]) -> list[str]:
    """Build URLs for several months of one service.

    Parameters
    ----------
    sources
        Validated ``cfg/sources.yaml``.
    service
        One of ``yellow``, ``green``, ``fhvhv``.
    months
        ``(year, month)`` pairs.

    Returns
    -------
    list of str
        One explicit URL per pair, in the order given.
    """
    return [build_url(sources, service, year, month) for year, month in months]


def scope_urls(sources: SourcesConfig, scope: ScopeConfig) -> list[tuple[str, int, int, str]]:
    """Enumerate every ``(service, year, month, url)`` in a scope.

    Parameters
    ----------
    sources
        Validated ``cfg/sources.yaml``.
    scope
        Validated ``cfg/scope_*.yaml``.

    Returns
    -------
    list of (str, int, int, str)
        One row per partition, service-major then chronological.
    """
    return [
        (service, year, month, build_url(sources, service, year, month))
        for service, year, month in scope.partitions()
    ]
