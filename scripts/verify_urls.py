#!/usr/bin/env python
"""HEAD every URL in a scope: availability, byte length, and etag drift.

Run this **once** before a backfill, never in a loop. At ``--scope full`` it
issues 159 HEAD requests. Spec research observed a CloudFront WAF penalty after
roughly 50–60 rapid requests; that approximate threshold was not measured by a
recorded run in this repository — hence the mandatory ``--sleep``.

Usage
-----
::

    uv run python scripts/verify_urls.py --scope smoke --sleep 5
    uv run python scripts/verify_urls.py --scope full --sleep 5
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from cfg.schema import load_scope, load_sources
from ingestion.config import get_settings
from ingestion.manifest import Manifest
from ingestion.probe import probe_all
from ingestion.urls import scope_urls
from lakehouse.runmeta import configure_logging
from lakehouse.session import session


def main() -> int:
    """Probe a scope and report availability plus etag drift.

    Returns
    -------
    int
        0 when every file is available, 1 otherwise.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scope", default="smoke", choices=("ci", "smoke", "dev", "full"))
    parser.add_argument(
        "--sleep",
        type=float,
        default=5.0,
        help="seconds between HEADs. Lowering this is how a client gets 403-banned.",
    )
    args = parser.parse_args()

    configure_logging("WARNING")
    scope = load_scope(args.scope)
    if scope.source != "remote":
        print(f"SCOPE={scope.name} is offline (source={scope.source}); nothing to probe.")
        return 0

    sources = load_sources()
    triples = scope_urls(sources, scope)
    print(
        f"probing {len(triples)} URL(s) at SCOPE={scope.name}, {args.sleep}s apart "
        f"(~{len(triples) * args.sleep / 60:.1f} min)"
    )

    known: dict[tuple[str, int, int], str | None] = {}
    settings = get_settings()
    if settings.db_path.exists():
        with session(settings.db_path, profile="local", threads=2, read_only=True) as con:
            manifest = Manifest(con)
            for service, year, month, _url in triples:
                row = manifest.get(service, year, month)
                known[(service, year, month)] = row.etag if row else None

    results = probe_all([t[3] for t in triples], sleep_s=args.sleep)
    unavailable = 0
    drifted = 0
    print(f"\n{'partition':<22} {'status':>6} {'bytes':>13}  etag")
    for (service, year, month, _url), result in zip(triples, results, strict=True):
        label = f"{service} {year}-{month:02d}"
        print(f"{label:<22} {result.status:>6} {result.content_length or 0:>13,}  {result.etag}")
        if not result.ok:
            unavailable += 1
        previous = known.get((service, year, month))
        if previous and result.etag and previous != result.etag:
            drifted += 1
            print(f"{'':22} ETAG DRIFT: manifest={previous} upstream={result.etag} -> re-land")

    total_bytes = sum(r.content_length or 0 for r in results)
    print(
        f"\navailable {len(results) - unavailable}/{len(results)}, "
        f"{total_bytes / 1024**3:.2f} GB upstream, {drifted} etag drift(s)"
    )
    return 1 if unavailable else 0


if __name__ == "__main__":
    raise SystemExit(main())
