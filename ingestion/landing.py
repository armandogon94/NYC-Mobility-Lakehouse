"""Bronze landing: medallion layer 1, byte-faithful plus lineage columns.

Bronze does no cleaning. Ever. It adds three lineage columns (``_source_file``,
``_ingested_at``, ``_source_etag``) and otherwise preserves whatever the city
published, including the trips dated 2007-12 inside a 2025 file. Every dirtiness
rate this repo publishes is measurable *because* bronze kept the dirt.

Two properties are load-bearing and both are enforced here rather than assumed:

**Atomic publish.** The COPY writes ``part-0.parquet.tmp`` and the file is
published with :func:`os.replace`. No reader ever observes a torn Parquet file,
and a Ctrl-C leaves no partial file for the next run to trip over.

**Rate shaping.** ``http_sleep_s`` between files and ``max_files_per_run`` as a
hard cap. These exist because spec research observed an upstream WAF penalty
after roughly 50–60 rapid requests; that approximate threshold was not measured
by a recorded run in this repository (ADR-0003). A 159-file backfill is therefore
a sequence of bounded sessions by design, not by accident.
"""

from __future__ import annotations

import contextlib
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import duckdb
import structlog

from cfg.schema import ScopeConfig, SourcesConfig
from ingestion.manifest import Manifest, ManifestRow, State
from ingestion.probe import head
from ingestion.retry import RateLimitedError, with_retries
from ingestion.urls import build_url
from lakehouse.layout import partition_file, partition_tmp_file
from lakehouse.runmeta import git_sha, new_run_id

log = structlog.get_logger(__name__)

#: Parquet write options for bronze. zstd level 3 is the measured sweet spot
#: between size and write throughput; ablation A2 measures whether it matters.
BRONZE_COPY_OPTIONS = (
    "FORMAT parquet, COMPRESSION zstd, COMPRESSION_LEVEL 3, ROW_GROUP_SIZE 1000000"
)


@dataclass(frozen=True, slots=True)
class LandingResult:
    """Outcome of one partition landing attempt."""

    service: str
    year: int
    month: int
    state: State
    rows_landed: int
    bytes_written: int
    skipped_reason: str | None = None
    error: str | None = None

    @property
    def landed(self) -> bool:
        """True when this attempt actually wrote data."""
        return self.state is State.VERIFIED and self.rows_landed > 0


@dataclass(frozen=True, slots=True)
class RunSummary:
    """Aggregate outcome of a landing run.

    Attributes
    ----------
    results
        One entry per partition considered.
    rate_limited
        True when the run stopped early because the upstream WAF blocked it. The
        manifest means this costs one file, not the run.
    hit_file_cap
        True when ``max_files_per_run`` stopped the run cleanly.
    """

    results: tuple[LandingResult, ...]
    rate_limited: bool = False
    hit_file_cap: bool = False

    @property
    def rows_written(self) -> int:
        """Total rows written by this run. Zero on a no-change re-run."""
        return sum(r.rows_landed for r in self.results if r.landed)

    @property
    def partitions_touched(self) -> int:
        """Number of partitions this run actually wrote."""
        return sum(1 for r in self.results if r.landed)


def _remote_source_sql(url: str, etag: str | None) -> str:
    """Build the bronze SELECT for one remote file.

    Parameters
    ----------
    url
        Explicit URL, never a glob (gotcha G2).
    etag
        Upstream etag, recorded as a lineage column so a published row count can
        be pinned to a specific upstream revision.

    Returns
    -------
    str
        A SELECT statement adding the three lineage columns.
    """
    etag_literal = "NULL" if etag is None else f"'{etag}'"
    # url comes from cfg/sources.yaml via urls.build_url (glob-validated) and etag from
    # an HTTP response header. Neither is user input, and read_parquet does not accept a
    # bind parameter inside COPY, so interpolation is the only option available.
    sql = (
        "SELECT *, "  # noqa: S608
        f"'{url}' AS _source_file, "
        "now() AS _ingested_at, "
        f"{etag_literal} AS _source_etag "
        f"FROM read_parquet('{url}', union_by_name=true)"
    )
    return sql


def _sample_source_sql(sample_path: Path, service: str) -> str:
    """Build the bronze SELECT for the committed offline fixture.

    Parameters
    ----------
    sample_path
        Path to ``data/sample/<service>_sample.parquet``.
    service
        Service name, used only in the lineage column.

    Returns
    -------
    str
        A SELECT statement adding the three lineage columns.
    """
    # sample_path derives from a validated service enum, not from user input.
    sql = (
        "SELECT *, "  # noqa: S608
        f"'data/sample/{service}_sample.parquet' AS _source_file, "
        "now() AS _ingested_at, "
        "'committed-sample' AS _source_etag "
        f"FROM read_parquet('{sample_path}', union_by_name=true)"
    )
    return sql


