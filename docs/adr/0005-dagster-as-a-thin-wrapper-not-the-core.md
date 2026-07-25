# ADR-0005 — Dagster is a thin wrapper; deleting it must cost one slice, not the project

**Status:** accepted · **Date:** 2026-07-25 · **Deciders:** Armando Gonzalez

## Context

Incrementality in this repository is **state**, and the state lives in
`meta._ingest_manifest`. An orchestrator is a scheduling and observability surface
on top of that; it is not where correctness lives.

There is also a concrete dependency risk. `dagster-dbt` 0.29.15 requires
`dbt-core<1.12` **and** pins `dagster==1.13.15` exactly. That is a three-way
constraint that can break on any upstream release, and the wrong response would be
to unpin `dbt-core`.

## Decision

`orchestration/` contains `@asset` wrappers that call **the same functions the CLI
calls**. It owns no logic. Concretely:

- `make all SCOPE=smoke` works with `orchestration/` **deleted from disk**.
- No numbered stage imports `orchestration`.
- No package other than `orchestration` imports `dagster`.

All three are asserted by `tests/test_architecture.py`, including a per-stage test
that imports each stage in a subprocess with `orchestration` blocked by a
`sys.meta_path` hook — the cheap stand-in for `mv orchestration /tmp && make all`.

**The documented fallback: if the dagster / dagster-dbt / dbt-core trio ever fails
to resolve, drop Dagster.** Never unpin `dbt-core` to make Dagster fit.

## Consequences

- The orchestrator can be removed in one commit if it becomes a liability.
- Dagster is in an optional extra (`[project.optional-dependencies].orchestration`),
  so the core install does not carry it.
- The Dagster webserver binds **3261**, not its default 3000 (see
  `docs/ports.example.md`).
