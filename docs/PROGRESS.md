# Progress

Updated after the adversarial publication audit on 2026-07-30.

## Status

No audit changes are committed. The owner required a read-only Git workflow, so
commit SHAs are intentionally absent from the slice table. All regenerated
artifacts record base commit `bb615be` with a dirty working tree.

| Slice | Status | Audit outcome |
|---|---|---|
| Claim provenance | done | Generated tables, captions, findings, DQ output, lake sizes, and benchmark results were traced to repository artifacts. Unsupported or stale copies were removed. |
| Gate audit | done | Fail-open numeric, benchmark, report, link, Docker health, and fresh-copy gates were repaired with RED evidence in tests or command output. |
| Ingest and manifest | done | Incomplete counts fail; remote probe failure preserves valid terminal evidence; bronze verifies a temporary file before atomic replacement. |
| Silver and DQ | done | Content fingerprints cover the unified record; duplicate groups quarantine every member; silver invalidates on bronze content changes. |
| Scope isolation | done | Silver, dbt, marts, findings, incrementality, lake sizing, and benchmark backends use the exact effective scope. |
| Benchmark | done | Result digests now gate repeats and backends; fixed-scale aggregates remove nondeterministic float sums; summary cells and ablations recompute from raw trials. |
| Publication | done | Reports and figures were regenerated from the current artifacts. The number checker covers additional numeric forms and structural exceptions are file-scoped. |
| Visual exports | blocked | Stale SVG and dashboard PNG exports were removed. The sandbox denied Mermaid's Chromium child process and local port binding, so safe regeneration was not possible. |
| Full verification | done with blocked external gates | Pytest, coverage, lint, formatting, the published strict mypy scope, lock consistency, number provenance, secret scanning, and patch integrity pass; fresh sync, Docker, and browser-backed exports remain environment-blocked. |

## Measured smoke artifacts

All rows below use `cfg/scope_smoke.yaml`, services `yellow`, `green`, and
`fhvhv`, month `2025-06`, base commit `bb615be`, and a dirty working tree.

| Artifact | Recorded result | Regenerator |
|---|---|---|
| `reports/silver_build.json` | 3 partitions; 24,240,359 rows; 913,051,553 bytes; 10.065 seconds; 3.418 GB peak RSS. | `UV_NO_SYNC=1 uv run --no-sync python 02_build_silver.py --scope smoke --force` |
| `reports/dq_summary.json` | 39 rule-partition cells; 68,935 quarantined rows; 0.2844% of silver; 3.802 seconds; 3.2279 GB peak RSS. | `UV_NO_SYNC=1 uv run --no-sync python 03_data_quality.py --scope smoke` |
| `reports/marts_build.json` | 24,171,424 fact rows plus 68,935 quarantined rows equals 24,240,359 silver rows; 57.539 seconds; 13.812 GB dbt-child peak RSS. | `UV_NO_SYNC=1 uv run --no-sync python 04_build_marts.py --scope smoke` |
| `reports/lake_size.json` | 7,994,131,182 local bytes, reported as 7.4451 GB. | `UV_NO_SYNC=1 uv run --no-sync python scripts/lake_size.py --scope smoke` |
| `reports/benchmarks/summary.json` | 60 cells; 17 ablation rows; 539 published raw trials; 136.78 seconds; verdict counts are 8 WIN, 2 NULL, and 1 REGRESSION. | `UV_NO_SYNC=1 uv run --no-sync python 05_benchmark.py --scope smoke --backends local_parquet_hive,local_parquet_flat,duckdb_native --ablations all` |
| `reports/findings.json` | 6 caveated findings computed from the exact smoke-scope marts. | `UV_NO_SYNC=1 uv run --no-sync python scripts/measure_findings.py --scope smoke` |
| `reports/incrementality.json` | Initial build timing and idempotency are not measured. Both remote no-change reruns are also not measured because upstream HEAD requests failed. The retained row count is 24,240,359 and the filesystem assertion observed 0 temporary files. | `UV_NO_SYNC=1 uv run --no-sync python scripts/measure_incrementality.py --scope smoke` |

The dev remote count remains in `reports/scale.json`; its own run metadata and
regenerator are published beside Table 1. It was not rerun during this audit
because the task capped downloads and the retained artifact already records its
source scope and command.

## Decisions

- Do not convert an unavailable probe into a zero or a false idempotency result.
- Publish no stale screenshot or SVG. A missing, explained export is preferable
  to a visual that contradicts its generator.
- Hash every unified non-identifier field for duplicate detection.
- Use a window predicate for duplicate groups so all copies cross the same DQ
  boundary.
- Compare benchmark results exactly after fixed-scale SQL aggregation; do not
  add a floating tolerance that could hide backend differences.
- Keep report writes isolated when `REPORTS_PATH` is set so fresh-copy
  verification cannot mutate the source tree.

## BLOCKED

### Upstream idempotency verification

The audit environment cannot complete CloudFront HEAD requests. The report now
states “not measured.” Re-run where outbound access is available:

```bash
UV_NO_SYNC=1 uv run --no-sync python scripts/measure_incrementality.py --scope smoke
UV_NO_SYNC=1 uv run --no-sync python 06_report.py --scope smoke
```

### SVG exports

Mermaid CLI was recovered from the local npm cache, but the sandbox denied its
Chrome child process. Regenerate and inspect the exports outside this sandbox:

```bash
./scripts/export_diagrams.sh
make diagrams-check
```

### Dashboard screenshots

The sandbox denied binding the assigned dashboard port. Regenerate the seeded
screenshots where local port binding is allowed:

```bash
UV_NO_SYNC=1 uv run --no-sync python scripts/capture_screenshots.py
```

### Fresh environment sync

The local sandbox cannot resolve packages from the network, and its offline uv
cache lacks `pydeck==0.9.3`, which the locked dashboard extra requires. The
isolated verifier stops at `uv sync --frozen --all-extras`. CI remains the
intended networked fresh-clone proof:

```bash
./scripts/verify_fresh_clone.sh
```

## Known issues

- The public Git history contains prior AI attribution and forbidden punctuation.
  Rewriting published history requires an owner-authorized Git operation and was
  not attempted.
- `docs/AGENT-BRIEF.md` is tracked historical planning material. It is retained
  because repository instructions require it, but the owner should decide
  whether it belongs in the public index.
- The full configured scope has not been executed.

## NEXT ACTION

Review the complete unstaged diff and the evidence commands in this file before
committing any worktree change. Keep the blocked exports and idempotency result
unpublished until they can be regenerated in an environment that permits
Chromium child processes, local ports, and upstream HEAD requests.
