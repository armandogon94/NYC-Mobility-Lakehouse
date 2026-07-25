"""Severity semantics: what an ERROR does that a WARN does not.

The distinction is not cosmetic and it is not a log level:

``WARN``
    The rows stay in the mart. The fail rate is written to
    ``gold.fct_data_quality`` and trended across months. Nothing is removed,
    because a warn-level rule describes data that is *odd*, not data that is
    *unusable* — a negative total is a real refund, and deleting it would bias
    every revenue figure upward.

``ERROR``
    The failing rows are routed to ``gold.quarantine_trip`` rather than deleted,
    and if the partition's fail rate exceeds the configured threshold the build
    **halts**. Quarantine plus the accounting invariant
    ``count(fct_trip) + count(quarantine_trip) == count(silver)`` is what makes
    "nothing was silently dropped" a checkable statement rather than a promise.
"""

from __future__ import annotations

from dataclasses import dataclass

from cfg.schema import DQConfig, DQRuleSpec


@dataclass(frozen=True, slots=True)
class Breach:
    """A rule whose fail rate exceeded its threshold in a partition.

    Attributes
    ----------
    rule_id
        The rule that breached.
    service, year, month
        Where it breached.
    fail_rate
        Measured rate, as a fraction.
    threshold
        The configured limit.
    severity
        ``error`` or ``warn``.
    """

    rule_id: str
    service: str
    year: int
    month: int
    fail_rate: float
    threshold: float
    severity: str

    @property
    def halts_build(self) -> bool:
        """True when this breach must stop the pipeline."""
        return self.severity == "error"

    def describe(self) -> str:
        """Render a one-line human-readable summary.

        Returns
        -------
        str
            Rate to four decimal places — several real rates in this dataset are
            around 0.001-0.01 %, and rounding to two decimals destroys the finding.
        """
        return (
            f"{self.rule_id} [{self.severity.upper()}] {self.service} "
            f"{self.year}-{self.month:02d}: fail_rate {self.fail_rate * 100:.4f}% "
            f"> threshold {self.threshold * 100:.4f}%"
        )


def error_rules(config: DQConfig, service: str | None = None) -> tuple[DQRuleSpec, ...]:
    """Select the ERROR-severity rules, optionally for one service.

    Parameters
    ----------
    config
        Validated ``cfg/dq_rules.yaml``.
    service
        Restrict to rules that apply to this service.

    Returns
    -------
    tuple of DQRuleSpec
        Matching rules, in configuration order.
    """
    return tuple(
        rule
        for rule in config.rules
        if rule.severity == "error" and (service is None or service in rule.services)
    )


def warn_rules(config: DQConfig, service: str | None = None) -> tuple[DQRuleSpec, ...]:
    """Select the WARN-severity rules, optionally for one service.

    Parameters
    ----------
    config
        Validated ``cfg/dq_rules.yaml``.
    service
        Restrict to rules that apply to this service.

    Returns
    -------
    tuple of DQRuleSpec
        Matching rules, in configuration order.
    """
    return tuple(
        rule
        for rule in config.rules
        if rule.severity == "warn" and (service is None or service in rule.services)
    )


def rules_for(config: DQConfig, service: str) -> tuple[DQRuleSpec, ...]:
    """Select every rule applying to a service.

    Parameters
    ----------
    config
        Validated ``cfg/dq_rules.yaml``.
    service
        Service name.

    Returns
    -------
    tuple of DQRuleSpec
        Matching rules, in configuration order.
    """
    return tuple(rule for rule in config.rules if service in rule.services)


def breaches(rows: list[dict[str, object]], config: DQConfig) -> tuple[Breach, ...]:
    """Find every measured cell whose fail rate exceeded its threshold.

    Parameters
    ----------
    rows
        Fact rows as produced by :mod:`dq.engine`, each carrying ``rule_id``,
        ``service``, ``year``, ``month`` and ``fail_rate``.
    config
        Validated ``cfg/dq_rules.yaml``.

    Returns
    -------
    tuple of Breach
        Breaches, worst first.
    """
    found: list[Breach] = []
    for row in rows:
        spec = config.by_id(str(row["rule_id"]))
        rate = float(row["fail_rate"])  # type: ignore[arg-type]
        if rate > spec.threshold:
            found.append(
                Breach(
                    rule_id=spec.rule_id,
                    service=str(row["service"]),
                    year=int(row["year"]),  # type: ignore[call-overload]
                    month=int(row["month"]),  # type: ignore[call-overload]
                    fail_rate=rate,
                    threshold=spec.threshold,
                    severity=spec.severity,
                )
            )
    return tuple(sorted(found, key=lambda b: b.fail_rate, reverse=True))
