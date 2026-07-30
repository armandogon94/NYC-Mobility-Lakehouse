"""A monthly sensor that finds new, restated, failed, or physically missing partitions.

Rate-shaped like every other remote loop in this repository: the sensor probes with
the scope's configured spacing and does nothing when every etag matches, every
manifest state is terminal, and every partition parquet is present (ADR-0003). A
sensor that polls a rate-limited host on a tight interval is a way to get banned,
not a way to stay current.
"""

from __future__ import annotations

from dagster import DefaultSensorStatus, RunRequest, SensorEvaluationContext, SkipReason, sensor

from ingestion.manifest import Manifest, ManifestRow
from ingestion.probe import probe_all
from ingestion.urls import build_url
from lakehouse.layout import partition_file
from lakehouse.session import session
from orchestration.assets_ingest import bronze_partition
from orchestration.resources import LakehouseResource

#: Once a day. The upstream feed publishes monthly with a ~2-month lag, so anything
#: more frequent is pure request volume against a host that rate-limits.
SENSOR_INTERVAL_SECONDS = 86_400


def _run_key_for_request(
    partition_key: str, existing: ManifestRow | None, observed_etag: str | None
) -> str | None:
    """Choose when Dagster may safely deduplicate a sensor request.

    A new partition or a new upstream etag is an immutable upstream version, so
    it gets a stable run key. Recovery from a failed state or missing parquet may
    need more than one attempt with the same etag; returning ``None`` prevents
    Dagster from suppressing that recovery as a duplicate of an earlier run.

    Parameters
    ----------
    partition_key
        Dagster multipartition key.
    existing
        Current manifest row, if any.
    observed_etag
        Etag returned by the current probe.

    Returns
    -------
    str or None
        Stable deduplication key for new/restated data, otherwise ``None``.
    """
    if existing is None:
        return f"{partition_key}-{observed_etag}"
    if observed_etag is not None and existing.etag is not None and observed_etag != existing.etag:
        return f"{partition_key}-{observed_etag}"
    return None


@sensor(
    target=bronze_partition,
    minimum_interval_seconds=SENSOR_INTERVAL_SECONDS,
    default_status=DefaultSensorStatus.STOPPED,
)
def new_or_restated_months(
    context: SensorEvaluationContext, lakehouse: LakehouseResource
) -> object:
    """Request a run for a partition that is new, changed, failed, or missing.

    Parameters
    ----------
    context
        Sensor evaluation context.
    lakehouse
        Resolved configuration.

    Returns
    -------
    object
        Run requests for changed partitions, or a :class:`SkipReason`.
    """
    settings = lakehouse.settings
    scope = lakehouse.scope
    if scope.source != "remote":
        return SkipReason(f"SCOPE={scope.name} is offline; nothing upstream to poll")

    requests: list[RunRequest] = []
    partitions = scope.partitions()
    urls = [build_url(lakehouse.sources, *partition) for partition in partitions]
    probes = probe_all(urls, sleep_s=scope.http_sleep_s)
    with session(settings.db_path, profile="local", threads=2, read_only=True) as con:
        manifest = Manifest(con)
        for (service, year, month), probe in zip(partitions, probes, strict=True):
            if not probe.ok:
                context.log.warning(f"{service} {year}-{month:02d}: HTTP {probe.status}")
                continue
            existing = manifest.get(service, year, month)
            should, reason = manifest.needs_landing(
                service,
                year,
                month,
                probe.etag,
                partition_exists=partition_file(
                    settings.lake_path, "bronze", service, year, month
                ).is_file(),
            )
            if should:
                key = f"{year}-{month:02d}-01|{service}"
                context.log.info(f"{key}: {reason}")
                requests.append(
                    RunRequest(
                        run_key=_run_key_for_request(key, existing, probe.etag),
                        partition_key=key,
                    )
                )

    return requests or SkipReason("every partition's etag matches the manifest")
