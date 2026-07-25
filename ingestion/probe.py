"""HEAD-probing the upstream host: availability, size, and etag drift.

A probe is the cheapest possible upstream question — it reads no data. It is
also the operation most likely to trip the CloudFront WAF, because 159 HEADs in
a tight loop is exactly the traffic shape the WAF penalises (gotcha G1). Every
probe loop in this repo therefore sleeps between requests and is bounded.

The etag is the incrementality primitive: an unchanged etag means the partition
is byte-identical upstream and must be skipped, and a changed etag means the
city restated the month and the partition must be re-landed.
"""

from __future__ import annotations

import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass

import structlog

log = structlog.get_logger(__name__)

_USER_AGENT = "nyc-mobility-lakehouse/0.1 (+https://github.com/armandogon94)"


@dataclass(frozen=True, slots=True)
class ProbeResult:
    """The outcome of one HEAD request.

    Attributes
    ----------
    url
        The URL probed.
    status
        HTTP status code, or 0 if the request never completed.
    content_length
        ``Content-Length`` in bytes, or ``None`` if absent.
    etag
        ``ETag`` with surrounding quotes stripped, or ``None``.
    last_modified
        ``Last-Modified`` header verbatim, or ``None``.
    error
        Error text when ``status`` is not 200.
    """

    url: str
    status: int
    content_length: int | None = None
    etag: str | None = None
    last_modified: str | None = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        """True when the upstream file exists and is fetchable."""
        return self.status == 200


def head(url: str, *, timeout: float = 20.0) -> ProbeResult:
    """Issue a single HEAD request.

    Parameters
    ----------
    url
        Absolute HTTPS URL.
    timeout
        Socket timeout in seconds.

    Returns
    -------
    ProbeResult
        Never raises for an HTTP-level failure; the failure is in the result.
        This keeps a 159-file probe loop from aborting on file 12.
    """
    request = urllib.request.Request(url, method="HEAD", headers={"User-Agent": _USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            headers = response.headers
            length = headers.get("Content-Length")
            etag = headers.get("ETag")
            return ProbeResult(
                url=url,
                status=int(response.status),
                content_length=int(length) if length is not None else None,
                etag=etag.strip('"') if etag else None,
                last_modified=headers.get("Last-Modified"),
            )
    except urllib.error.HTTPError as exc:
        return ProbeResult(url=url, status=int(exc.code), error=f"HTTP {exc.code}: {exc.reason}")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return ProbeResult(url=url, status=0, error=f"{type(exc).__name__}: {exc}")


def probe_all(
    urls: list[str],
    *,
    sleep_s: float = 5.0,
    sleep: Callable[[float], None] = time.sleep,
) -> list[ProbeResult]:
    """HEAD a list of URLs with a mandatory inter-request pause.

    Parameters
    ----------
    urls
        URLs to probe, in order.
    sleep_s
        Seconds to wait between requests. The default of 5 s is the measured
        mitigation for the WAF penalty box; lowering it is how a 159-file probe
        gets the client banned.
    sleep
        Injected for tests.

    Returns
    -------
    list of ProbeResult
        One result per URL, same order. Failures are reported, not raised.
    """
    results: list[ProbeResult] = []
    for index, url in enumerate(urls):
        if index > 0 and sleep_s > 0:
            sleep(sleep_s)
        result = head(url)
        log.info(
            "probe",
            url=url.rsplit("/", 1)[-1],
            status=result.status,
            bytes=result.content_length,
            etag=result.etag,
        )
        results.append(result)
    return results
