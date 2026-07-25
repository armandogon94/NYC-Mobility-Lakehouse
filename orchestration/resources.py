"""Dagster resources — thin adapters onto the same objects the CLI uses.

Nothing here holds logic. Each resource resolves configuration and hands back the
exact object a numbered stage would build, which is what keeps ``orchestration/``
deletable in one commit (ADR-0005).
"""

from __future__ import annotations

from dagster import ConfigurableResource

from cfg.schema import DQConfig, ScopeConfig, SourcesConfig, load_dq, load_scope, load_sources
from ingestion.config import Settings, get_settings


class LakehouseResource(ConfigurableResource):  # type: ignore[misc]
    """Everything a Dagster asset needs, resolved the same way the CLI resolves it.

    Attributes
    ----------
    scope_name
        Scope to operate at; the same ``ci`` / ``smoke`` / ``dev`` / ``full`` dial the
        Makefile passes as ``SCOPE``.
    """

    scope_name: str = "smoke"

    @property
    def settings(self) -> Settings:
        """Environment-derived settings."""
        return get_settings()

    @property
    def scope(self) -> ScopeConfig:
        """The validated scope config."""
        return load_scope(self.scope_name)

    @property
    def sources(self) -> SourcesConfig:
        """Validated ``cfg/sources.yaml``."""
        return load_sources()

    @property
    def dq_config(self) -> DQConfig:
        """Validated ``cfg/dq_rules.yaml``."""
        return load_dq()
