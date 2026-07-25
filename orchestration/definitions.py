"""The Dagster entry point. If this whole package is DELETED, `make all` still works.

That is asserted by ``tests/test_architecture.py``, which imports every numbered stage
in a subprocess with ``orchestration`` blocked on ``sys.meta_path``. The orchestrator
is a scheduling and observability surface over the same functions the CLI calls; the
authority on what has landed is ``meta._ingest_manifest``, not Dagster's run history.

Start it on this repository's assigned port — ``dagster dev`` defaults to 3000, which
is forbidden here::

    make dagster        # dagster dev -p 3261 -m orchestration.definitions
"""

from __future__ import annotations

import os

from dagster import Definitions

from orchestration.assets_dbt import DBT_PROJECT_DIR, MANIFEST_PRESENT, dbt_asset_defs
from orchestration.assets_dq import data_quality_rules
from orchestration.assets_ingest import bronze_partition, silver_partition
from orchestration.resources import LakehouseResource
from orchestration.sensors import new_or_restated_months

_resources: dict[str, object] = {
    "lakehouse": LakehouseResource(scope_name=os.getenv("SCOPE", "smoke")),
}

if MANIFEST_PRESENT:
    from dagster_dbt import DbtCliResource

    _resources["dbt"] = DbtCliResource(project_dir=str(DBT_PROJECT_DIR))

defs = Definitions(
    assets=[bronze_partition, silver_partition, *dbt_asset_defs],
    asset_checks=[data_quality_rules],
    sensors=[new_or_restated_months],
    resources=_resources,
)
