"""dbt assets, derived from the dbt manifest rather than re-declared.

``@dbt_assets`` reads ``dbt/target/manifest.json``, so the marts DAG in the Dagster UI
is the *same* graph dbt itself builds. Re-declaring the models here by hand would
create a second definition that silently drifts from the first.

The manifest is a build artifact and is gitignored, so this module degrades to an
empty asset set when it is absent rather than failing at import time — an
orchestrator that cannot be imported without a prior dbt run is not a thin wrapper.
"""

# NOTE: no `from __future__ import annotations` in this module, deliberately.
# Dagster validates the `context` parameter's annotation by comparing the resolved
# CLASS, and PEP 563 string annotations make that check fail with
# "Cannot annotate `context` parameter with type AssetExecutionContext" — which reads
# as though the annotation were wrong when it is in fact correct but stringified.

from pathlib import Path

DBT_PROJECT_DIR = Path(__file__).resolve().parent.parent / "dbt"
DBT_MANIFEST = DBT_PROJECT_DIR / "target" / "manifest.json"

MANIFEST_PRESENT = DBT_MANIFEST.exists()

if MANIFEST_PRESENT:
    from dagster import AssetExecutionContext
    from dagster_dbt import DbtCliResource, dbt_assets

    @dbt_assets(manifest=DBT_MANIFEST)  # type: ignore[misc]
    def dbt_marts(context: AssetExecutionContext, dbt: DbtCliResource) -> object:
        """Build the dbt models, streaming events into Dagster.

        Parameters
        ----------
        context
            Dagster execution context.
        dbt
            The dbt CLI resource.

        Returns
        -------
        object
            The streamed dbt event iterator.
        """
        yield from dbt.cli(["build"], context=context).stream()

    dbt_asset_defs = [dbt_marts]
else:  # pragma: no cover - depends on whether a dbt build has run
    dbt_asset_defs = []
