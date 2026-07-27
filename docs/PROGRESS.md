# PROGRESS — `26-nyc-mobility-lakehouse`

## Diagram label containment repair

Status: source and gate changes are implemented. Rendered verification and SVG
export remain blocked by the managed sandbox.

- Baseline SHA: `2ab60dc0ada66114daf781af5d4eb8c079ae74e0`.
- Source changes: every Mermaid file and Markdown block now has the required
  top-level `htmlLabels: false` directive. Flowcharts retain the flowchart
  spacing configuration. Sequence and state diagrams use only the top-level
  directive.
- Label changes: long benchmark notes are wrapped at token boundaries, long
  identifiers are kept intact, and partition-pruning edges no longer enter
  through a subgraph title.
- Export changes: `scripts/export_diagrams.sh` no longer runs an SVG widening
  postprocessor and accepts `MMDC_BIN`. `make diagrams-check` is wired into CI.
- RED and final render command:
  `MMDC_BIN=<supplied mmdc> python3 scripts/check_diagram_text.py`.
  Both runs reached Mermaid CLI, then failed before rendering because Chrome
  could not start inside the sandbox. The checker did not print `OK`.
- Passing local gates:
  `UV_CACHE_DIR=/private/tmp/uvcache26 uv run pytest -q`;
  `UV_CACHE_DIR=/private/tmp/uvcache26 uv run python scripts/check_numbers.py`;
  ruff check, ruff format check, mypy strict, static directive coverage, duplicate
  sequence-block parity, shell syntax, Makefile dry-run, and workflow YAML parsing.
- Known issue: all committed SVG exports are stale. Their existing rendered files
  still fail `python3 scripts/check_diagram_text.py docs/diagrams/*.svg`.
- BLOCKED: the sandbox also denies `.git/index.lock`, so no commit SHA exists for
  this repair.

## 1. Repository state

Baseline audited at `63f5384`; the reproducibility repair described here is committed.
The audit used `git log --oneline`, `git ls-files`, `make help`,
`cat reports/RESULTS.md`, and `cat docs/PROGRESS.md` before any edit.

Verified locally in this repair:

- the full offline pytest suite, lint, format, and strict type gates;
- `06_report.py --render-only` from the committed JSON artifacts, with unchanged
  protected document hashes;
- the repository-wide Markdown number gate.

Implemented paths in tracked code:

- the offline `SCOPE=ci` pipeline path, the remote footer-count path, bronze landing,
  silver conformance, the data-quality fact table, dbt marts, the local benchmark
  harness, ablations, report rendering, dashboard code, and Dagster wrappers.

Committed prior-run measurement evidence covers the lake/build/findings at
`SCOPE=smoke`, the remote row count at `SCOPE=dev`, and the benchmark sweep at
`SCOPE=smoke`.

Final local gates after this repair:

- `UV_CACHE_DIR=/private/tmp/uvcache26 uv run ruff check .` →
  `All checks passed!`
- `UV_CACHE_DIR=/private/tmp/uvcache26 uv run ruff format --check .` →
  `88 files already formatted`
- `UV_CACHE_DIR=/private/tmp/uvcache26 uv run pytest -q` → completed at
  `[100%]` with exit status 0.
- `UV_CACHE_DIR=/private/tmp/uvcache26 uv run mypy --strict cfg ingestion lakehouse dq bench`
  → `Success: no issues found in 36 source files`
- `UV_CACHE_DIR=/private/tmp/uvcache26 uv run python scripts/check_numbers.py`
  → `PASS: checked 21 tracked Markdown document(s); every numeric token is
  artifact-backed or explicitly justified.`

What does not have completed evidence:

