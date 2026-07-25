# Changelog

All notable changes to this project. Format loosely follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

Every number quoted below is measured and traceable to a `reports/*.json` artifact.

## [Unreleased]

Slices 0–8 are implemented and measured at a **bounded, named scope**. The `full`
159-file backfill has **not** been executed; `cfg/scope_full.yaml` exists and is one
flag away. Slice 9 (natural-language to SQL) is deliberately not started — see
[ADR-0008](docs/adr/0008-no-llm-component-and-why.md).

### Slice 0 — config layer and the first real measured number
- `cfg/schema.py`: Pydantic validation for every YAML, so a typo fails at load time.
- Four scope files; `full` resolves to exactly 159 files, asserted by a test.
- `lakehouse/session.py` as the single writer of DuckDB PRAGMAs; the remote profile
  refuses more than 2 threads.
- `ingestion/{urls,probe,retry,zones,scale}.py`; the 919-byte CloudFront 403 is
  classified `RETRY_LATER`, never `FATAL`.
- **Measured:** `make count SCOPE=smoke` → 24,240,359 rows in 11.7 s, peak RSS 0.08 GB.
- **Measured:** `make count SCOPE=dev` → **292,903,661 rows** across 36 remote files in
  211.5 s, peak RSS 0.07 GB, nothing downloaded. Reproduces the specification's
  independently measured figure exactly, per service and in total.

### Slice 1 — bronze landing
- Manifest state machine with the etag as the incrementality primitive; `.tmp` plus
  atomic `os.replace`, so a torn Parquet file is never observable.
- **Fixed:** the CloudFront WAF fired for real, and a partition whose *first* probe is
  rate-limited had no prior state — the state machine refused `None -> FAILED` and
  crashed the run instead of recording it.
- **Measured:** 24,240,359 rows landed; the current bronze layer occupies 0.53 GB.

### Slice 2 — silver and the schema-drift contract
- `UNIFIED_TRIP_SCHEMA` frozen at 16 columns; all three drift axes handled by name.
- An unknown upstream column raises `UnexpectedColumnError` naming the column.
- Silver is row-preserving and reads bronze from disk only.
- **Measured:** 24,240,359 rows conformed, 0.85 GB, 7.9 s, peak RSS 3.33 GB.

### Slice 3 — the data-quality fact table
- 14 pure predicates, one scan per partition, into `gold.fct_data_quality`.
- `dbt/macros/dq_error_predicate.sql` is generated from `dq/rules.py`.
- **Measured:** 68,933 rows quarantined (0.2844 %); `fare_components_reconcile` fails on
  37.2955 % of checked rows under this project's additive reconciliation rule.
- **Measured:** of 48,722,602 yellow 2025 rows, 29 (0.000060 %) carry a pickup timestamp
  outside 2025: 2007-12 ×1, 2008-12 ×1, 2009-01 ×6, 2024-12 ×21.
- **Changed:** `dropoff_after_pickup` threshold 1.0 % → 2.5 % in `0613c2c`, against an
  observed distribution. The current smoke artifact records 68,897 failures.

### Slice 4 — dbt marts
- Five marts, two dimensions, `fct_trip` incremental on a scalar partition key.
- **Measured:** accounting invariant holds — 24,171,426 + 68,933 == 24,240,359.
- **Fixed:** a composite `unique_key` made dbt-duckdb emit a row-wise tuple `IN`; the
  scalar `partition_key` replaces that row-wise comparison with a single-column mark join.
- **Fixed:** dbt's default schema naming put the marts in `main_gold` while the DDL and
  the DQ engine used `gold`.

### Slices 5–6 — benchmark and ablations
- 2 warmups, 7 repeats, cold and warm, append-only JSONL, bootstrap 95 % CIs.
- **Measured:** 60 cells and 17 ablation rows in 83.75 s. The 11 measured variants
  produced **9 WIN and 2 REGRESSION** verdicts; the other 6 rows are controls.
- **Fixed:** ablation A5 originally compared two differently-shaped queries and returned
  a spurious REGRESSION. Replaced with a matched pair (`q9`/`q10`).
- **Published as a limitation:** DuckDB 1.5.5's profiler does not report scan bytes for
  the Parquet reader, so the cross-backend bytes comparison is unavailable.

### Slices 7–8 — orchestration, read path, docs
- Dagster as a thin wrapper: 15 asset keys, 1 asset check, 1 rate-shaped sensor, and
  `make all` still works with the package deleted (test-enforced).
- Streamlit dashboard on port 3260, read-only connection, three tabs.
- Six Mermaid diagrams as `.mmd` + exported `.svg`; ten ADRs; three regenerated figures.
- **Fixed, both found by `scripts/verify_fresh_clone.sh`:** `make marts` never ran
  `dbt deps`, and a relative `LAKE_PATH` from `.env` resolved against dbt's working
  directory instead of the repository root.
