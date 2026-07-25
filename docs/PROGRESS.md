# PROGRESS — `26-nyc-mobility-lakehouse`

**Status: idempotency and provenance correctness repair implemented and reviewed in the working
tree; not committed by instruction. The task-focused suite and three static gates pass; the full
suite is blocked by pre-existing missing benchmark evidence under `reports/`.**

## 2026-07-25 — consecutive-rerun idempotency and provenance repair

- Captured the required pre-fix RED failure with
  `UV_CACHE_DIR=/private/tmp/uvcache26 uv run pytest -q
  tests/lakehouse/test_idempotency.py::test_two_consecutive_reruns_both_write_zero_rows`:
  the first re-run wrote zero rows, but the second failed with
  `AssertionError: the second consecutive no-change re-run must write nothing` and `assert 3 == 0`.
- Fixed the skip invariant: `VERIFIED` and `SKIPPED_UNCHANGED` both skip only when the expected
  bronze partition parquet is present. A missing parquet or changed etag re-lands. The only new
  state-machine edge is the commented `SKIPPED_UNCHANGED -> SKIPPED_UNCHANGED` self-transition.
- `scripts/measure_incrementality.py` now records two consecutive no-change re-runs separately, and
  `06_report.py` refuses an incrementality artifact that does not prove both zero-write operations.
- Chose provenance option (a): `git_dirty` inspects measurement source/config/dependency/fixture
  inputs, not generated outputs. The three regenerated tracked Markdown paths are shared by their
  writers and the provenance filter through `lakehouse/publication.py`.
- No file under `reports/` was modified, and no command wrote to `data/lake/`.
- The task-focused regression suite passes:
  `UV_CACHE_DIR=/private/tmp/uvcache26 uv run pytest -q
  tests/lakehouse/test_idempotency.py tests/ingestion/test_manifest.py
  tests/test_publication_hygiene.py tests/test_orchestration_sensors.py`.
- Final gates: `ruff check` passes; `ruff format --check` reports `87 files already formatted`;
  strict MyPy reports `Success: no issues found in 36 source files`.
- **BLOCKED — pre-existing full-suite evidence failure:** `uv run pytest -q` has only three
  failures, all in `tests/bench/test_raw_trials_audit.py`. The tracked
  `reports/benchmarks/summary.json` names
  `reports/benchmarks/raw/trials_20260725T064742Z-e6dfad3e.jsonl`, but that raw file is absent and
  the summary has neither `raw_trials_sha256` nor `raw_trials_line_count`. Repairing that baseline
  requires restoring/regenerating files under `reports/`, which this task expressly forbids. No
  assertion was weakened.
- **Known stale artifacts by instruction:** `reports/incrementality.json` and its rendered Table 5
  still describe the prior one-rerun measurement until the owner re-runs the measurement. The
  committed diagram SVGs were not regenerated because browser use was prohibited; the authoritative
  Mermaid sources and inline documentation are current.
- **NEXT ACTION:** the owner restores the missing benchmark raw-trial evidence (or regenerates the
  smoke benchmark with `UV_CACHE_DIR=/private/tmp/uvcache26 make bench SCOPE=smoke`) and re-runs
  `UV_CACHE_DIR=/private/tmp/uvcache26 uv run pytest -q`.

## 2026-07-25 — measurement-integrity repair

- Fixed publication contracts for no-op silver builds, partially measured incrementality rows,
  dbt-child RSS, cumulative benchmark-process RSS, raw-trial audit metadata, dirty-tree provenance,
  benchmark trial run IDs, and the June-only congestion-charge analysis.
- Captured a real RED failure before implementation:
  `UV_CACHE_DIR=/private/tmp/uvcache26 uv run pytest -q tests/test_publication_hygiene.py
  tests/bench/test_raw_trials_audit.py tests/bench/test_harness_provenance.py` failed during
  collection because the new raw-trial audit module did not exist.
- The same focused command passes after implementation. The final five repository gates are recorded
  in the task handoff.
- Hand-edited `reports/incrementality.json` only to apply the new status/null schema without changing
  measured values. Hand-edited `reports/benchmarks/summary.json` only to add raw-trial audit metadata,
  identify the trials run, and mark the recorded working tree dirty; measured statistics are
  unchanged. `reports/silver_build.json` was not edited.
- The authoritative Mermaid source for the benchmark RSS label is updated. Its committed SVG remains
  stale because the exporter could not launch Chromium in this restricted environment. Regenerate it
  with `./scripts/export_diagrams.sh` when browser-based export is available.
- **Known stale artifacts:** all generated JSON reports need regeneration because `run_meta` now
  records `git_dirty`; the measurement generators with additional schema changes are especially
  stale. Do not run lake-writing stages until the external orchestrator is ready to inspect them.
- **NEXT ACTION:** let the orchestrator run the exact regeneration commands in the task handoff,
  beginning with the forced smoke silver build, then render the report and export diagrams.

The slice checklist below is the original scaffold and is not an accurate live status record.

