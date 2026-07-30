"""Every stage takes the same flags, and scope narrowing happens exactly once.

The numbered stages share this module so the flags are genuinely uniform rather
than uniform by coincidence, and so a stage never has to filter its own scope.
These tests pin both: the flag surface, and the fact that ``--services`` and
``--months`` can only ever narrow a scope, never widen it.
"""

from __future__ import annotations

import argparse

import pytest

from cfg.schema import load_scope
from lakehouse.cli import SCOPE_CHOICES, add_common_args, build_context, fmt_int


def _parser() -> argparse.ArgumentParser:
    return add_common_args(argparse.ArgumentParser(prog="test-stage"))


def _args(argv: list[str]) -> argparse.Namespace:
    return _parser().parse_args(argv)


def test_the_common_flags_default_to_doing_nothing_surprising():
    args = _args([])

    assert args.scope is None
    assert args.services is None
    assert args.months is None
    assert args.dry_run is False
    assert args.force is False
    assert args.log_level == "INFO"


def test_scope_is_restricted_to_the_four_declared_scopes():
    assert SCOPE_CHOICES == ("ci", "smoke", "dev", "full")

    with pytest.raises(SystemExit):
        _args(["--scope", "production"])


def test_dry_run_and_force_are_flags_not_values():
    args = _args(["--dry-run", "--force"])

    assert args.dry_run is True
    assert args.force is True


def test_build_context_resolves_the_named_scope():
    ctx = build_context(_args(["--scope", "ci"]))

    assert ctx.scope.name == "ci"
    assert ctx.scope.source == "sample"
    assert ctx.dry_run is False
    assert ctx.force is False


def test_build_context_falls_back_to_the_environment_scope(monkeypatch):
    monkeypatch.setenv("SCOPE", "ci")

    ctx = build_context(_args([]))

    assert ctx.scope.name == "ci"


def test_services_narrows_the_scope_so_a_stage_never_filters_again():
    ctx = build_context(_args(["--scope", "ci", "--services", "yellow,green"]))

    assert ctx.scope.services == ("yellow", "green")
    assert load_scope("ci").services == ("yellow", "green", "fhvhv"), "the file is unchanged"


def test_services_tolerates_whitespace_and_a_trailing_comma():
    ctx = build_context(_args(["--scope", "ci", "--services", " yellow , fhvhv ,"]))

    assert ctx.scope.services == ("yellow", "fhvhv")


def test_services_cannot_widen_a_scope():
    with pytest.raises(ValueError, match="not in scope 'ci'"):
        build_context(_args(["--scope", "ci", "--services", "yellow,rideshare"]))


def test_months_narrows_the_scope():
    ctx = build_context(_args(["--scope", "ci", "--months", "2025-06"]))

    assert ctx.scope.months == ("2025-06",)


def test_months_cannot_widen_a_scope():
    with pytest.raises(ValueError, match=r"\['2019-01'\] not in scope 'ci'"):
        build_context(_args(["--scope", "ci", "--months", "2019-01"]))


@pytest.mark.parametrize(
    "argv",
    [
        ["--scope", "ci", "--services", "yellow,yellow"],
        ["--scope", "ci", "--months", "2025-06,2025-06"],
        ["--scope", "ci", "--services", ","],
        ["--scope", "ci", "--months", ","],
    ],
)
def test_scope_overrides_reject_duplicate_or_empty_values(argv):
    with pytest.raises(ValueError, match="duplicate|at least one"):
        build_context(_args(argv))


def test_context_exposes_the_paths_a_stage_writes_to():
    ctx = build_context(_args(["--scope", "ci"]))

    assert ctx.lake_root == ctx.settings.lake_path
    assert ctx.reports_dir == ctx.settings.reports_dir
    assert ctx.sources.base_url.startswith("https://")


def test_fmt_int_groups_digits_the_way_the_readme_does():
    assert fmt_int(292903661) == "292,903,661"
    assert fmt_int(0) == "0"
    assert fmt_int(999) == "999"
