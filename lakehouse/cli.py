"""Shared CLI plumbing for the numbered pipeline stages.

The stages ``00_bootstrap.py`` … ``06_report.py`` are deliberately thin: each is
a ``main()`` plus an ``argparse`` block confined to the ``__main__`` guard, so
they stay importable and testable. Everything they share (flag names, scope
resolution, service/month narrowing) lives here so the flags are genuinely
uniform rather than uniform by coincidence.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

from cfg.schema import ScopeConfig, SourcesConfig, load_scope, load_sources
from ingestion.config import Settings, get_settings
from lakehouse.runmeta import configure_logging

SCOPE_CHOICES: tuple[str, ...] = ("ci", "smoke", "dev", "full")


def add_common_args(parser: argparse.ArgumentParser) -> argparse.ArgumentParser:
    """Attach the uniform stage flags to a parser.

    Parameters
    ----------
    parser
        Parser to extend.

    Returns
    -------
    argparse.ArgumentParser
        The same parser, for chaining.
    """
    parser.add_argument(
        "--scope",
        default=None,
        choices=SCOPE_CHOICES,
        help="bounded slice of the feed; defaults to $SCOPE, then 'smoke'",
    )
    parser.add_argument(
        "--services",
        default=None,
        help="comma-separated subset of the scope's services (default: all of them)",
    )
    parser.add_argument(
        "--months",
        default=None,
        help="comma-separated YYYY-MM subset of the scope's months (default: all of them)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="report what would happen and exit without writing or fetching",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="ignore manifest state and re-do work that is already VERIFIED",
    )
    parser.add_argument("--log-level", default="INFO", help="structlog level (default: INFO)")
    return parser


@dataclass(frozen=True, slots=True)
class StageContext:
    """Everything a stage needs, resolved once from flags and the environment.

    Attributes
    ----------
    scope
        The narrowed scope config; ``--services`` and ``--months`` are applied
        here, so a stage never has to filter again.
    sources
        Validated ``cfg/sources.yaml``.
    settings
        Environment-derived settings.
    dry_run, force
        The corresponding flags.
    """

    scope: ScopeConfig
    sources: SourcesConfig
    settings: Settings
    dry_run: bool
    force: bool

    @property
    def lake_root(self) -> Path:
        """Lake root path."""
        return self.settings.lake_path

    @property
    def reports_dir(self) -> Path:
        """Reports directory."""
        return self.settings.reports_dir


def build_context(args: argparse.Namespace) -> StageContext:
    """Resolve flags plus environment into a :class:`StageContext`.

    Parameters
    ----------
    args
        Parsed arguments carrying at least the flags from
        :func:`add_common_args`.

    Returns
    -------
    StageContext
        Fully resolved context with the scope already narrowed.

    Raises
    ------
    ValueError
        If ``--services`` or ``--months`` name something outside the scope.
    """
    configure_logging(getattr(args, "log_level", "INFO"))
    settings = get_settings()
    scope_name: str = args.scope or settings.scope
    scope = load_scope(scope_name)

    if args.services:
        wanted = tuple(s.strip() for s in args.services.split(",") if s.strip())
        unknown = [s for s in wanted if s not in scope.services]
        if unknown:
            raise ValueError(f"--services {unknown} not in scope {scope_name!r}: {scope.services}")
        scope = ScopeConfig.model_validate({**scope.model_dump(), "services": wanted})
    elif args.services is not None:
        scope = ScopeConfig.model_validate({**scope.model_dump(), "services": ()})

    if args.months:
        wanted_m = tuple(m.strip() for m in args.months.split(",") if m.strip())
        unknown_m = [m for m in wanted_m if m not in scope.months]
        if unknown_m:
            raise ValueError(f"--months {unknown_m} not in scope {scope_name!r}")
        scope = ScopeConfig.model_validate({**scope.model_dump(), "months": wanted_m})
    elif args.months is not None:
        scope = ScopeConfig.model_validate({**scope.model_dump(), "months": ()})

    return StageContext(
        scope=scope,
        sources=load_sources(),
        settings=settings,
        dry_run=bool(getattr(args, "dry_run", False)),
        force=bool(getattr(args, "force", False)),
    )


def fmt_int(value: int) -> str:
    """Format an integer with thousands separators.

    Every grouped-digit number in the README is produced by this function via
    ``06_report.py`` and cross-checked against ``reports/scale.json`` by
    ``scripts/check_numbers.py`` (spec conflict C3).

    Parameters
    ----------
    value
        Integer to format.

    Returns
    -------
    str
        e.g. ``292,903,661``.
    """
    return f"{value:,}"
