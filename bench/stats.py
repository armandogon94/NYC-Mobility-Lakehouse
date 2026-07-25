"""Percentiles, bootstrap confidence intervals, and MECHANICAL verdicts.

The verdict is the point of this module. ``WIN``, ``NULL`` and ``REGRESSION`` are
derived from whether the bootstrap 95 % confidence interval of the delta excludes
zero — **the author does not get to choose the word.** That is the whole
difference between a benchmark and a marketing table:

* ``NULL`` **iff** the CI contains 0. A null result is a passing outcome and a
  publishable finding.
* ``REGRESSION`` iff the CI lies entirely on the worse side.
* ``WIN`` iff the CI lies entirely on the better side.

A table of six ablations that all return WIN is evidence of a broken measurement
protocol, not evidence of skill.

Pure functions only. No I/O, no DuckDB, no clock — so every claim here is testable
against a known reference distribution.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal


class Verdict(StrEnum):
    """The three possible outcomes of a comparison."""

    WIN = "WIN"
    NULL = "NULL"
    REGRESSION = "REGRESSION"


@dataclass(frozen=True, slots=True)
class Interval:
    """A confidence interval on a statistic.

    Attributes
    ----------
    point
        The point estimate.
    low, high
        Interval bounds.
    level
        Confidence level, e.g. 0.95.
    resamples
        Bootstrap resamples used.
    """

    point: float
    low: float
    high: float
    level: float
    resamples: int

    @property
    def excludes_zero(self) -> bool:
        """True when the whole interval lies on one side of zero."""
        return (self.low > 0.0 and self.high > 0.0) or (self.low < 0.0 and self.high < 0.0)

    def as_dict(self) -> dict[str, float | int]:
        """Serialise for a report artifact."""
        return {
            "point": self.point,
            "low": self.low,
            "high": self.high,
            "level": self.level,
            "resamples": self.resamples,
        }


def percentile(values: list[float], q: float) -> float:
    """Linear-interpolated percentile.

    Implemented rather than imported so the definition is visible: with 7 repeats
    a p95 is an interpolation between the two largest values, and a reader is
    entitled to see which convention was used.

    Parameters
    ----------
    values
        Sample, need not be sorted. Must be non-empty.
    q
        Quantile in [0, 1].

    Returns
    -------
    float
        The interpolated quantile.

    Raises
    ------
    ValueError
        If ``values`` is empty or ``q`` is outside [0, 1].
    """
    if not values:
        raise ValueError("percentile of an empty sample is undefined")
    if not 0.0 <= q <= 1.0:
        raise ValueError(f"q must be in [0, 1], got {q}")
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = q * (len(ordered) - 1)
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[int(position)]
    weight = position - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def median(values: list[float]) -> float:
    """Sample median.

    Parameters
    ----------
    values
        Sample, need not be sorted.

    Returns
    -------
    float
        The median.
    """
    return percentile(values, 0.5)


def bootstrap_ci(
    values: list[float],
    *,
    statistic: str = "median",
    level: float = 0.95,
    resamples: int = 10_000,
    seed: int = 1337,
) -> Interval:
    """Percentile-bootstrap confidence interval for a statistic of one sample.

    Parameters
    ----------
    values
        Sample. Must be non-empty.
    statistic
        ``median`` or ``mean``.
    level
        Confidence level.
    resamples
        Number of bootstrap resamples.
    seed
        RNG seed. Fixed so a published interval is reproducible; a CI that moves
        between runs of the same data is not a measurement.

    Returns
    -------
    Interval
        Point estimate and bounds.

    Raises
    ------
    ValueError
        If the sample is empty or the statistic is unknown.
    """
    if not values:
        raise ValueError("bootstrap of an empty sample is undefined")
    estimator = median if statistic == "median" else _mean
    if statistic not in {"median", "mean"}:
        raise ValueError(f"unknown statistic {statistic!r}")

    rng = random.Random(seed)  # noqa: S311 — statistical resampling, not cryptography
    n = len(values)
    draws = [estimator([values[rng.randrange(n)] for _ in range(n)]) for _ in range(resamples)]
    alpha = (1.0 - level) / 2.0
    return Interval(
        point=estimator(values),
        low=percentile(draws, alpha),
        high=percentile(draws, 1.0 - alpha),
        level=level,
        resamples=resamples,
    )


def _mean(values: list[float]) -> float:
    """Arithmetic mean."""
    return sum(values) / len(values)


def bootstrap_delta_ci(
    control: list[float],
    variant: list[float],
    *,
    statistic: str = "median",
    level: float = 0.95,
    resamples: int = 10_000,
    seed: int = 1337,
) -> Interval:
    """Bootstrap CI on the delta ``variant - control``.

    Both samples are resampled independently on each draw, which is the correct
    procedure for two unpaired samples. Trials in this harness are unpaired: a cold
    trial of the variant is not matched to any particular cold trial of the control.

    Parameters
    ----------
    control, variant
        Samples. Both must be non-empty.
    statistic
        ``median`` or ``mean``.
    level
        Confidence level.
    resamples
        Bootstrap resamples.
    seed
        RNG seed.

    Returns
    -------
    Interval
        Point estimate of the delta and its bounds. A **negative** delta means the
        variant was faster.

    Raises
    ------
    ValueError
        If either sample is empty.
    """
    if not control or not variant:
        raise ValueError("bootstrap delta needs two non-empty samples")
    estimator = median if statistic == "median" else _mean
    rng = random.Random(seed)  # noqa: S311 — statistical resampling
    nc, nv = len(control), len(variant)
    draws = [
        estimator([variant[rng.randrange(nv)] for _ in range(nv)])
        - estimator([control[rng.randrange(nc)] for _ in range(nc)])
        for _ in range(resamples)
    ]
    alpha = (1.0 - level) / 2.0
    return Interval(
        point=estimator(variant) - estimator(control),
        low=percentile(draws, alpha),
        high=percentile(draws, 1.0 - alpha),
        level=level,
        resamples=resamples,
    )


def verdict(interval: Interval, *, lower_is_better: Literal[True, False] = True) -> Verdict:
    """Assign WIN / NULL / REGRESSION mechanically from a delta interval.

    There is no threshold argument, no "practical significance" fudge, and no way
    for a caller to nudge the answer. The only input is the interval.

    Parameters
    ----------
    interval
        A CI on ``variant - control``.
    lower_is_better
        True for latency and bytes read; False for throughput.

    Returns
    -------
    Verdict
        ``NULL`` if the interval contains 0, otherwise WIN or REGRESSION.
    """
    if not interval.excludes_zero:
        return Verdict.NULL
    variant_smaller = interval.high < 0.0
    improved = variant_smaller if lower_is_better else not variant_smaller
    return Verdict.WIN if improved else Verdict.REGRESSION


def relative_delta(control_point: float, variant_point: float) -> float | None:
    """Delta as a fraction of the control.

    Parameters
    ----------
    control_point
        Control statistic.
    variant_point
        Variant statistic.

    Returns
    -------
    float or None
        ``(variant - control) / control``, or ``None`` when the control is zero —
        an undefined ratio is reported as absent, never as 0.
    """
    if control_point == 0.0:
        return None
    return (variant_point - control_point) / control_point


def summarise(
    values: list[float], *, level: float = 0.95, resamples: int = 10_000, seed: int = 1337
) -> dict[str, float | int | None]:
    """Summarise one benchmark cell.

    Parameters
    ----------
    values
        Wall-clock samples in milliseconds.
    level
        Confidence level for the median CI.
    resamples
        Bootstrap resamples.
    seed
        RNG seed.

    Returns
    -------
    dict
        n, p50, p95, min, max, and the median's CI bounds.
    """
    if not values:
        return {"n": 0, "p50": None, "p95": None, "min": None, "max": None}
    ci = bootstrap_ci(values, level=level, resamples=resamples, seed=seed)
    return {
        "n": len(values),
        "p50": percentile(values, 0.50),
        "p95": percentile(values, 0.95),
        "min": min(values),
        "max": max(values),
        "ci_low": ci.low,
        "ci_high": ci.high,
    }