def land_partition(
    con: duckdb.DuckDBPyConnection,
    lake_root: Path,
    *,
    service: str,
    year: int,
    month: int,
    source_sql: str,
    expected_rows: int,
) -> tuple[int, int]:
    """Materialise one partition into bronze, publishing it atomically.

    Parameters
    ----------
    con
        Configured DuckDB connection.
    lake_root
        Lake root.
    service, year, month
        Partition key.
    source_sql
        SELECT producing the rows plus the three lineage columns.
    expected_rows
        Independently counted source rows. The temporary output must match this
        value before it can replace the published partition.

    Returns
    -------
    tuple of (int, int)
        Rows landed and bytes written.
    """
    final = partition_file(lake_root, "bronze", service, year, month)
    tmp = partition_tmp_file(lake_root, "bronze", service, year, month)
    tmp.parent.mkdir(parents=True, exist_ok=True)
    if tmp.exists():
        tmp.unlink()

    try:
        con.execute(f"COPY ({source_sql}) TO '{tmp}' ({BRONZE_COPY_OPTIONS})")
        result = con.execute("SELECT count(*) FROM read_parquet(?)", [str(tmp)]).fetchone()
        if result is None:
            raise RuntimeError(f"{service} {year}-{month:02d}: landed file returned no row count")
        rows = int(result[0])
        if rows != expected_rows:
            raise RuntimeError(
                f"{service} {year}-{month:02d}: expected {expected_rows} rows from the "
                f"source, but the temporary bronze file contains {rows}"
            )
        size = tmp.stat().st_size
        os.replace(tmp, final)  # atomic publish; no torn file is ever observable
    except BaseException:
        # Includes KeyboardInterrupt on purpose: a Ctrl-C must not leave a
        # partial parquet behind. The landing loop asserts zero .tmp files.
        with contextlib.suppress(OSError):
            if tmp.exists():
                tmp.unlink()
        raise
    return rows, size


