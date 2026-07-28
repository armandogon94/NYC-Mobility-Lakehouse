# ADR-0006: Pin dbt-core at 1.11.12, below the 1.12 that a naive install resolves

**Status:** accepted · **Date:** 2026-07-25 · **Deciders:** Armando Gonzalez

## Context

Verified against the PyPI JSON API on 2026-07-25, and then verified again by
actually resolving and installing:

| Package | Latest | What this repo pins | Why |
|---|---|---|---|
| `dbt-core` | **1.12.0** | `==1.11.12` | `dagster-dbt` 0.29.15 requires `dbt-core<1.12,>=1.7` |
| `dagster` | 1.13.15 | `==1.13.15` | `dagster-dbt` 0.29.15 pins it **exactly** |
| `dbt-duckdb` | 1.10.1 | `==1.10.1` | requires `dbt-core>=1.8.0`, `duckdb>=1.0.0` |
| `duckdb` | 1.5.5 | `==1.5.5` | n/a |

`uv add dbt-core` with no version resolves **1.12.0** and breaks the resolution.
The failure is not obvious, because it surfaces as a `dagster-dbt` conflict rather
than as a dbt problem.

Confirmed installed after `uv sync --frozen --all-extras`:
`duckdb 1.5.5`, `dbt 1.11.12`, `dagster 1.13.15`, `polars 1.43.0`.

## Decision

Pin all four exactly in `pyproject.toml`, commit `uv.lock`, and gate `uv lock --check`
in CI so a drifted lock is a build failure rather than a warning. `pyproject.toml`
carries a comment at the pin site saying **do not `uv add dbt-core` without a
version**, because that is the mistake a future session will actually make.

**If the trio ever fails to resolve, drop Dagster** (ADR-0005). Never widen the
`dbt-core` pin to make an orchestrator fit: dbt is where the marts and their tests
live, and Dagster is a wrapper.

## Consequences

- `requires-python = ">=3.12,<3.13"`. The upper bound is deliberate:
  `dagster-dbt` declares `<3.14`, and the pin set was resolved against 3.12.
- A dbt-core upgrade is a deliberate, reviewable change that also moves Dagster.
- CI installs from the lock (`uv sync --frozen`), so the resolution a reviewer gets
  is byte-for-byte the one that produced the published numbers.
