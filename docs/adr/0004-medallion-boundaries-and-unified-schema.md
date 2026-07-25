# ADR-0004 — Bronze is byte-faithful, silver is the only conformed shape, and the boundary is a filesystem path

**Status:** accepted · **Date:** 2026-07-25 · **Deciders:** Armando Gonzalez

## Context

"Bronze/silver/gold" is the most over-claimed phrase in data engineering. Most
repositories that use it have three directories and no invariants, and the
give-away is a silver layer that re-reads the *original source* rather than
bronze — which quietly makes the raw layer a dead end nobody can reprocess from.

Three services here publish 19, 20, 21 and 25 columns depending on service and
year, verified from the live Parquet footers on 2026-07-25.

## Decision

**Bronze does no cleaning, ever.** It stores what the city published plus three
lineage columns (`_source_file`, `_ingested_at`, `_source_etag`). The trips dated
2007-12 inside a 2025 file are still there. Every dirtiness rate this repository
publishes is measurable *because* bronze kept the dirt.

**Silver reads bronze Parquet from disk and never re-fetches.** Enforced by
`tests/test_architecture.py`, which greps `lakehouse/` for the upstream hostname
and for `read_parquet('https`.

**`UNIFIED_TRIP_SCHEMA` is frozen at 16 columns**, in a fixed order with fixed
types, asserted exactly by `tests/lakehouse/test_conform.py`.

**Conform is pure.** `lakehouse/conform/` builds SQL expression strings and does
no I/O — a test asserts it imports neither `duckdb` nor `pathlib` — so the whole
drift contract is testable against a synthetic row instead of a gigabyte.

**An unexpected upstream column fails loudly and by name.** `UnexpectedColumnError`
names the column, the service, and what to do about it. Silently ignoring a new
column converts a schema change into an omission nobody notices until a metric
moves.

**Silver is row-preserving.** `lakehouse/silver.py` raises if the output row count
differs from the input. Filtering belongs to the DQ layer, where it is counted and
quarantined.

## The three drift axes, handled by name

1. **Column added over time.** `cbd_congestion_fee` exists in 2025+ files only
   (the CBD charge took effect 2025-01-05), so `union_by_name=true` is mandatory
   across the 2024/2025 boundary, and the column resolves to **NULL, never 0**,
   for earlier vintages. A 0 would assert "no fee was charged"; NULL correctly says
   "this feed vintage has no such concept".
2. **Case drift.** yellow/green use `Airport_fee`, fhvhv uses `airport_fee`.
   Lower-casing this away silently zeroes the yellow airport fee.
3. **Cross-service naming and semantics.** `tpep_*` / `lpep_*` / bare timestamps;
   `trip_distance` vs `trip_miles`; and fhvhv publishes **no `total_amount` at
   all**, so silver derives it and `data/README.md` says so. DQ rule 5 (fare
   reconciliation) excludes fhvhv for exactly that reason — the rule would be
   tautological there and would report a meaningless perfect score.

## Consequences

- Reprocessing history needs no network: bronze is on disk and complete.
- Two columns are NULL **by construction** (`driver_pay` for yellow/green,
  `passenger_count` for fhvhv). DQ rule 14 asserts the conform layer never invents
  a value, so "null" and "zero" cannot be confused downstream.
- Twelve source columns are dropped, each with a stated reason in
  `cfg/sources.yaml`, and all twelve survive untouched in bronze.