- the `SCOPE=full` count/backfill/build has never run;
- `remote_httpfs` has no published benchmark trial;
- Slice 7 has wrapper code but no recorded Dagster partition-backfill demonstration;
- the fresh-clone verifier PASSES on the host path, run by the session orchestrator
  against committed HEAD:
  `UV_CACHE_DIR=/private/tmp/uvcache26 USE_DOCKER=0 ./scripts/verify_fresh_clone.sh`
  -> `PASS (host fallback: Docker explicitly disabled with USE_DOCKER=0 - dashboard
  health NOT checked).` The DOCKER path could NOT be verified on this machine:
  `docker compose build` fails with
  `error getting credentials - err: exec: "docker-credential-osxkeychain": executable
  file not found in $PATH`, which is a broken local Docker credential helper, not a
  repository fault. `USE_DOCKER=1` correctly refuses to fall back. The dashboard
  health assertion is therefore still unproven;
- `docs/diagrams/partition-pruning.mmd` is synced to the current A1 result, but its
  exported SVG was not regenerated because browser use was prohibited.

## 2. Slice status

The tracked brief defines ten numbered slices, 0 through 9; it does not define 79
slices. The interrupted implementation left Slices 7 and 8 partial, and Slice 9
never started.

| Slice | Status | Verified repository evidence |
|---|---|---|
| 0 — configuration and remote count | **Partial against the original VERIFY block** | Implemented in `f7f0cd2` and corrected in `e6359f1`; `SCOPE=dev` was measured, but the required `SCOPE=full` count was not run. |
| 1 — bronze landing | **Done at the published smoke scope** | Implemented in `9e45b1e`; consecutive-rerun idempotency was repaired in `128cf36`, and the current incrementality artifact records both no-change reruns. |
| 2 — silver contract | **Done at the published smoke scope** | Implemented in `9e45b1e`; the current forced-build artifact is from `128cf36`. |
| 3 — DQ fact table | **Done at the published smoke scope** | Implemented in `9e45b1e`; threshold change isolated in `0613c2c`; current DQ artifact is from `128cf36`. |
| 4 — dbt marts | **Done at the published smoke scope** | Implemented in `fd8cd8f`; dependency and path fixes are in `d789eec` and `e1980c0`; current artifact is from `128cf36`. The congestion result is descriptive because the lake has no pre-period. |
| 5 — benchmark harness | **Done for three local backends** | Implemented in `24b875d`; raw published observations added in `c46e7f2`; `remote_httpfs` remains excluded. |
| 6 — ablations | **Done at the published smoke scope** | Implemented in `24b875d`; the remeasured summary and generated results are in `63f5384`. |
| 7 — Dagster orchestration | **Partial** | Wrapper modules landed in WIP commit `8694681`; no tracked Dagster backfill screenshot or completed VERIFY evidence exists. |
| 8 — read path, reports, diagrams, full run | **Partial** | Read path/verifier in `2ee094f`; diagrams/docs in `d429605`; remediation in the five commits after `8694681`. The full run and an end-to-end fresh-clone verifier run are missing. |
| 9 — optional NL-to-SQL | **Not started** | ADR-0008 records the deliberate decision not to add it before the lakehouse work is complete. |

## 3. Commit ledger

| Commit | What changed |
|---|---|
| `1fe2b6e` | Scaffolded the specification, placeholder README, licence, and dependency pins. |
| `f7f0cd2` | Added Slice 0 configuration, remote counting, bootstrap/session code, CI skeleton, tests, and initial scale evidence. |
| `e6359f1` | Added per-scope scale artifacts and the measured `SCOPE=dev` count. |
| `9e45b1e` | Added bronze landing, manifest/retry logic, silver conformance, DQ engine/report, and their tests. |
| `0613c2c` | Raised the `dropoff_after_pickup` threshold after measuring the observed distribution. |
| `fd8cd8f` | Added dbt marts, the accounting invariant, benchmark statistics primitives, and architecture tests. |
| `24b875d` | Added the benchmark harness, six ablations, report renderer, ADRs, and first generated README/results. |
| `2ee094f` | Added the Streamlit read path, Docker files, committed sample, and initial fresh-clone verifier. |
| `d789eec` | Made the marts path run `dbt deps` when packages are absent. |
| `e1980c0` | Resolved relative lake/report paths against the repository root. |
| `d429605` | Added architecture/methodology docs, Mermaid sources/exports, and generated figures. |
| `8694681` | Preserved interrupted WIP: Dagster wrappers, dashboard screenshots, data docs, and changelog. |
| `e8c1d00` | Added `DATA_NOTICE.md`, corrected sample metadata, and removed unverifiable data claims. |
| `c925d4a` | Repaired measurement integrity for no-op builds, RSS attribution, raw-trial metadata, provenance, and congestion wording. |
| `128cf36` | Fixed second-rerun idempotency and centralized publication/provenance path handling. |
| `c46e7f2` | Committed the published benchmark observations and tied the summary to their line count and checksum. |
| `63f5384` | Remeasured the committed reports and regenerated the published results after the integrity repairs. |

