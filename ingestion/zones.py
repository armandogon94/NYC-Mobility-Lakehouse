"""Fetch and checksum-assert the 265-row TLC zone dimension.

This is the one dataset the repo legitimately commits: 12,331 bytes, 265 rows,
public NYC government data, and required by every join in the marts. Committing
it is what makes ``dbt build --target ci`` work offline.

The fetch is guarded by a sha256 assertion. If the city republishes the file with
different content, the assertion fails loudly rather than silently changing every
borough rollup in the repo.
"""

from __future__ import annotations

import hashlib
import urllib.request
from pathlib import Path

import structlog

from cfg.schema import SourcesConfig

log = structlog.get_logger(__name__)

_USER_AGENT = "nyc-mobility-lakehouse/0.1 (+https://github.com/armandogon94)"


class ZoneChecksumError(RuntimeError):
    """Raised when the fetched zone lookup does not match the pinned sha256."""


def sha256_file(path: Path) -> str:
    """Compute the sha256 of a file.

    Parameters
    ----------
    path
        File to hash.

    Returns
    -------
    str
        Lowercase hex digest.
    """
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fetch_zone_lookup(sources: SourcesConfig, dest: Path, *, timeout: float = 30.0) -> Path:
    """Download ``taxi_zone_lookup.csv`` unless the local copy already matches.

    Idempotent by checksum: a second call performs no network I/O at all, which
    is what lets ``make bootstrap`` be a safe no-op in a loop.

    Parameters
    ----------
    sources
        Validated ``cfg/sources.yaml`` carrying the URL, byte length and sha256.
    dest
        Destination path, normally ``dbt/seeds/taxi_zones.csv``.
    timeout
        Socket timeout in seconds.

    Returns
    -------
    pathlib.Path
        The destination path.

    Raises
    ------
    ZoneChecksumError
        If the downloaded bytes do not match the pinned length or digest.
    """
    if dest.exists() and sha256_file(dest) == sources.zone_lookup_sha256:
        log.info("zone_lookup_already_current", path=str(dest))
        return dest

    dest.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(sources.zone_lookup_url, headers={"User-Agent": _USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = response.read()

    if len(payload) != sources.zone_lookup_bytes:
        raise ZoneChecksumError(
            f"zone lookup byte length changed: expected {sources.zone_lookup_bytes}, "
            f"got {len(payload)}. The city may have republished the dimension — verify "
            "the new file by hand and update cfg/sources.yaml in its own commit."
        )
    digest = hashlib.sha256(payload).hexdigest()
    if digest != sources.zone_lookup_sha256:
        raise ZoneChecksumError(
            f"zone lookup sha256 changed: expected {sources.zone_lookup_sha256}, got {digest}"
        )

    tmp = dest.with_name(dest.name + ".tmp")
    tmp.write_bytes(payload)
    tmp.replace(dest)
    log.info("zone_lookup_fetched", path=str(dest), bytes=len(payload), sha256=digest)
    return dest
