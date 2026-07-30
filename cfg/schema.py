"""Pydantic models validating every file in ``cfg/``.

A typo in a YAML file must fail at *load* time, not forty minutes into a
159-file backfill. Every loader in this module is total: it either returns a
fully validated object or raises.

This module is the only place that knows the on-disk shape of ``cfg/*.yaml``.
It performs no I/O other than reading those files, and it imports nothing from
``ingestion``, ``lakehouse``, ``dq`` or ``bench``.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

CFG_DIR = Path(__file__).resolve().parent

SERVICES: tuple[str, ...] = ("yellow", "green", "fhvhv")
_MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")

Service = Literal["yellow", "green", "fhvhv"]
Severity = Literal["error", "warn"]
SourceKind = Literal["remote", "sample"]


class _Frozen(BaseModel):
    """Base for every config model: immutable and intolerant of unknown keys."""

    model_config = ConfigDict(frozen=True, extra="forbid")


# ─────────────────────────────────────────────────────────────────────────────
# scope_*.yaml
# ─────────────────────────────────────────────────────────────────────────────
class ScopeConfig(_Frozen):
    """A bounded slice of the upstream feed.

    Scope is the single dial that separates a 3-file smoke run from a 159-file
    backfill. Every stage takes ``--scope`` and nothing else changes.

    Attributes
    ----------
    name
        Scope identifier; must match the filename stem (``scope_<name>.yaml``).
    description
        One line explaining what the scope is for.
    source
        ``remote`` reads CloudFront over httpfs; ``sample`` reads the committed
        3,000-row fixture in ``data/sample/`` and never opens a socket.
    services
        Which of yellow/green/fhvhv participate.
    months
        Inclusive ``YYYY-MM`` list. Expanded by :meth:`partitions`.
    remote_threads
        DuckDB ``threads`` for remote scans. Threads are the CloudFront
        rate-limit dial, not just the CPU dial (see ADR-0003): 1 or 2 only.
    local_threads
        DuckDB ``threads`` for local lake scans.
    http_sleep_s
        Minimum seconds between two remote file fetches in the landing loop.
    max_files_per_run
        Hard cap on files landed per invocation, so a backfill is a sequence of
        bounded sessions rather than one unbounded command.
    """

    name: str
    description: str
    source: SourceKind = "remote"
    services: tuple[Service, ...]
    months: tuple[str, ...]
    remote_threads: int = Field(default=1, ge=1, le=2)
    local_threads: int = Field(default=8, ge=1, le=16)
    http_sleep_s: float = Field(default=5.0, ge=0.0)
    max_files_per_run: int = Field(default=40, ge=1)

    @field_validator("months")
    @classmethod
    def _months_well_formed(cls, v: tuple[str, ...]) -> tuple[str, ...]:
        if not v:
            raise ValueError("months must contain at least one value")
        bad = [m for m in v if not _MONTH_RE.match(m)]
        if bad:
            raise ValueError(f"months must be zero-padded YYYY-MM; offending values: {bad}")
        if len(set(v)) != len(v):
            raise ValueError("months contains duplicates")
        return v

    @field_validator("services")
    @classmethod
    def _services_nonempty(cls, v: tuple[Service, ...]) -> tuple[Service, ...]:
        if not v:
            raise ValueError("services must contain at least one value")
        if len(set(v)) != len(v):
            raise ValueError("services contains duplicates")
        return v

    def partitions(self) -> tuple[tuple[str, int, int], ...]:
        """Expand the scope into ``(service, year, month)`` triples.

        Returns
        -------
        tuple of (str, int, int)
            One triple per partition, ordered service-major then chronological,
            which is the order a backfill walks them in.
        """
        out: list[tuple[str, int, int]] = []
        for service in self.services:
            for month in self.months:
                year_s, month_s = month.split("-")
                out.append((service, int(year_s), int(month_s)))
        return tuple(out)

    @property
    def n_files(self) -> int:
        """Number of upstream files this scope addresses."""
        return len(self.services) * len(self.months)


# ─────────────────────────────────────────────────────────────────────────────
# sources.yaml
# ─────────────────────────────────────────────────────────────────────────────
class SourceSpec(_Frozen):
    """Per-service description of the upstream file shape.

    Attributes
    ----------
    service
        Service name, also the hive partition value.
    filename_template
        ``str.format`` template with ``service``, ``year`` and ``month`` keys.
    pickup_col, dropoff_col
        Source column names for the two timestamps. These are the primary
        cross-service naming drift (``tpep_*`` / ``lpep_*`` / bare).
    distance_col, total_col, tip_col
        The other renamed measures.
    airport_fee_col
        ``Airport_fee`` for yellow/green, ``airport_fee`` for fhvhv. The case
        drift axis, spelled out rather than lower-cased away.
    has_passenger_count, has_driver_pay
        Null-by-construction contract inputs (DQ rule 14).
    min_valid_date
        Earliest plausible pickup timestamp for this service; anything before
        it is corrupt upstream data, not a legitimate trip.
    """

    service: Service
    filename_template: str
    pickup_col: str
    dropoff_col: str
    distance_col: str
    total_col: str
    tip_col: str
    airport_fee_col: str
    has_passenger_count: bool
    has_driver_pay: bool
    min_valid_date: str
    dropped_cols: tuple[str, ...] = ()
    dropped_reason: str = ""

    @model_validator(mode="after")
    def _template_has_placeholders(self) -> SourceSpec:
        for key in ("{service}", "{year}", "{month"):
            if key not in self.filename_template:
                raise ValueError(f"filename_template missing {key}: {self.filename_template!r}")
        if any(ch in self.filename_template for ch in "{}*?[]" if ch in "*?[]"):
            raise ValueError("filename_template must not contain glob metacharacters (gotcha G2)")
        if self.dropped_cols and not self.dropped_reason:
            raise ValueError("dropped_cols requires dropped_reason; a silent drop is a bug")
        return self


class SourcesConfig(_Frozen):
    """The ``sources.yaml`` document."""

    base_url: str
    zone_lookup_url: str
    zone_lookup_sha256: str
    zone_lookup_bytes: int
    services: tuple[SourceSpec, ...]

    @field_validator("base_url", "zone_lookup_url")
    @classmethod
    def _https_only(cls, v: str) -> str:
        if not v.startswith("https://"):
            raise ValueError(f"must be https://: {v!r}")
        if any(ch in v for ch in "*?{"):
            raise ValueError("URL must not contain glob metacharacters (gotcha G2)")
        return v

    def by_service(self, service: str) -> SourceSpec:
        """Look up one service's spec.

        Parameters
        ----------
        service
            One of ``yellow``, ``green``, ``fhvhv``.

        Returns
        -------
        SourceSpec
            The matching spec.

        Raises
        ------
        KeyError
            If the service is not configured.
        """
        for spec in self.services:
            if spec.service == service:
                return spec
        raise KeyError(f"no source spec for service {service!r}")


# ─────────────────────────────────────────────────────────────────────────────
# dq_rules.yaml
# ─────────────────────────────────────────────────────────────────────────────
class DQRuleSpec(_Frozen):
    """One data-quality rule as configured.

    The SQL predicate itself lives in :mod:`dq.rules`; keeping it in Python
    keeps it unit-testable against a fixture. This model carries only the
    parts a human tunes: severity, which services it applies to, and the
    partition fail-rate threshold above which an ERROR halts the build.
    """

    rule_id: str
    description: str
    severity: Severity
    services: tuple[Service, ...]
    threshold: float = Field(ge=0.0, le=1.0)
    origin: Literal["spec-mandated", "brief-proposed"]
    grain: Literal["row", "partition"] = "row"

    @field_validator("rule_id")
    @classmethod
    def _snake_case(cls, v: str) -> str:
        if not re.fullmatch(r"[a-z][a-z0-9_]*", v):
            raise ValueError(f"rule_id must be snake_case: {v!r}")
        return v


class DQConfig(_Frozen):
    """The ``dq_rules.yaml`` document."""

    rules: tuple[DQRuleSpec, ...]

    @field_validator("rules")
    @classmethod
    def _ids_unique(cls, v: tuple[DQRuleSpec, ...]) -> tuple[DQRuleSpec, ...]:
        ids = [r.rule_id for r in v]
        dupes = {i for i in ids if ids.count(i) > 1}
        if dupes:
            raise ValueError(f"duplicate rule_id(s): {sorted(dupes)}")
        return v

    def by_id(self, rule_id: str) -> DQRuleSpec:
        """Look up a rule spec by id.

        Parameters
        ----------
        rule_id
            The snake_case rule identifier.

        Returns
        -------
        DQRuleSpec
            The matching spec.

        Raises
        ------
        KeyError
            If no rule has that id.
        """
        for rule in self.rules:
            if rule.rule_id == rule_id:
                return rule
        raise KeyError(f"no DQ rule {rule_id!r}")


# ─────────────────────────────────────────────────────────────────────────────
# bench.yaml
# ─────────────────────────────────────────────────────────────────────────────
class BenchConfig(_Frozen):
    """The ``bench.yaml`` document.

    Attributes
    ----------
    queries
        Query ids; each must have a matching ``bench/queries/<id>.sql``.
    backends
        Storage backends compared in Table 2.
    repeats
        Measured trials per cell. 7 is the AC-10 floor.
    warmups
        Discarded trials before measurement begins.
    modes
        ``cold`` spawns a fresh process per trial; ``warm`` reuses it.
    bootstrap_resamples
        Resamples for the 95 % CI on every delta.
    thread_grid
        Thread counts for ablation A6. Chosen to straddle the 4 performance
        cores on the reference machine.
    ablations
        Ablation ids to run when ``--ablations all`` is passed.
    """

    queries: tuple[str, ...]
    backends: tuple[str, ...]
    repeats: int = Field(ge=7)
    warmups: int = Field(ge=1)
    modes: tuple[Literal["cold", "warm"], ...]
    bootstrap_resamples: int = Field(ge=1000)
    ci_level: float = Field(default=0.95, gt=0.5, lt=1.0)
    thread_grid: tuple[int, ...]
    ablations: tuple[str, ...]
    seed: int = 1337


# ─────────────────────────────────────────────────────────────────────────────
# loaders
# ─────────────────────────────────────────────────────────────────────────────
def _read_yaml(path: Path) -> dict[str, Any]:
    """Read a YAML mapping from disk.

    Parameters
    ----------
    path
        File to read.

    Returns
    -------
    dict
        The parsed top-level mapping.

    Raises
    ------
    FileNotFoundError
        If the file does not exist.
    TypeError
        If the document is not a mapping.
    """
    if not path.exists():
        raise FileNotFoundError(f"config file not found: {path}")
    with path.open("r", encoding="utf-8") as fh:
        doc = yaml.safe_load(fh)
    if not isinstance(doc, dict):
        raise TypeError(f"{path} must contain a YAML mapping, got {type(doc).__name__}")
    return doc


def load_scope(name: str, cfg_dir: Path | None = None) -> ScopeConfig:
    """Load and validate one scope config.

    Parameters
    ----------
    name
        Scope name: ``ci``, ``smoke``, ``dev`` or ``full``.
    cfg_dir
        Directory holding ``scope_*.yaml``. Defaults to this package.

    Returns
    -------
    ScopeConfig
        Validated scope.

    Raises
    ------
    ValueError
        If ``name`` disagrees with the ``name`` field inside the file.
    """
    base = cfg_dir or CFG_DIR
    scope = ScopeConfig.model_validate(_read_yaml(base / f"scope_{name}.yaml"))
    if scope.name != name:
        raise ValueError(f"scope_{name}.yaml declares name={scope.name!r}; filename wins")
    return scope


def load_sources(cfg_dir: Path | None = None) -> SourcesConfig:
    """Load and validate ``sources.yaml``.

    Parameters
    ----------
    cfg_dir
        Directory holding the file. Defaults to this package.

    Returns
    -------
    SourcesConfig
        Validated source specs.
    """
    return SourcesConfig.model_validate(_read_yaml((cfg_dir or CFG_DIR) / "sources.yaml"))


def load_dq(cfg_dir: Path | None = None) -> DQConfig:
    """Load and validate ``dq_rules.yaml``.

    Parameters
    ----------
    cfg_dir
        Directory holding the file. Defaults to this package.

    Returns
    -------
    DQConfig
        Validated rule specs.
    """
    return DQConfig.model_validate(_read_yaml((cfg_dir or CFG_DIR) / "dq_rules.yaml"))


def load_bench(cfg_dir: Path | None = None) -> BenchConfig:
    """Load and validate ``bench.yaml``.

    Parameters
    ----------
    cfg_dir
        Directory holding the file. Defaults to this package.

    Returns
    -------
    BenchConfig
        Validated benchmark protocol.
    """
    return BenchConfig.model_validate(_read_yaml((cfg_dir or CFG_DIR) / "bench.yaml"))


def month_range(start: str, end: str) -> list[str]:
    """Expand an inclusive ``YYYY-MM`` range.

    Used by the scope YAML generator in ``scripts/`` and by tests; the shipped
    YAML files carry explicit month lists so the config stays greppable.

    Parameters
    ----------
    start, end
        Inclusive bounds, ``YYYY-MM``.

    Returns
    -------
    list of str
        Every month from ``start`` to ``end``.

    Raises
    ------
    ValueError
        If either bound is malformed or ``end`` precedes ``start``.
    """
    for bound in (start, end):
        if not _MONTH_RE.match(bound):
            raise ValueError(f"malformed month {bound!r}, expected YYYY-MM")
    sy, sm = (int(x) for x in start.split("-"))
    ey, em = (int(x) for x in end.split("-"))
    if (ey, em) < (sy, sm):
        raise ValueError(f"end {end!r} precedes start {start!r}")
    out: list[str] = []
    year, month = sy, sm
    while (year, month) <= (ey, em):
        out.append(f"{year}-{month:02d}")
        month += 1
        if month == 13:
            year, month = year + 1, 1
    return out