## 4. Decisions

| ADR | Decision and reason |
|---|---|
| [ADR-0001](adr/0001-duckdb-remote-parquet-over-bulk-download.md) | Query remote Parquet first and land only deliberate partitions, avoiding an unnecessary bulk source copy. |
| [ADR-0002](adr/0002-data-provenance-and-redistribution.md) | Commit only the attributed sample and zone seed; keep the derived lake ignored so it cannot become a stale second source. |
| [ADR-0003](adr/0003-cloudfront-waf-rate-limit-mitigation.md) | Use bounded, rate-shaped, resumable landing because CloudFront can enter a WAF penalty state. |
| [ADR-0004](adr/0004-medallion-boundaries-and-unified-schema.md) | Keep bronze byte-faithful, make silver the sole conformed shape, and fail unknown schema drift by name. |
| [ADR-0005](adr/0005-dagster-as-a-thin-wrapper-not-the-core.md) | Keep correctness in the manifest/CLI packages so Dagster remains removable orchestration. |
| [ADR-0006](adr/0006-dbt-core-pinned-below-1.12-for-dagster-dbt.md) | Pin the compatible dbt/Dagster set rather than widening a dependency constraint silently. |
| [ADR-0007](adr/0007-benchmarks-run-on-host-not-in-docker.md) | Publish host-native storage timings because Docker Desktop changes the I/O path being measured. |
| [ADR-0008](adr/0008-no-llm-component-and-why.md) | Do not add an LLM component that would dilute the data-engineering thesis without a proper evaluation. |
| [ADR-0009](adr/0009-root-file-budget.md) | Exempt numbered pipeline entrypoints from the root budget, keep one PRAGMA writer, and state the limits of numeric set-membership checking. |
| [ADR-0010](adr/0010-layering-exemption-for-the-cli-composition-root.md) | Permit the single CLI composition root to wire ingestion while preserving the package layering rule elsewhere. |

## 5. BLOCKED

These items were blocked in this repair by the explicit no-report-regeneration,
no-lake-write, no-browser, and no-full-verifier constraints.

1. **Docker fresh-clone proof.** After reviewing and committing this repair so the
   clone contains it, run:

   ```bash
   UV_CACHE_DIR=/private/tmp/uvcache26 USE_DOCKER=1 ./scripts/verify_fresh_clone.sh
   ```

2. **Host-fallback fresh-clone proof and its deliberately limited PASS.** After
   reviewing and committing this repair, run:

   ```bash
   UV_CACHE_DIR=/private/tmp/uvcache26 USE_DOCKER=0 ./scripts/verify_fresh_clone.sh
   ```

3. **Scale provenance repair.** This rewrites `reports/scale.json` and
   `reports/scale_dev.json`, so it was prohibited in this task. Run:

   ```bash
   UV_CACHE_DIR=/private/tmp/uvcache26 make count SCOPE=dev
   ```

4. **Partition-pruning SVG sync.** The Mermaid source is current; browser-based
   export was prohibited. Run:

   ```bash
   ./scripts/export_diagrams.sh
   ```

