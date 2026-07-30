# Changelog

All notable changes to this project. Format loosely follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

Measured results live in generated report tables, not in this manually maintained
history.

## [Unreleased]

The implemented slices have been exercised at a bounded, named scope. The `full`
backfill has **not** been executed; `cfg/scope_full.yaml` exists and is one flag
away. The natural-language to SQL slice is deliberately not started; see
[ADR-0008](docs/adr/0008-no-llm-component-and-why.md).

### Slice 0: config layer and the first real measured number
- `cfg/schema.py`: Pydantic validation for every YAML, so a typo fails at load time.
- Scope files are validated at load time, including the full partition expansion.
- `lakehouse/session.py` as the single writer of DuckDB PRAGMAs; the remote profile
  refuses more than 2 threads.
- `ingestion/{urls,probe,retry,zones,scale}.py`; the CloudFront 403 is classified
  `RETRY_LATER`, never `FATAL`.
- **Measured:** `make count` writes its scope, row counts, upstream bytes,
  wall-clock, and peak RSS to `reports/scale.json`; the generated report is the
  publication surface.

### Slice 1: bronze landing
- Manifest state machine with the etag as the incrementality primitive; `.tmp` plus
  atomic `os.replace`, so a torn Parquet file is never observable.
- **Fixed:** the CloudFront WAF fired for real, and a partition whose *first* probe is
  rate-limited had no prior state; the state machine refused `None -> FAILED` and
  crashed the run instead of recording it.
- Bronze row counts and disk footprint are generated from the current scoped lake.

### Slice 2: silver and the schema-drift contract
- `UNIFIED_TRIP_SCHEMA` is frozen; all three drift axes are handled by name.
- An unknown upstream column raises `UnexpectedColumnError` naming the column.
- Silver is row-preserving and reads bronze from disk only.
- The silver build artifact records scoped rows, bytes, wall-clock, and peak RSS.

### Slice 3: the data-quality fact table
- Configured pure predicates run in one scan per partition into
  `gold.fct_data_quality`.
- `dbt/macros/dq_error_predicate.sql` is generated from `dq/rules.py`.
- Quarantine counts, rule rates, thresholds, and worst partitions are published
  only through the generated DQ scorecard.
- **Changed:** the `dropoff_after_pickup` threshold was adjusted in `0613c2c`
  against an observed distribution; the current threshold lives in
  `cfg/dq_rules.yaml`.

### Slice 4: dbt marts
- The gold marts, dimensions, and `fct_trip` use a scalar partition key.
- **Measured:** the build artifact and dbt singular test enforce
  `fct_trip + quarantine_trip == silver`.
- **Fixed:** a composite `unique_key` made dbt-duckdb emit a row-wise tuple `IN`; the
  scalar `partition_key` replaces that row-wise comparison with a single-column mark join.
- **Fixed:** dbt's default schema naming put the marts in `main_gold` while the DDL and
  the DQ engine used `gold`.

### Benchmark and ablation slices
- Warmups, repeats, confidence level, and seed come from `cfg/bench.yaml`; raw
  trials are append-only JSONL.
- **Measured:** cell statistics and mechanically classified WIN, NULL, or
  REGRESSION verdicts are regenerated from the published raw trials.
- **Fixed:** ablation A5 originally compared two differently-shaped queries and returned
  a spurious REGRESSION. Replaced with a matched pair (`q9`/`q10`).
- **Published as a limitation:** DuckDB 1.5.5's profiler does not report scan bytes for
  the Parquet reader, so the cross-backend bytes comparison is unavailable.

### Orchestration, read path, and documentation
- Dagster remains a thin wrapper with assets, an asset check, a rate-shaped sensor, and
  `make all` still works with the package deleted (test-enforced).
- Streamlit dashboard on port 3260, read-only connection, three tabs.
- Mermaid sources, decision records, and generated figures document the design.
- **Fixed, both found by `scripts/verify_fresh_clone.sh`:** `make marts` never ran
  `dbt deps`, and a relative `LAKE_PATH` from `.env` resolved against dbt's working
  directory instead of the repository root.
