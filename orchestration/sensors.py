"""A monthly sensor that HEADs for new months and materialises only what changed.

Rate-shaped like every other remote loop in this repository: the sensor probes with
the scope's configured spacing and does nothing at all when every etag matches
(ADR-0003). A sensor that polls a rate-limited host on a tight interval is a way to
get banned, not a way to stay current.
"""

from __future__ import annotations

from dagster import DefaultSensorStatus, RunRequest, SensorEvaluationContext, SkipReason, sensor

from ingestion.manifest import Manifest
from ingestion.probe import head
from ingestion.urls import build_url
from lakehouse.session import session
from orchestration.assets_ingest import bronze_partition
from orchestration.resources import LakehouseResource

#: Once a day. The upstream feed publishes monthly with a ~2-month lag, so anything
#: more frequent is pure request volume against a host that rate-limits.
SENSOR_INTERVAL_SECONDS = 86_400


@sensor(
    target=bronze_partition,
    minimum_interval_seconds=SENSOR_INTERVAL_SECONDS,
    default_status=DefaultSensorStatus.STOPPED,
)
def new_or_restated_months(
    context: SensorEvaluationContext, lakehouse: LakehouseResource
) -> object:
    """Request a run for any partition that is new or whose etag changed upstream.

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
    with session(settings.db_path, profile="local", threads=2, read_only=True) as con:
        manifest = Manifest(con)
        for service, year, month in scope.partitions():
            url = build_url(lakehouse.sources, service, year, month)
            probe = head(url)
            if not probe.ok:
                context.log.warning(f"{service} {year}-{month:02d}: HTTP {probe.status}")
                continue
            should, reason = manifest.needs_landing(service, year, month, probe.etag)
            if should:
                key = f"{year}-{month:02d}-01|{service}"
                context.log.info(f"{key}: {reason}")
                requests.append(RunRequest(run_key=f"{key}-{probe.etag}", partition_key=key))

    return requests or SkipReason("every partition's etag matches the manifest")
