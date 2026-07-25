"""Percentiles, bootstrap CIs, and the mechanical verdict.

The verdict tests are the ones that matter. If ``verdict()`` can be talked into
returning WIN when the interval straddles zero, every row of Table 3 becomes an
opinion.
"""

from __future__ import annotations

import pytest

from bench.stats import (
    Interval,
    Verdict,
    bootstrap_ci,
    bootstrap_delta_ci,
    median,
    percentile,
    relative_delta,
    summarise,
    verdict,
)


# ── percentiles: state the convention, then test it ──────────────────────────
def test_percentile_matches_a_hand_computed_reference():
    # Linear interpolation on the sorted sample. p50 of 1..5 is 3; p95 of 1..5 is
    # 4.8 = 4 + 0.8*(5-4), because position = 0.95*(5-1) = 3.8.
    values = [5.0, 1.0, 4.0, 2.0, 3.0]
    assert percentile(values, 0.5) == 3.0
    assert percentile(values, 0.95) == pytest.approx(4.8)


def test_percentile_endpoints():
    values = [10.0, 20.0, 30.0]
    assert percentile(values, 0.0) == 10.0
    assert percentile(values, 1.0) == 30.0


def test_percentile_of_a_single_value():
    assert percentile([7.0], 0.95) == 7.0


def test_percentile_of_an_empty_sample_raises():
    with pytest.raises(ValueError, match="undefined"):
        percentile([], 0.5)


@pytest.mark.parametrize("q", [-0.1, 1.1])
def test_percentile_rejects_out_of_range_q(q):
    with pytest.raises(ValueError, match=r"\[0, 1\]"):
        percentile([1.0, 2.0], q)


def test_median_of_an_even_sample_interpolates():
    assert median([1.0, 2.0, 3.0, 4.0]) == 2.5


def test_seven_repeats_gives_a_meaningful_p95():
    # AC-10 requires >= 7 repeats. With 7, p95 interpolates between the 6th and
    # 7th values, which is the weakest defensible p95 — hence the floor.
    values = [float(i) for i in range(1, 8)]
    assert percentile(values, 0.95) == pytest.approx(6.7)  # 6*0.3 + 7*0.7


# ── bootstrap CI ─────────────────────────────────────────────────────────────
def test_ci_brackets_the_point_estimate():
    values = [10.0, 11.0, 9.5, 10.5, 10.2, 9.8, 10.1]
    ci = bootstrap_ci(values, resamples=2000)
    assert ci.low <= ci.point <= ci.high


def test_ci_is_reproducible_for_a_fixed_seed():
    values = [10.0, 11.0, 9.5, 10.5, 10.2, 9.8, 10.1]
    first = bootstrap_ci(values, resamples=2000, seed=42)
    second = bootstrap_ci(values, resamples=2000, seed=42)
    assert (first.low, first.high) == (second.low, second.high), (
        "a published interval that moves between runs of the same data is not a measurement"
    )


def test_ci_of_a_constant_sample_is_degenerate():
    ci = bootstrap_ci([5.0] * 7, resamples=500)
    assert ci.low == ci.high == ci.point == 5.0


def test_a_wider_sample_gives_a_wider_interval():
    tight = bootstrap_ci([10.0, 10.1, 9.9, 10.0, 10.05, 9.95, 10.0], resamples=3000)
    loose = bootstrap_ci([2.0, 18.0, 5.0, 15.0, 9.0, 11.0, 1.0], resamples=3000)
    assert (loose.high - loose.low) > (tight.high - tight.low)


def test_bootstrap_of_an_empty_sample_raises():
    with pytest.raises(ValueError, match="undefined"):
        bootstrap_ci([])


def test_unknown_statistic_raises():
    with pytest.raises(ValueError, match="unknown statistic"):
        bootstrap_ci([1.0, 2.0], statistic="mode")


# ── delta CI ─────────────────────────────────────────────────────────────────
def test_delta_is_negative_when_the_variant_is_faster():
    control = [100.0, 101.0, 99.0, 100.5, 100.2, 99.8, 100.1]
    variant = [50.0, 51.0, 49.0, 50.5, 50.2, 49.8, 50.1]
    ci = bootstrap_delta_ci(control, variant, resamples=3000)
    assert ci.point < 0
    assert ci.high < 0, "a clearly faster variant must have an interval entirely below zero"


def test_delta_ci_contains_zero_for_indistinguishable_samples():
    control = [100.0, 101.0, 99.0, 100.5, 100.2, 99.8, 100.1]
    variant = [100.1, 100.9, 99.2, 100.4, 100.3, 99.7, 100.0]
    ci = bootstrap_delta_ci(control, variant, resamples=5000)
    assert not ci.excludes_zero


def test_delta_ci_needs_two_non_empty_samples():
    with pytest.raises(ValueError, match="non-empty"):
        bootstrap_delta_ci([], [1.0])


# ── the mechanical verdict ───────────────────────────────────────────────────
def test_interval_containing_zero_is_null():
    assert verdict(Interval(-1.0, -5.0, 3.0, 0.95, 1000)) is Verdict.NULL


def test_interval_entirely_below_zero_is_a_win_when_lower_is_better():
    assert verdict(Interval(-10.0, -15.0, -5.0, 0.95, 1000)) is Verdict.WIN


def test_interval_entirely_above_zero_is_a_regression_when_lower_is_better():
    assert verdict(Interval(10.0, 5.0, 15.0, 0.95, 1000)) is Verdict.REGRESSION


def test_direction_flips_for_a_higher_is_better_metric():
    faster = Interval(-10.0, -15.0, -5.0, 0.95, 1000)
    assert verdict(faster, lower_is_better=False) is Verdict.REGRESSION


def test_an_interval_touching_zero_is_null_not_a_win():
    # The boundary case. If this returned WIN, a delta whose interval reaches
    # exactly zero would be published as an improvement.
    assert verdict(Interval(-5.0, -10.0, 0.0, 0.95, 1000)) is Verdict.NULL


def test_verdict_takes_no_threshold_argument():
    # There is deliberately no "practical significance" fudge factor: the only
    # input is the interval, so the author cannot nudge the answer.
    import inspect

    params = set(inspect.signature(verdict).parameters)
    assert params == {"interval", "lower_is_better"}


def test_a_measured_null_is_a_passing_outcome():
    # Documenting intent as a test: NULL must be reachable, and it is not an error.
    control = [10.0] * 7
    variant = [10.0] * 7
    assert verdict(bootstrap_delta_ci(control, variant, resamples=500)) is Verdict.NULL


# ── relative delta ───────────────────────────────────────────────────────────
def test_relative_delta_is_a_fraction_of_the_control():
    assert relative_delta(100.0, 75.0) == pytest.approx(-0.25)


def test_relative_delta_is_none_when_the_control_is_zero():
    # An undefined ratio is reported as absent, never as 0.
    assert relative_delta(0.0, 5.0) is None


# ── cell summary ─────────────────────────────────────────────────────────────
def test_summarise_reports_n_and_both_percentiles():
    out = summarise([float(i) for i in range(1, 8)], resamples=1000)
    assert out["n"] == 7
    assert out["p50"] == 4.0
    assert out["p95"] == pytest.approx(6.7)
    assert out["min"] == 1.0
    assert out["max"] == 7.0


def test_summarise_of_an_empty_cell_reports_nulls_not_zeros():
    out = summarise([])
    assert out["n"] == 0
    assert out["p50"] is None, "an unmeasured cell must be empty, never 0"