This file is the **resume point**. On resuming a session: run `git log --oneline -15`, read this file,
re-read [`AGENT-BRIEF.md`](AGENT-BRIEF.md), then continue from the first unticked slice. Before
re-ingesting anything, query `meta._ingest_manifest` — the manifest, not memory, is the source of
truth for what has landed.

Tick a box only when its **VERIFY** block in `AGENT-BRIEF.md` §5 has actually been run and passed.
Commit after each slice and tag the boundary (`slice-0`, `slice-1`, …).

---

## Slice 0 — Skeleton, and `make count` prints a real nine-figure number *(4–6 h)*

- [ ] `pyproject.toml` finalised → `uv lock` → **`uv.lock` committed**; `uv lock --check` exits 0
- [ ] `.python-version` (3.12), `.dockerignore`, `.env.example`, `.pre-commit-config.yaml`, `Makefile`
- [ ] `cfg/schema.py` (Pydantic) + `cfg/scope_{ci,smoke,dev,full}.yaml` + `cfg/sources.yaml`
- [ ] `.github/workflows/ci.yml` **green on an empty test suite before any feature code exists**
- [ ] `ingestion/urls.py`, `ingestion/probe.py`, `lakehouse/session.py`, `00_bootstrap.py`, `scripts/verify_urls.py`
- [ ] `tests/test_config.py`, `tests/ingestion/test_urls.py` (no globs, zero-padded months, correct host)
- [ ] **DEMO 1** `make count SCOPE=dev` → `292,903,661` rows across 36 files, writes `reports/scale.json`
- [ ] **DEMO 2** `make count SCOPE=full` → 159 files, writes the measured total (whatever it is)
- [ ] VERIFY passed

## Slice 1 — Bronze landing: manifest-driven, resumable, idempotent *(8–10 h)*

- [ ] `sql/ddl/001_create_schemas.sql`, `002_create_meta_tables.sql`
- [ ] `ingestion/manifest.py` — DISCOVERED → CLAIMED → LANDED → VERIFIED / FAILED / SKIPPED_UNCHANGED
- [ ] `ingestion/landing.py` — `.tmp` + atomic `os.replace`, hive paths, `HTTP_SLEEP_S`, `MAX_FILES_PER_RUN`
- [ ] `ingestion/retry.py` — 919-byte CloudFront 403 WAF body classified `RETRY_LATER`, not `FATAL`
- [ ] `01_ingest_bronze.py --scope --services --months --dry-run --force`
- [ ] **DEMO** Ctrl-C mid-file → resume → zero `.tmp` files left → both consecutive no-change re-runs write 0 rows; missing parquet re-lands
- [ ] `tests/ingestion/test_manifest.py`, `test_retry.py`, `tests/lakehouse/test_idempotency.py` ★
- [ ] VERIFY passed

## Slice 2 — Silver: the unified schema contract across three drifting services *(6–8 h)*

- [ ] `lakehouse/conform/unified.py` — `UNIFIED_TRIP_SCHEMA`, frozen, 16 columns
- [ ] `conform/yellow.py`, `green.py`, `fhvhv.py` — all three drift axes handled by name
- [ ] `lakehouse/layout.py` (pathlib only), `lakehouse/bronze.py`, `lakehouse/silver.py`
- [ ] `02_build_silver.py` — reads bronze parquet ONLY, never re-fetches remote
- [ ] **DEMO** one query UNIONs all three services; a 2024-month and a 2025-month conform identically
- [ ] `tests/lakehouse/test_conform.py` ★, `test_schema_drift.py` ★ (injected column fails LOUDLY, by name)
- [ ] VERIFY passed

## Slice 3 — Data-quality fact table + published scorecard *(8–10 h)*

- [ ] `cfg/dq_rules.yaml` — all 14 rules; disclose the post-hoc `dropoff_after_pickup` change in `0613c2c`
- [ ] `dq/rules.py` — 14 pure predicates, zero I/O
- [ ] `dq/severity.py`, `dq/engine.py` → `gold.fct_data_quality`, `dq/report.py`
- [ ] `03_data_quality.py` + `reports/DATA-QUALITY.md`
- [ ] **DEMO** nonzero measured fail rate for `pickup_ts_in_file_month` (the 2007/2008/2009 timestamps)
- [ ] Accounting invariant asserted: `count(fct_trip) + count(quarantine_trip) == count(silver)`
- [ ] `tests/dq/test_rules.py` (50-row hand-labelled fixture), `test_engine.py` (severity gating)
- [ ] VERIFY passed

## Slice 4 — dbt marts + the first real business answer *(10–12 h)*

- [ ] dbt project: `dbt_project.yml`, `profiles.yml` (ci|dev|full), `packages.yml`, `seeds/taxi_zones.csv`
- [ ] staging → intermediate → marts; `fct_trip` **incremental**, month-partitioned, deterministic `unique_key`
- [ ] the five marts + `schema.yml` tests on every model + the two singular tests
- [ ] `macros/hive_external.sql`, `macros/assert_row_count_stable.sql`, `04_build_marts.py`
- [ ] **DEMO** `make marts SCOPE=dev && dbt test` green; CBD pre/post table answered out loud
- [ ] **The non-causality statement is written in the same breath as the number** — not deferred
- [ ] `tests/dbt/test_marts.py` ★ parity vs an independent Polars computation
- [ ] VERIFY passed