def land_scope(
    con: duckdb.DuckDBPyConnection,
    scope: ScopeConfig,
    sources: SourcesConfig,
    *,
    lake_root: Path,
    sample_dir: Path,
    force: bool = False,
    max_attempts: int = 8,
    sleep: Callable[[float], None] = time.sleep,
) -> RunSummary:
    """Land every partition in a scope that needs landing.

    Parameters
    ----------
    con
        Configured DuckDB connection on the lake catalogue.
    scope
        Validated scope config; supplies rate-shaping parameters.
    sources
        Validated ``cfg/sources.yaml``.
    lake_root
        Lake root.
    sample_dir
        ``data/sample``, used when ``scope.source == "sample"``.
    force
        Re-land partitions already VERIFIED.
    max_attempts
        Retry cap per partition.
    sleep
        Injected for tests.

    Returns
    -------
    RunSummary
        Per-partition outcomes plus the reason the run stopped.
    """
    manifest = Manifest(con)
    run_id = new_run_id()
    sha = git_sha()
    results: list[LandingResult] = []
    landed_this_run = 0
    rate_limited = False
    hit_cap = False

    for index, (service, year, month) in enumerate(scope.partitions()):
        if landed_this_run >= scope.max_files_per_run:
            hit_cap = True
            log.info(
                "max_files_per_run_reached",
                cap=scope.max_files_per_run,
                remaining=len(scope.partitions()) - index,
            )
            break

        url = build_url(sources, service, year, month)
        etag: str | None = None
        content_length: int | None = None
        existing = manifest.get(service, year, month)

        if scope.source == "remote":
            probe = head(url)
            if not probe.ok:
                verdict_reason = probe.error or f"HTTP {probe.status}"
                bronze_exists = partition_file(lake_root, "bronze", service, year, month).is_file()
                preserve_terminal = (
                    existing is not None
                    and existing.state in {State.VERIFIED, State.SKIPPED_UNCHANGED}
                    and bronze_exists
                )
                if probe.status == 403:
                    rate_limited = True
                    log.warning("waf_penalty_box", url=url, reason=verdict_reason)
                    if not preserve_terminal:
                        manifest.upsert(
                            _failed_row(
                                manifest, service, year, month, url, verdict_reason, run_id, sha
                            ),
                            validate=False,
                        )
                    results.append(
                        LandingResult(
                            service, year, month, State.FAILED, 0, 0, error=verdict_reason
                        )
                    )
                    break
                if not preserve_terminal:
                    manifest.upsert(
                        _failed_row(
                            manifest, service, year, month, url, verdict_reason, run_id, sha
                        ),
                        validate=False,
                    )
                results.append(
                    LandingResult(service, year, month, State.FAILED, 0, 0, error=verdict_reason)
                )
                continue
            etag, content_length = probe.etag, probe.content_length
        else:
            etag = "committed-sample"

        if existing is None:
            manifest.upsert(
                ManifestRow(
                    service=service,
                    year=year,
                    month=month,
                    url=url,
                    state=State.DISCOVERED,
                    etag=etag,
                    content_length=content_length,
                    run_id=run_id,
                    git_sha=sha,
                )
            )

        bronze_file_exists = partition_file(lake_root, "bronze", service, year, month).is_file()
        should_land, reason = manifest.needs_landing(
            service,
            year,
            month,
            etag,
            partition_exists=bronze_file_exists,
            force=force,
        )
        if not should_land:
            manifest.upsert(
                ManifestRow(
                    service=service,
                    year=year,
                    month=month,
                    url=url,
                    state=State.SKIPPED_UNCHANGED,
                    etag=etag,
                    content_length=content_length,
                    attempts=(existing.attempts if existing else 0),
                    run_id=run_id,
                    git_sha=sha,
                )
            )
            results.append(
                LandingResult(
                    service, year, month, State.SKIPPED_UNCHANGED, 0, 0, skipped_reason=reason
                )
            )
            log.info("partition_skipped", service=service, year=year, month=month, reason=reason)
            continue

        attempts = (existing.attempts if existing else 0) + 1
        manifest.upsert(
            ManifestRow(
                service=service,
                year=year,
                month=month,
                url=url,
                state=State.CLAIMED,
                etag=etag,
                content_length=content_length,
                attempts=attempts,
                run_id=run_id,
                git_sha=sha,
            ),
            validate=False,
        )

        if landed_this_run > 0 and scope.http_sleep_s > 0 and scope.source == "remote":
            sleep(scope.http_sleep_s)

        source_sql = (
            _remote_source_sql(url, etag)
            if scope.source == "remote"
            else _sample_source_sql(sample_dir / f"{service}_sample.parquet", service)
        )

        try:

            def count_and_land(
                source_sql_to_land: str = source_sql,
                service_to_land: str = service,
                year_to_land: int = year,
                month_to_land: int = month,
            ) -> tuple[int, int]:
                expected = con.execute(
                    f"SELECT count(*) FROM ({source_sql_to_land})"  # noqa: S608
                ).fetchone()
                if expected is None:
                    raise RuntimeError(
                        f"{service_to_land} {year_to_land}-{month_to_land:02d}: "
                        "source returned no expected row count"
                    )
                return land_partition(
                    con,
                    lake_root,
                    service=service_to_land,
                    year=year_to_land,
                    month=month_to_land,
                    source_sql=source_sql_to_land,
                    expected_rows=int(expected[0]),
                )

            rows, size = with_retries(
                count_and_land,
                max_attempts=max_attempts,
                sleep=sleep,
                label=f"land {service} {year}-{month:02d}",
            )
        except RateLimitedError as exc:
            rate_limited = True
            manifest.upsert(
                _failed_row(manifest, service, year, month, url, str(exc), run_id, sha),
                validate=False,
            )
            results.append(LandingResult(service, year, month, State.FAILED, 0, 0, error=str(exc)))
            log.warning("run_stopped_rate_limited", service=service, year=year, month=month)
            break
        except Exception as exc:
            manifest.upsert(
                _failed_row(manifest, service, year, month, url, str(exc), run_id, sha),
                validate=False,
            )
            results.append(LandingResult(service, year, month, State.FAILED, 0, 0, error=str(exc)))
            log.error("partition_failed", service=service, year=year, month=month, error=str(exc))
            continue

        manifest.upsert(
            ManifestRow(
                service=service,
                year=year,
                month=month,
                url=url,
                state=State.LANDED,
                etag=etag,
                content_length=content_length,
                rows_landed=rows,
                bytes_written=size,
                attempts=attempts,
                run_id=run_id,
                git_sha=sha,
            ),
            validate=False,
        )
        manifest.upsert(
            ManifestRow(
                service=service,
                year=year,
                month=month,
                url=url,
                state=State.VERIFIED,
                etag=etag,
                content_length=content_length,
                rows_expected=rows,
                rows_landed=rows,
                bytes_written=size,
                attempts=attempts,
                run_id=run_id,
                git_sha=sha,
            ),
            validate=False,
        )
        results.append(LandingResult(service, year, month, State.VERIFIED, rows, size))
        landed_this_run += 1
        log.info(
            "partition_landed",
            service=service,
            year=year,
            month=month,
            rows=rows,
            mib=round(size / 1024**2, 1),
        )

    return RunSummary(tuple(results), rate_limited=rate_limited, hit_file_cap=hit_cap)


def _failed_row(
    manifest: Manifest,
    service: str,
    year: int,
    month: int,
    url: str,
    error: str,
    run_id: str,
    sha: str,
) -> ManifestRow:
    """Build the FAILED manifest row for a partition, preserving attempt count.

    Parameters
    ----------
    manifest
        Manifest accessor, consulted for the current attempt count.
    service, year, month
        Partition key.
    url
        Upstream URL.
    error
        Failure text, recorded so a later session can see why.
    run_id, sha
        Run provenance.

    Returns
    -------
    ManifestRow
        A row in state ``FAILED``.
    """
    existing = manifest.get(service, year, month)
    return ManifestRow(
        service=service,
        year=year,
        month=month,
        url=url,
        state=State.FAILED,
        etag=existing.etag if existing else None,
        attempts=(existing.attempts if existing else 0) + 1,
        error=error[:500],
        run_id=run_id,
        git_sha=sha,
    )