5. **Full scope.** Check disk, measure, then resume the bounded ingest command until
   the manifest reports the whole configured scope landed before building downstream:

   ```bash
   UV_CACHE_DIR=/private/tmp/uvcache26 make guard-full-disk
   UV_CACHE_DIR=/private/tmp/uvcache26 make count SCOPE=full
   UV_CACHE_DIR=/private/tmp/uvcache26 make ingest SCOPE=full MAX_FILES_PER_RUN=40 HTTP_SLEEP_S=5
   UV_CACHE_DIR=/private/tmp/uvcache26 make silver SCOPE=full
   UV_CACHE_DIR=/private/tmp/uvcache26 make dq SCOPE=full
   UV_CACHE_DIR=/private/tmp/uvcache26 make marts SCOPE=full
   UV_CACHE_DIR=/private/tmp/uvcache26 make report SCOPE=full
   ```

## 6. Known issues and unverified behavior

- `remote_httpfs` is implemented in `bench/backends.py` but absent from the
  published sweep. The owner reports that one upstream trial can take minutes
  against the CloudFront WAF; no raw remote trial exists in the committed evidence,
  so this repair did not independently verify a duration.
- `reports/scale.json` lacks `run_meta.git_dirty`; its byte-identical per-scope copy
  `reports/scale_dev.json` does too. The generated report therefore labels the
  published remote-count provenance as “working-tree state not recorded —
  reproducibility unverified.”
- The congestion-charge analysis observes June 2025 only, entirely after the charge
  took effect. It has no observed pre-period, control group, or causal estimate.
- The `SCOPE=full` window has not been counted or built. No full-scope row count,
  footprint, duration, memory peak, DQ rate, mart result, or benchmark is published.
- The revised `scripts/verify_fresh_clone.sh` was checked with `bash -n` only. Neither
  its Docker path nor host fallback was executed end-to-end in this repair.
- `docs/diagrams/partition-pruning.svg` still contains the pre-remeasurement A1
  result. The `.mmd` source and `docs/architecture.md` are current; export remains
  blocked above.
- The numeric gate now covers every tracked Markdown file and more numeric formats,
  but it still accepts a rendering found anywhere in the artifact set. It does not
  bind one prose claim to one artifact field.

## 7. Measured evidence register

All values below were read from the committed `reports/*.json` files in this
session. The JSON remains authoritative; Tables 1–6 in
[`reports/RESULTS.md`](../reports/RESULTS.md) and the scorecard in
[`reports/DATA-QUALITY.md`](../reports/DATA-QUALITY.md) are generated views.

