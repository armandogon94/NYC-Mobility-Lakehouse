"""Measure the scope's row count remotely and write ``reports/scale.json``.

This module is the reason the repo can claim a headline number honestly.
DuckDB's Parquet reader answers ``count(*)`` from footer metadata, so counting a
month transfers a few HTTP ranges without persisting a complete source file.
The measured total, per-partition breakdown, etag set, and git SHA land in one
JSON artifact, and ``06_report.py`` renders the README from that artifact.

**No other module in this repo may claim a row count.**
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import structlog

from cfg.schema import ScopeConfig, SourcesConfig
from ingestion.probe import ProbeResult, probe_all
from ingestion.urls import scope_urls
from lakehouse.runmeta import peak_rss_gb, run_meta, write_json
from lakehouse.session import session

log = structlog.get_logger(__name__)


class IncompleteMeasurementError(RuntimeError):
    """Raised when any requested partition lacks independent count evidence."""


@dataclass(frozen=True, slots=True)
class PartitionCount:
    """Measured row count for one ``(service, year, month)`` partition."""

    service: str
    year: int
    month: int
    url: str
    rows: int
    content_length: int | None = None
    etag: str | None = None


def _count_service_remote(urls: list[str], *, memory_limit: str, threads: int) -> dict[str, int]:
    """Count rows per file for one service in a single remote query.

    Uses ``filename=true`` so one query returns per-file counts, which keeps the
    request count down: one query over twelve files is far gentler on the WAF
    than twelve separate queries.

    Parameters
    ----------
    urls
        Explicit URL list, never a glob (gotcha G2).
    memory_limit
        DuckDB memory limit for the session.
    threads
        DuckDB thread count. 1 for remote reads.

    Returns
    -------
    dict
        Mapping of URL to row count.
    """
    url_list = ", ".join(f"'{u}'" for u in urls)
    sql = (
        "SELECT filename, count(*) AS rows "  # noqa: S608, url list is built from validated cfg
        f"FROM read_parquet([{url_list}], union_by_name=true, filename=true) "
        "GROUP BY filename"
    )
    with session(None, profile="remote", memory_limit=memory_limit, threads=threads) as con:
        rows = con.execute(sql).fetchall()
    return {str(filename): int(count) for filename, count in rows}


def _count_partition_local(sample_dir: Path, service: str) -> int:
    """Count rows in the committed sample for one service.

    Parameters
    ----------
    sample_dir
        ``data/sample``.
    service
        Service name.

    Returns
    -------
    int
        Row count.

    Raises
    ------
    IncompleteMeasurementError
        If the committed sample file is absent or cannot return a count.
    """
    path = sample_dir / f"{service}_sample.parquet"
    if not path.exists():
        raise IncompleteMeasurementError(f"missing sample partition: {path}")
    with session(None, profile="local", threads=2) as con:
        result = con.execute("SELECT count(*) FROM read_parquet(?)", [str(path)]).fetchone()
    if result is None:
        raise IncompleteMeasurementError(f"row count missing for sample partition: {path}")
    return int(result[0])


def measure_scope(
    scope: ScopeConfig,
    sources: SourcesConfig,
    *,
    sample_dir: Path,
    memory_limit: str = "16GB",
    probe: bool = True,
) -> dict[str, Any]:
    """Measure every partition in a scope and return the ``scale.json`` payload.

    Parameters
    ----------
    scope
        Validated scope config.
    sources
        Validated ``cfg/sources.yaml``.
    sample_dir
        ``data/sample``, used when ``scope.source == "sample"``.
    memory_limit
        DuckDB memory limit.
    probe
        HEAD every URL first to record byte length and etag. Costs one request
        per file; skip it when the WAF has already been provoked. The etag set
        is what pins a published number to a specific upstream revision, so
        skipping it is recorded in the artifact.

    Returns
    -------
    dict
        The payload written to ``reports/scale.json``.
    """
    started = time.perf_counter()
    triples = scope_urls(sources, scope)

    counts: list[PartitionCount] = []

    if scope.source == "sample":
        for service, year, month, url in triples:
            counts.append(
                PartitionCount(
                    service=service,
                    year=year,
                    month=month,
                    url=f"data/sample/{service}_sample.parquet",
                    rows=_count_partition_local(sample_dir, service),
                )
            )
            del url
    else:
        probes: dict[str, ProbeResult] = {}
        if probe:
            results = probe_all([t[3] for t in triples], sleep_s=scope.http_sleep_s)
            probes = {r.url: r for r in results}
            missing = [r.url for r in results if not r.ok]
            if missing:
                raise IncompleteMeasurementError(
                    "probe failed for requested partition(s): " + ", ".join(missing)
                )

        by_service: dict[str, list[str]] = {}
        for service, _year, _month, url in triples:
            if probe and url in probes and not probes[url].ok:
                continue
            by_service.setdefault(service, []).append(url)

        per_url: dict[str, int] = {}
        for service, urls in by_service.items():
            log.info("counting_remote", service=service, files=len(urls))
            per_url.update(
                _count_service_remote(urls, memory_limit=memory_limit, threads=scope.remote_threads)
            )

        for service, year, month, url in triples:
            result = probes.get(url)
            if url not in per_url:
                raise IncompleteMeasurementError(f"row count missing for requested URL: {url}")
            counts.append(
                PartitionCount(
                    service=service,
                    year=year,
                    month=month,
                    url=url,
                    rows=per_url[url],
                    content_length=result.content_length if result else None,
                    etag=result.etag if result else None,
                )
            )

    elapsed = time.perf_counter() - started
    total = sum(c.rows for c in counts)
    per_service = {
        service: sum(c.rows for c in counts if c.service == service) for service in scope.services
    }
    if scope.source == "sample":
        source_bytes: int | None = 0
    elif counts and all(c.content_length is not None for c in counts):
        source_bytes = sum(int(c.content_length) for c in counts if c.content_length is not None)
    else:
        source_bytes = None

    payload: dict[str, Any] = {
        "run_meta": run_meta(
            scope.name,
            "count",
            probe=probe,
            remote_threads=scope.remote_threads,
            memory_limit=memory_limit,
            services=list(scope.services),
            months=list(scope.months),
        ),
        "scope": {
            "name": scope.name,
            "description": scope.description,
            "source": scope.source,
            "services": list(scope.services),
            "months": list(scope.months),
            "n_files": scope.n_files,
        },
        "total_rows": total,
        "rows_by_service": per_service,
        "files_measured": len(counts),
        "files_requested": len(counts),
        "measurement_complete": len(counts) == len(triples),
        "source_bytes": source_bytes,
        "wall_seconds": round(elapsed, 3),
        "peak_rss_gb": round(peak_rss_gb(), 4),
        "etags": sorted({c.etag for c in counts if c.etag}),
        "partitions": [asdict(c) for c in counts],
    }
    log.info(
        "scale_measured",
        scope=scope.name,
        total_rows=total,
        files=len(counts),
        wall_seconds=round(elapsed, 2),
        peak_rss_gb=round(payload["peak_rss_gb"], 3),
    )
    return payload


def write_scale(payload: dict[str, Any], reports_dir: Path) -> tuple[Path, Path]:
    """Persist the payload to ``reports/scale.json`` and a per-scope artifact.

    Two files, because the two questions differ. ``scale_<scope>.json`` accumulates
    one file per scope ever measured, so the README can show a scope table without
    a stale number being silently overwritten. ``scale.json`` is the most recent
    measurement and is the file ``scripts/check_numbers.py`` and ``docs-drift.yml``
    treat as canonical.

    Parameters
    ----------
    payload
        Output of :func:`measure_scope`.
    reports_dir
        ``reports/``.

    Returns
    -------
    tuple of (pathlib.Path, pathlib.Path)
        The canonical path and the per-scope path.
    """
    if payload.get("measurement_complete") is not True:
        raise IncompleteMeasurementError("refusing to publish an incomplete scale measurement")
    if payload.get("files_measured") != payload.get("files_requested"):
        raise IncompleteMeasurementError(
            "refusing to publish scale: measured and requested file counts differ"
        )
    scope_name = str(payload["scope"]["name"])
    canonical = write_json(reports_dir / "scale.json", payload)
    per_scope = write_json(reports_dir / f"scale_{scope_name}.json", payload)
    return canonical, per_scope