## Slice 5 — Benchmark harness: three published backends × ten queries *(8–10 h)*

- [ ] `bench/queries/q1..q10.sql`, `bench/backends.py`, `bench/profile.py`
- [ ] `bench/harness.py` — 2 warmups + 7 repeats, cold/warm, wall_ms + bytes_read + peak RSS + rows_out
- [ ] append-only JSONL into `reports/benchmarks/raw/`; `bench/stats.py` (p50/p95 + bootstrap 95 % CI)
- [ ] `05_benchmark.py` — detects `/.dockerenv`, warns loudly, tags `environment=container`
- [ ] `docs/benchmark-methodology.md` — cold-cache semantics verbatim + uncontrolled confounders listed
- [ ] **DEMO** README Table 2 fully populated at `SCOPE=dev`, including a real `Bytes read` column
- [ ] `tests/bench/test_stats.py`
- [ ] VERIFY passed (≥ 7 repeats per cell; `bytes_read` non-null everywhere)

## Slice 6 — Six ablations, and the honest verdicts *(6–8 h)*

- [ ] `bench/ablations.py` — A1 pruning · A2 codec · A3 row-group · A4 sort · A5 projection · A6 threads
- [ ] Verdicts derived **mechanically** from the bootstrap CI. Cleanup in a `finally` block.
- [ ] Ablations run at `SCOPE=dev` **only** — never `full` (disk is the binding constraint)
- [ ] **DEMO** README Table 3 with **≥ 1 NULL verdict written up as a finding**, mechanism explained
- [ ] If all six WIN: the README says so explicitly and describes the re-verification performed
- [ ] VERIFY passed

## Slice 7 — Dagster: partitioned incremental orchestration and real backfills *(8–10 h)*

- [ ] `orchestration/partitions.py` — MultiPartitions (Monthly × service)
- [ ] `assets_ingest.py`, `assets_dq.py` (`@asset_check` per rule), `assets_dbt.py` (`@dbt_assets`)
- [ ] `sensors.py` (monthly, etag-aware), `resources.py`, `definitions.py`
- [ ] Webserver on **`-p 3261`** — never the forbidden default `3000`
- [ ] **DEMO** single `(fhvhv, 2025-03)` backfill; unrelated partitions untouched; screenshot it
- [ ] **DEMO** delete `orchestration/` → `make all SCOPE=smoke` still works
- [ ] `tests/test_architecture.py` ★ (import graph + orchestration-is-optional + no `pl.read_parquet` on lake)
- [ ] VERIFY passed

## Slice 8 — Read path, reports, diagrams, and the `full` run *(8–10 h)*

- [ ] `dashboard/app.py` + three components, read-only connection, port `3260`, imports nothing from write path
- [ ] All six diagrams as `docs/diagrams/*.mmd` **and** exported `.svg`, both committed
- [ ] All nine ADRs written (0001–0009, including 0009 for the §0.3 conflict resolutions)
- [ ] `06_report.py` — the ONLY writer of published numbers; `docs-drift.yml` green
- [ ] `scripts/render_readme_tree.py`, `scripts/check_numbers.py`, `scripts/capture_screenshots.py`
- [ ] `scripts/verify_fresh_clone.sh` committed, executable, wired into CI
- [ ] Screenshots captured (congestion tab **with its caveat visible**, service mix, Dagster backfill, `make count`)
- [ ] **`full` scope executed end-to-end** — 3–4 sessions × ~40 files, `HTTP_SLEEP_S=5`, `REMOTE_THREADS=1`
- [ ] Measured total published verbatim from `reports/scale.json`; no rounding
- [ ] README rewritten per AGENT-BRIEF §7; `reports/RESULTS.md` with a `What did NOT work` section (≥ 2 entries)
- [ ] **DEMO** fresh clone → `docker compose up --build && make all SCOPE=smoke` green in < 10 min
- [ ] VERIFY passed (all five A4 checks, output pasted)

## Slice 9 — OPTIONAL, HARD-GATED: NL → SQL over the marts *(6–8 h)*

**Do not start until Slices 0–8 are complete and measured.** If skipped, `docs/adr/0008` stands.

- [ ] 30-question eval set with gold SQL over the five marts
- [ ] Deterministic keyword-template baseline (the floor)
- [ ] Execution-accuracy scoring (result-set equality, not string match)
- [ ] Table 7 with p50 **and** p95 end-to-end latency, tokens from API usage fields, USD/100q, total USD
- [ ] If it does not beat the baseline beyond binomial noise at n=30, **that is the published result**

---

## Blocked / retried three times — write it down here, move on, come back

*(empty)*

## Deviations from the brief, with the ADR that records them

*(empty)*