| Artifact | Verified measured contents | Config and regeneration command |
|---|---|---|
| `reports/scale.json` and byte-identical `scale_dev.json` | `dev`; 36 files; 292,903,661 rows: yellow 48,722,602, green 591,375, fhvhv 243,589,684; 6,803,726,928 source bytes; 211.5 s; 0.0662 GB peak RSS. | `cfg/scope_dev.yaml`; `UV_CACHE_DIR=/private/tmp/uvcache26 make count SCOPE=dev` |
| `reports/ancient_timestamps_yellow_2025.json` | 12 files and 48,722,602 rows scanned; 29 out-of-year rows; 0.00006%; 204.4 s; 0.3178 GB peak RSS. Offending month counts: 2007-12: 1, 2008-12: 1, 2009-01: 6, 2024-12: 21. | yellow, year 2025, remote thread 1; `UV_CACHE_DIR=/private/tmp/uvcache26 uv run python scripts/probe_ancient_timestamps.py --service yellow --year 2025` |
| `reports/silver_build.json` | `smoke`; 3 partitions; 24,240,359 rows; 913,091,569 bytes; 7.9 s; 3.326 GB peak RSS. Per service: yellow 4,322,960, green 49,390, fhvhv 19,868,009 rows. | `cfg/scope_smoke.yaml`; `UV_CACHE_DIR=/private/tmp/uvcache26 uv run python 02_build_silver.py --scope smoke --force` |
| `reports/dq_summary.json` | `smoke`; 3 partitions; 14 rules; 24,240,359 rows checked; 68,933 quarantined; 0.2844%; 2.0 s; 2.3195 GB peak RSS. All 14 per-rule checked/failed/rate/threshold values are rendered in RESULTS Table 4 and DATA-QUALITY. | `cfg/scope_smoke.yaml` + `cfg/dq_rules.yaml`; `UV_CACHE_DIR=/private/tmp/uvcache26 make dq SCOPE=smoke` |
| `reports/marts_build.json` | `smoke`; 24,171,426 clean fact rows + 68,933 quarantined = 24,240,359 silver rows; invariant true; 20.2 s; dbt child peak RSS 6.8227 GB. Mart rows: dim_date 30, dim_zone 265, congestion 41, driver economics 6, OD matrix 389,214, service mix 3, zone-hour demand 87,313. | `cfg/scope_smoke.yaml`, dbt target `dev`; `UV_CACHE_DIR=/private/tmp/uvcache26 make marts SCOPE=smoke` |
| `reports/lake_size.json` | bronze 569,934,669 bytes / 0.5308 GB / 3 partitions; silver 913,091,569 / 0.8504 GB / 3; catalogue 5,241,843,712 / 4.8818 GB; total 6,724,869,950 / 6.263 GB. Exact relation row counts are retained under `catalogue_relations`. | current smoke lake; `UV_CACHE_DIR=/private/tmp/uvcache26 make lake-size` |
| `reports/incrementality.json` | initial recorded build 3 partitions / 24,240,359 rows; rerun 1 wrote 0 rows in 1.0 s at 0.1499 GB; rerun 2 wrote 0 rows in 0.7 s at 0.1499 GB; both skipped all 3 partitions; 0 orphan `.tmp` files. Initial wall/RSS fields are explicitly unmeasured. | `cfg/scope_smoke.yaml`; `UV_CACHE_DIR=/private/tmp/uvcache26 uv run python scripts/measure_incrementality.py --scope smoke` |
| `reports/findings.json` | 6 caveated findings: busiest zone 550,537 trips; busiest/quietest hours 1,433,175 / 349,796, delta 1,083,379 and 309.72%; CBD fee share 9,772,321 of 24,171,426 or 40.43%; charged/uncharged fares $43.67 / $26.99, delta $16.68 or 61.78%; collected fee $12,312,335.75; driver share 61.63% over 19,868,009 fhvhv trips. | `cfg/scope_smoke.yaml`; `UV_CACHE_DIR=/private/tmp/uvcache26 uv run python scripts/measure_findings.py --scope smoke` |
| `reports/benchmarks/summary.json` | `smoke`; 60 backend/query/mode cells, each with 7 recorded repeats after 2 warmups; 17 ablation rows; 9 WIN and 2 REGRESSION verdicts; 83.8 s benchmark wall time; 3.0303 GB cumulative process high-water after the run. All cell p50/p95/bytes/RSS values are in RESULTS Table 2; every ablation median/delta/CI/size/verdict is in Table 3. Raw evidence: 539 lines with the checksum recorded in the artifact. | `cfg/scope_smoke.yaml` + `cfg/bench.yaml`, seed 1337; `UV_CACHE_DIR=/private/tmp/uvcache26 make bench SCOPE=smoke` and `UV_CACHE_DIR=/private/tmp/uvcache26 make ablations SCOPE=smoke` |

## 8. NEXT ACTION

Run the diagram exporter and geometry checker in an environment that permits
Mermaid CLI to launch Chrome, inspect every exported SVG, then commit the scoped
repair:

```bash
export MMDC_BIN="/private/tmp/claude-501/-Users-armandogonzalez-Downloads-Claude-Deep-Research-Claude-Code/c2be8eaa-de57-4b28-9bab-5a3420aace0f/scratchpad/tools/node_modules/.bin/mmdc"
./scripts/export_diagrams.sh
python3 scripts/check_diagram_text.py
```

Do not commit until the checker prints `OK`.
