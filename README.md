# NYC Mobility Lakehouse — a medallion lakehouse on one laptop, with measured storage tradeoffs

![Python](https://img.shields.io/badge/python-3.12-blue)
![DuckDB](https://img.shields.io/badge/duckdb-1.5.5-yellow)
![dbt](https://img.shields.io/badge/dbt--duckdb-1.10.1-orange)
![License](https://img.shields.io/badge/license-MIT-green)

A local, cloud-free medallion lakehouse over real NYC for-hire trip records: DuckDB
queries the city's Parquet **remotely over HTTP range requests**, lands a
hive-partitioned lake, conforms three genuinely-drifting source schemas onto one
frozen 16-column spine, and publishes a 14-rule data-quality **fact table** plus a
storage benchmark whose verdicts are assigned by a bootstrap confidence interval
rather than by the author.

**292,903,661 trip records** were counted across 36 remote Parquet files in 211.5 s at
a peak RSS of **0.07 GB** — footer reads only, nothing downloaded. The lake built and
published here holds **24,240,359 rows** from 2025-06.

## The three business questions, before any technology

1. **Where and when is demand, by zone and hour?** → `mart_zone_hour_demand`, `mart_od_matrix`
2. **What do the observed June 2025 trips show about the Manhattan CBD congestion charge?** → `mart_congestion_pricing_impact`
3. **What share of an fhvhv passenger fare reaches the driver?** → `mart_driver_economics`

**Focus** — lakehouse engineering and storage-layout measurement ·
**Data** — [NYC TLC](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page)
yellow + green + fhvhv, 2022-01 → 2026-05 available (159 files), published numbers from
a named bounded scope ·
**Stack** — Python 3.12 · DuckDB 1.5.5 · dbt-duckdb 1.10.1 · Dagster 1.13.15 ·
Streamlit · Docker ·
**Output** — a medallion lake + 5 marts + a 14-rule DQ fact table + a benchmark with
confidence intervals

📄 **[Read the full results & analysis →](reports/RESULTS.md)**

---

## The one rule this repository is built around

**If a number cannot be traced to a JSON artifact produced by a `make` target, it does
not appear here.**

`06_report.py` is the only writer of published numbers. Everything below is rendered
from `reports/*.json`, and `.github/workflows/docs-drift.yml` re-renders it in CI and
**fails the build on any diff** — so a hand-edited number is a build failure, not a
matter of good intentions. A measurement that was not taken renders as an em dash with
a stated reason, never as a zero.

This matters because the failure mode is common and expensive. Elsewhere in this
portfolio a repository published an AUC of 0.964 produced by training on synthetic data
whose labels were an *input* to the generator. The number was meaningless and the
repository was worse than if it had published nothing. This one is the structural
opposite: **a NULL result honestly measured is a legitimate finding, and four of them
are published below.**

<!-- BEGIN GENERATED: 06_report.py -->

## Key findings



- **292,903,661 real NYC trip records** counted across 36 remote Parquet files in 211.5 s at a peak RSS of 0.07 GB, against a stated 24.0 GB ceiling — footer reads only, nothing downloaded.
- **29 of 48,722,602 yellow 2025 rows (0.000060%) carry a pickup timestamp outside 2025** — including 2007-12 (1), 2008-12 (1), 2009-01 (6), 2024-12 (21). The city's own 2025 files contain trips dated 2007 and 2008.
- **37.2955% of 4,372,350 checked rows fail `fare_components_reconcile`** (green, yellow), a rule this project defines in `cfg/dq_rules.yaml`. TLC publishes no reconciliation contract, so this measures disagreement with a rule stated here, not a defect the publisher acknowledges.
- **Something that did not work:** `a1_partition_pruning` / hive service=/year=/month= changed nothing measurable — Δ -5.3 ms, 95% CI [-12.0, +2.3], verdict **NULL**. The interval contains zero, so the harness assigned the word, not the author.

## Results



### Table 1 — Lakehouse scale and build



| Layer | Files | Rows | On-disk (GB) | Build wall-clock (s) | Peak RSS (GB; gold = dbt child) | Throughput (rows/s) |
|---|---:|---:|---:|---:|---:|---:|
| remote source | 36 | 292,903,661 | 6.34 | 211.5 | 0.07 | 1.39 M rows/s |
| bronze | 3 | 24,240,359 | 0.53 | — | — | — |
| silver | 3 | 24,240,359 | 0.85 | — | — | — |
| gold (DuckDB catalog file) | 8 | 24,171,426 | 4.89 | 39.2 | — | 0.62 M rows/s |
| **TOTAL** | | | **6.27** | **253.8** | **2.24** | |

<sub>The recorded silver run built no partitions (all 3 were skipped as unchanged), so its metadata-scan wall-clock, parent RSS, and throughput are not build measurements and render as em dashes. Produce a build measurement with `UV_CACHE_DIR=/private/tmp/uvcache26 uv run python 02_build_silver.py --scope smoke --force`.</sub>
<sub>Gold peak RSS renders as an em dash because this legacy artifact measured only the thin Python parent, not the dbt child that performed the build. Regenerate with `UV_CACHE_DIR=/private/tmp/uvcache26 uv run python 04_build_marts.py --scope smoke --force`.</sub>

<sub>The `remote source` row was measured at **SCOPE=dev** (`make count SCOPE=dev`, footer reads only, nothing downloaded). The bronze/silver/gold rows are the lake actually built, at **SCOPE=smoke**. Reproduce: `make count SCOPE=dev && make all SCOPE=smoke`. Commit `f7f0cd2 (working-tree state not recorded — reproducibility unverified)`. MacBook Pro, Apple Silicon, 10 cores (4 performance + 6 efficiency), 32 GB, host-native — not Docker (see [ADR-0007](docs/adr/0007-benchmarks-run-on-host-not-in-docker.md)).</sub>

<sub>Storage note: the `gold (DuckDB catalog file)` figure is the size of the whole `nyc.duckdb` file. That catalogue also holds a benchmark-native copy of silver and dbt backup relations, so the figure is an **upper bound** on the gold marts rather than their size. `reports/lake_size.json` records relation row counts as supporting evidence; DuckDB does not expose a per-relation byte breakdown here.</sub>

### Table 2 — Query latency by storage backend



| # | Query | Backend | Mode | Rows out | p50 (ms) | p95 (ms) | Bytes read (MB) | Process peak RSS (GB, cumulative) | Speedup vs remote |
|---|---|---|---|---:|---:|---:|---:|---:|---:|
| 1 | `q10_projection_narrow` | `duckdb_native` | cold | 1 | 16.7 | 27.0 | — | 1.12 | — |
| 2 | `q10_projection_narrow` | `duckdb_native` | warm | 1 | 7.6 | 8.6 | — | 1.12 | — |
| 3 | `q10_projection_narrow` | `local_parquet_flat` | cold | 1 | 34.5 | 39.9 | 0.1 | 0.96 | — |
| 4 | `q10_projection_narrow` | `local_parquet_flat` | warm | 1 | 34.0 | 48.9 | 0.1 | 0.96 | — |
| 5 | `q10_projection_narrow` | `local_parquet_hive` | cold | 1 | 26.4 | 39.6 | 0.1 | 0.96 | — |
| 6 | `q10_projection_narrow` | `local_parquet_hive` | warm | 1 | 29.6 | 38.7 | 0.1 | 0.96 | — |
| 7 | `q1_full_scan_agg` | `duckdb_native` | cold | 1 | 16.7 | 26.3 | — | 0.96 | — |
| 8 | `q1_full_scan_agg` | `duckdb_native` | warm | 1 | 10.4 | 14.5 | — | 0.96 | — |
| 9 | `q1_full_scan_agg` | `local_parquet_flat` | cold | 1 | 22.6 | 27.1 | 0.1 | 0.96 | — |
| 10 | `q1_full_scan_agg` | `local_parquet_flat` | warm | 1 | 30.7 | 36.4 | 0.1 | 0.96 | — |
| 11 | `q1_full_scan_agg` | `local_parquet_hive` | cold | 1 | 30.8 | 33.6 | 0.1 | 0.20 | — |
| 12 | `q1_full_scan_agg` | `local_parquet_hive` | warm | 1 | 31.5 | 42.4 | 0.1 | 0.20 | — |
| 13 | `q2_partition_point` | `duckdb_native` | cold | 1 | 24.0 | 36.7 | — | 0.96 | — |
| 14 | `q2_partition_point` | `duckdb_native` | warm | 1 | 19.6 | 21.6 | — | 0.96 | — |
| 15 | `q2_partition_point` | `local_parquet_flat` | cold | 1 | 27.8 | 35.9 | 0.0 | 0.96 | — |
| 16 | `q2_partition_point` | `local_parquet_flat` | warm | 1 | 33.5 | 70.1 | 0.0 | 0.96 | — |
| 17 | `q2_partition_point` | `local_parquet_hive` | cold | 1 | 26.4 | 31.8 | 0.1 | 0.20 | — |
| 18 | `q2_partition_point` | `local_parquet_hive` | warm | 1 | 26.5 | 38.7 | 0.1 | 0.20 | — |
| 19 | `q3_high_card_groupby` | `duckdb_native` | cold | 43,485 | 112.7 | 141.1 | 147.2 | 0.96 | — |
| 20 | `q3_high_card_groupby` | `duckdb_native` | warm | 43,485 | 138.0 | 154.0 | 147.2 | 0.96 | — |
| 21 | `q3_high_card_groupby` | `local_parquet_flat` | cold | 43,485 | 156.9 | 165.3 | 0.1 | 0.96 | — |
| 22 | `q3_high_card_groupby` | `local_parquet_flat` | warm | 43,485 | 199.6 | 220.5 | 0.1 | 0.96 | — |
| 23 | `q3_high_card_groupby` | `local_parquet_hive` | cold | 43,485 | 159.1 | 165.7 | 0.1 | 0.31 | — |
| 24 | `q3_high_card_groupby` | `local_parquet_hive` | warm | 43,485 | 164.0 | 213.6 | 0.1 | 0.31 | — |
| 25 | `q4_topn_sort` | `duckdb_native` | cold | 50 | 26.1 | 29.4 | 48.2 | 0.96 | — |
| 26 | `q4_topn_sort` | `duckdb_native` | warm | 50 | 35.7 | 41.3 | 48.2 | 0.96 | — |
| 27 | `q4_topn_sort` | `local_parquet_flat` | cold | 50 | 41.0 | 59.2 | 0.1 | 0.96 | — |
| 28 | `q4_topn_sort` | `local_parquet_flat` | warm | 50 | 51.0 | 62.5 | 0.1 | 0.96 | — |
| 29 | `q4_topn_sort` | `local_parquet_hive` | cold | 50 | 43.6 | 49.7 | 0.1 | 0.32 | — |
| 30 | `q4_topn_sort` | `local_parquet_hive` | warm | 50 | 44.6 | 57.3 | 0.1 | 0.32 | — |
| 31 | `q5_zone_join` | `duckdb_native` | cold | 8 | 145.6 | 187.0 | 48.5 | 0.96 | — |
| 32 | `q5_zone_join` | `duckdb_native` | warm | 8 | 160.6 | 220.2 | 48.5 | 0.96 | — |
| 33 | `q5_zone_join` | `local_parquet_flat` | cold | 8 | 184.1 | 193.3 | 0.3 | 0.96 | — |
| 34 | `q5_zone_join` | `local_parquet_flat` | warm | 8 | 233.0 | 281.0 | 0.3 | 0.96 | — |
| 35 | `q5_zone_join` | `local_parquet_hive` | cold | 8 | 170.9 | 203.2 | 0.3 | 0.36 | — |
| 36 | `q5_zone_join` | `local_parquet_hive` | warm | 8 | 180.6 | 205.6 | 0.3 | 0.36 | — |
| 37 | `q6_window` | `duckdb_native` | cold | 7,859 | 87.1 | 99.1 | 147.2 | 0.96 | — |
| 38 | `q6_window` | `duckdb_native` | warm | 7,859 | 123.6 | 133.3 | 147.2 | 0.96 | — |
| 39 | `q6_window` | `local_parquet_flat` | cold | 7,859 | 121.1 | 151.2 | 0.1 | 0.96 | — |
| 40 | `q6_window` | `local_parquet_flat` | warm | 7,859 | 142.4 | 165.5 | 0.1 | 0.96 | — |
| 41 | `q6_window` | `local_parquet_hive` | cold | 7,859 | 126.3 | 140.9 | 0.1 | 0.46 | — |
| 42 | `q6_window` | `local_parquet_hive` | warm | 7,859 | 134.0 | 140.6 | 0.1 | 0.51 | — |
| 43 | `q7_od_selfjoin` | `duckdb_native` | cold | 3,873 | 56.1 | 97.6 | 96.5 | 0.96 | — |
| 44 | `q7_od_selfjoin` | `duckdb_native` | warm | 3,873 | 66.6 | 91.7 | 96.5 | 0.96 | — |
| 45 | `q7_od_selfjoin` | `local_parquet_flat` | cold | 3,873 | 103.0 | 131.5 | 0.1 | 0.96 | — |
| 46 | `q7_od_selfjoin` | `local_parquet_flat` | warm | 3,873 | 122.6 | 175.0 | 0.1 | 0.96 | — |
| 47 | `q7_od_selfjoin` | `local_parquet_hive` | cold | 3,873 | 88.9 | 101.3 | 0.1 | 0.52 | — |
| 48 | `q7_od_selfjoin` | `local_parquet_hive` | warm | 3,873 | 106.6 | 159.0 | 0.1 | 0.52 | — |
| 49 | `q8_needle` | `duckdb_native` | cold | 0 | 4.2 | 4.9 | 6.0 | 0.96 | — |
| 50 | `q8_needle` | `duckdb_native` | warm | 0 | 1.9 | 2.5 | 6.0 | 0.96 | — |
| 51 | `q8_needle` | `local_parquet_flat` | cold | 0 | 88.2 | 112.3 | 0.1 | 0.96 | — |
| 52 | `q8_needle` | `local_parquet_flat` | warm | 0 | 93.9 | 112.6 | 0.1 | 0.96 | — |
| 53 | `q8_needle` | `local_parquet_hive` | cold | 0 | 98.3 | 114.7 | 0.1 | 0.92 | — |
| 54 | `q8_needle` | `local_parquet_hive` | warm | 0 | 117.8 | 127.3 | 0.1 | 0.92 | — |
| 55 | `q9_projection_wide` | `duckdb_native` | cold | 1 | 113.6 | 135.2 | 147.0 | 1.12 | — |
| 56 | `q9_projection_wide` | `duckdb_native` | warm | 1 | 103.2 | 164.7 | 147.0 | 1.12 | — |
| 57 | `q9_projection_wide` | `local_parquet_flat` | cold | 1 | 319.1 | 403.3 | 0.2 | 0.96 | — |
| 58 | `q9_projection_wide` | `local_parquet_flat` | warm | 1 | 360.4 | 484.0 | 0.2 | 0.96 | — |
| 59 | `q9_projection_wide` | `local_parquet_hive` | cold | 1 | 268.4 | 313.9 | 0.2 | 0.95 | — |
| 60 | `q9_projection_wide` | `local_parquet_hive` | warm | 1 | 275.3 | 418.4 | 0.2 | 0.96 | — |

<sub>The RSS field is a monotonic process-wide high-water mark from `ru_maxrss`: it includes every earlier cell in the same benchmark process and is **not a per-query peak**. Trials run id `20260725T064742Z-e6dfad3e` · raw observations `reports/benchmarks/raw/trials_20260725T064742Z-e6dfad3e.jsonl` (539 lines, sha256 `0ff3b171d17a23c65cd62ca4b8bd8ddace1ee77daba05192cd1cc665e4ede6ae`) · commit `fd8cd8f (DIRTY WORKING TREE — not reproducible from this commit)`.</sub>

<sub>"Cold" = a fresh DuckDB connection per trial; the macOS page cache is NOT purged (that requires `sudo purge`, which is off by default for reproducibility). Warm = same connection, post-warmup. p50/p95 over 7 repeats after 2 warmups. The RSS column is a cumulative process high-water mark and is not a per-query peak. **`Bytes read` is NOT comparable across backends here.** It is taken verbatim from DuckDB 1.5.5's detailed profile, and that profile populates a scan-bytes counter for the native table scan but not for the Parquet reader — so the Parquet rows report a near-zero figure that is a gap in the instrumentation, not evidence of pruning. It is published as measured, with this caveat, rather than silently replaced by `os.path.getsize`, which would have been a different quantity wearing the same label. See [docs/benchmark-methodology.md](docs/benchmark-methodology.md).</sub>

### Table 3 — Ablations, with mechanical verdicts



| Ablation | Variant | Median (ms) | Δ vs control (ms) | Δ (%) | 95% CI of Δ | Bytes read (MB) | On-disk (GB) | **Verdict** |
|---|---|---:|---:|---:|---|---:|---:|---|
| `a1_partition_pruning` | flat, no partition keys (control) | 37.8 | — | — | — | 0.0 | 0.85 | control |
| `a1_partition_pruning` | hive service=/year=/month= | 32.5 | -5.3 | -14.0% | [-12.0, +2.3] | 0.1 | 0.85 | **NULL** |
| `a5_projection` | wide projection, 13 columns (control) | 356.4 | — | — | — | 0.2 | — | control |
| `a5_projection` | narrow projection, 2 columns | 35.2 | -321.2 | -90.1% | [-340.9, -307.4] | 0.1 | — | **WIN** |
| `a6_threads` | threads=1 | 162.7 | — | — | — | 0.1 | — | control |
| `a6_threads` | threads=2 | 88.3 | -74.4 | -45.7% | [-81.7, -66.3] | 0.1 | — | **WIN** |
| `a6_threads` | threads=4 | 58.6 | -104.1 | -64.0% | [-117.5, -99.7] | 0.1 | — | **WIN** |
| `a6_threads` | threads=8 | 33.3 | -129.4 | -79.6% | [-133.8, -124.4] | 0.1 | — | **WIN** |
| `a6_threads` | threads=10 | 28.5 | -134.2 | -82.5% | [-137.6, -126.0] | 0.1 | — | **WIN** |
| `a2_compression` | zstd | 7.1 | — | — | — | 0.0 | 0.14 | control |
| `a2_compression` | snappy | 7.9 | 0.8 | +11.5% | [-3.7, +2.2] | 0.0 | 0.22 | **NULL** |
| `a2_compression` | uncompressed | 7.6 | 0.5 | +7.5% | [-3.4, +2.9] | 0.0 | 0.26 | **NULL** |
| `a3_row_group_size` | row_group_size=122,880 | 16.9 | -65.1 | -79.4% | [-79.9, -53.7] | 0.1 | 0.14 | **WIN** |
| `a3_row_group_size` | row_group_size=1,000,000 | 82.0 | — | — | — | 0.0 | 0.14 | control |
| `a3_row_group_size` | row_group_size=10,000,000 | 308.4 | 226.3 | +275.9% | [+172.0, +648.9] | 0.0 | 0.14 | **REGRESSION** |
| `a4_sort_within_partition` | insertion order (control) | 90.7 | — | — | — | 0.0 | 0.14 | control |
| `a4_sort_within_partition` | sorted on pu_location_id | 102.6 | 11.8 | +13.0% | [-27.3, +26.7] | 0.0 | 0.15 | **NULL** |

<sub>`Verdict` is computed from the bootstrap 95% CI of Δ and nothing else: **NULL** iff the interval contains 0, **REGRESSION** iff it lies entirely on the worse side. A NULL verdict is a passing outcome and a publishable finding.</sub>

### Table 4 — Data-quality scorecard



| Rule ID | Severity | Services | Rows checked | Rows failed | Fail rate | Threshold | Worst partition |
|---|---|---|---:|---:|---:|---:|---|
| `fare_components_reconcile` | WARN | green, yellow | 4,372,350 | 1,630,690 | 37.2955% | 5.0000% | yellow/2025-06 |
| `passenger_count_not_null` | WARN | green, yellow | 4,372,350 | 1,216,731 | 27.8279% | 10.0000% | yellow/2025-06 |
| `total_amount_non_negative` | WARN | green, yellow | 4,372,350 | 74,417 | 1.7020% | 2.0000% | yellow/2025-06 |
| `distance_positive_when_fare_positive` | WARN | fhvhv, green, yellow | 24,240,359 | 133,636 | 0.5513% | 5.0000% | green/2025-06 |
| `trip_duration_within_bounds` | WARN | fhvhv, green, yellow | 24,240,359 | 68,918 | 0.2843% | 2.0000% | yellow/2025-06 |
| `dropoff_after_pickup` | ERROR | fhvhv, green, yellow | 24,240,359 | 68,897 | 0.2842% | 2.5000% | yellow/2025-06 |
| `trip_miles_within_bounds` | WARN | fhvhv, green, yellow | 24,240,359 | 208 | 0.0009% | 1.0000% | green/2025-06 |
| `pickup_ts_in_file_month` | ERROR | fhvhv, green, yellow | 24,240,359 | 36 | 0.0001% | 1.0000% | green/2025-06 |
| `trip_id_unique_within_partition` | ERROR | fhvhv, green, yellow | 24,240,359 | 3 | 0.0000% | 2.0000% | yellow/2025-06 |
| `cbd_fee_only_after_effective_date` | ERROR | fhvhv, green, yellow | 24,240,359 | 0 | 0.0000% | 1.0000% | yellow/2025-06 |
| `do_location_id_in_zone_dim` | ERROR | fhvhv, green, yellow | 24,240,359 | 0 | 0.0000% | 1.0000% | yellow/2025-06 |
| `null_by_construction_contract` | ERROR | fhvhv, green, yellow | 24,240,359 | 0 | 0.0000% | 0.0000% | yellow/2025-06 |
| `pu_location_id_in_zone_dim` | ERROR | fhvhv, green, yellow | 24,240,359 | 0 | 0.0000% | 1.0000% | yellow/2025-06 |
| `service_value_in_enum` | ERROR | fhvhv, green, yellow | 24,240,359 | 0 | 0.0000% | 0.0000% | yellow/2025-06 |

<sub>68,933 rows (0.2844%) failed an ERROR-severity rule and were routed to `gold.quarantine_trip` rather than deleted. `count(fct_trip) + count(quarantine_trip) == count(silver)` is asserted in `tests/dq/test_engine.py`. Fail rates are to four decimal places on purpose: several real rates here are ~0.0001%, and two decimals would render them `0.00%`.</sub>

### Table 5 — Incrementality and idempotency



| Operation | Partitions touched | Rows written | Wall-clock (s) | Peak RSS (GB) | Row count after | Idempotent? |
|---|---:|---:|---:|---:|---:|---|
| initial build (3 partitions) [1] | 3 | 24,240,359 | — | — | 24,240,359 | yes |
| re-run, nothing changed upstream | 0 | 0 | 0.5 | 0.15 | 24,240,359 | yes |

[1] This script does not execute the initial build, so its wall-clock and peak RSS were not measured. Row counts are carried from the recorded build.

Filesystem assertion — orphaned .tmp files after the re-run: observed 0, expected 0 (PASS). This is a filesystem assertion, not an executed operation, so it has no operation wall-clock, RSS, rows-written, or lake row-count measurement.

### Table 6 — Analytical findings



| Question | Metric | Observed result | Δ | Δ (%) | Caveat |
|---|---|---|---:|---:|---|
| Q1 where and when is demand? | busiest pickup zone (LaGuardia Airport, Queens) | 550,537 trips | — | — | single month at this scope; ranking may not hold across seasons |
| Q1 where and when is demand? | trips in the busiest hour of day vs the quietest | observed — hour 18: 1,433,175; comparison — hour 04: 349,796 | 1,083,379 | +309.72% | hour-of-day totals aggregated over the whole scope; not a time series |
| Q2 observed CBD congestion-charge metrics | share of trips carrying a nonzero CBD fee (9,772,321 trips) | 40.43% of 24,171,426 | — | — | Only June 2025 is observed, entirely after the charge took effect; no pre-period exists in this lake. No control group or seasonality adjustment is available. This is descriptive only, NOT a causal estimate. |
| Q2 observed CBD congestion-charge metrics | average total fare, CBD-charged vs not charged | CBD-charged trips — $43.67 (CBD fee charged); CBD-uncharged trips — $26.99 (no CBD fee) | $+16.68 | +61.78% | CBD-charged trips are longer and more central by selection; selection bias prevents attributing this fare gap to the fee. Only June 2025 is observed, entirely after the charge took effect; no pre-period exists in this lake. No control group or seasonality adjustment is available. This is descriptive only, NOT a causal estimate. |
| Q2 observed CBD congestion-charge metrics | CBD fee revenue collected in the scope | $12,312,335.75 | — | — | Sum of a published per-trip fee column. Only June 2025 is observed, entirely after the charge took effect; no pre-period exists in this lake. No control group or seasonality adjustment is available. This is descriptive only, NOT a causal estimate. |
| Q3 what share of an fhvhv fare reaches the driver? | driver_pay / total_amount over 19,868,009 fhvhv trips | 61.63% | — | — | the fhvhv total is DERIVED from published components (the feed has no total_amount column), so the denominator is arithmetic, not a published figure. yellow and green publish no driver_pay at all and are excluded rather than counted as zero. |

<sub>Every row carries a caveat. The congestion block observes only June 2025, entirely after the charge took effect, so it contains no pre-period and makes no causal estimate. Its only two-group result is explicitly labelled CBD-charged trips versus CBD-uncharged trips, with selection bias stated in the row.</sub>

<!-- END GENERATED: 06_report.py -->

---

## The dashboard

Three tabs, one per business question, on a read-only connection. Captured from a live
run by the committed `scripts/capture_screenshots.py`, so they are regenerable rather
than hand-cropped one-offs.

<img src="docs/images/dashboard-congestion.png" width="820" alt="The congestion-pricing tab, showing June-only observed metrics and its visible no-pre-period, selection-bias caveat banner above it">

Note that the caveat is **on the screen**, not buried in a footnote: a reader who only
ever sees this tab still cannot mistake the charged-vs-uncharged selection comparison
for a causal estimate or an observed pre/post design.

<img src="docs/images/dashboard-driver-economics.png" width="820" alt="The driver-economics tab, showing the measured share of an fhvhv passenger fare that reaches the driver, with the note that yellow and green are excluded rather than counted as zero">

yellow and green are **absent** from this tab rather than shown as zero, because they
publish no `driver_pay` column at all. DQ rule 14 asserts the conform layer never
invents that value, and this is the read-side half of the same discipline.

<img src="docs/images/dashboard-service-mix.png" width="820" alt="The service-mix tab, showing yellow/green/fhvhv trip and revenue share by month">

## Who this is for

**A data-platform engineer evaluating lakehouse tradeoffs.** Tables 2 and 3 are the
artifact: three published storage backends, ten queries, seven repeats after two
warmups, bytes-actually-read from DuckDB's profiler rather than from
`os.path.getsize`, and a bootstrap 95 % CI on every delta. `remote_httpfs` is
supported by the harness but was not run in the published sweep. The verdict column
is computed, not chosen.

**A NYC mobility analyst who needs the marts.** Five gold marts answer the three
questions above directly, `dim_zone` resolves all 265 TLC zones, and every published
rate is reproducible with one `make` target.

## Architecture

```mermaid
flowchart LR
    src[("CloudFront remote Parquet<br/>d37ci6vzurychx.cloudfront.net<br/>159 files · 3 services")]

    subgraph write["write path — owns the network"]
        ing["ingestion/<br/>urls · probe · landing · retry"]
        bronze[("bronze/<br/>hive service=/year=/month=<br/>24,240,359 rows · 0.53 GB")]
        silver[("silver/<br/>UNIFIED_TRIP_SCHEMA · 16 cols<br/>24,240,359 rows · 0.85 GB")]
    end

    subgraph ctrl["control plane"]
        man[("meta._ingest_manifest<br/>etag · state · rows_landed")]
    end

    subgraph read["read path — gold only, read-only conn"]
        dbtx["dbt<br/>staging → intermediate → marts"]
        gold[("gold/<br/>5 marts + fct_data_quality<br/>fct_trip 24,171,426 rows")]
        dash["dashboard/ · Streamlit :3260"]
        rep["reports/ · RESULTS.md · summary.json"]
    end

    src -->|"threads=1 · sleep>=5s · max-files-per-run"| ing
    ing --> bronze --> silver --> dbtx --> gold
    gold --> dash
    gold --> rep
    ing -.->|"upsert state"| man
    man -.->|"terminal state + parquet present => skip<br/>etag change or missing parquet => re-land"| ing
```

The manifest is drawn as a **separate control plane with dashed edges** because
incrementality is *state*, not a flag — and the write ⊥ read boundary is asserted by
`tests/test_architecture.py`, not by convention. A terminal manifest state
(`VERIFIED` or `SKIPPED_UNCHANGED`) permits a skip only while the expected partition
Parquet is still present; the manifest never substitutes for the file.

```mermaid
flowchart TB
    subgraph sources["three sources, three kinds of drift"]
        y["yellow · 19-or-20 cols<br/>tpep_pickup_datetime<br/>Airport_fee · trip_distance · total_amount"]
        g["green · 21 cols<br/>lpep_pickup_datetime<br/>ehail_fee + trip_type DROPPED, with a reason"]
        f["fhvhv · 25 cols<br/>pickup_datetime<br/>airport_fee lowercase! · trip_miles<br/>base_passenger_fare · driver_pay · NO total_amount"]
    end
    conform["conform/ — pure expression builders, zero I/O"]
    u["UNIFIED_TRIP_SCHEMA — frozen, 16 cols<br/>service · trip_id · pickup_ts · dropoff_ts<br/>pu_location_id · do_location_id · trip_miles · trip_seconds<br/>base_fare · tips · tolls · surcharges · cbd_congestion_fee<br/>total_amount · driver_pay* · passenger_count*"]
    y --> conform
    g --> conform
    f --> conform
    conform --> u
    u --> stg["staging: stg_trips — ERROR rows QUARANTINED, not deleted"]
    stg --> inter["intermediate: int_trips_enriched · int_trip_economics"]
    inter --> marts["marts: fct_trip · dim_zone · dim_date<br/>zone_hour_demand · od_matrix<br/>congestion_pricing_impact · service_mix · driver_economics"]
    note1["cbd_congestion_fee appears 2025-01+ only<br/>union_by_name=true MANDATORY across 2024/2025"]
    note2["* null-by-construction:<br/>driver_pay null for yellow/green<br/>passenger_count null for fhvhv"]
    note1 -.-> conform
    note2 -.-> u
```

A reviewer should see **in one image** exactly what problem the conform layer solves —
which columns are renamed, which are dropped and why, and which are null by
construction rather than merely missing.

Three sentences on the boundary, because it is the defining rule:

- `ingestion/` owns the network and knows nothing about marts, dbt or dashboards.
- `dashboard/` reads gold marts through a **read-only** connection and imports nothing
  from `ingestion/`, `lakehouse/` or `dq/`.
- **The lake on disk is the only contract between them**, and
  `tests/test_architecture.py` walks the AST import graph to prove it.

Every remaining diagram, with its rationale, is in
[`docs/architecture.md`](docs/architecture.md); the `.mmd` sources and exported `.svg`
files are in [`docs/diagrams/`](docs/diagrams/). Decisions are recorded as
[10 ADRs](docs/adr/).

## Data

**Source.** NYC TLC Trip Record Data — yellow taxi, green (boro) taxi, and
high-volume for-hire vehicles — published by a New York City government agency as
**open public data with no account, no data-use agreement, and no API key**, served
from a CloudFront asset host.

**Licence.** MIT covers the **code only**. The dataset carries the city's own terms;
see [`DATA_NOTICE.md`](DATA_NOTICE.md), the `NOTE ON DATA` section of
[`LICENSE`](LICENSE), and
[ADR-0002](docs/adr/0002-data-provenance-and-redistribution.md).

**The three drift axes**, all verified against the live Parquet footers on 2026-07-25
and all handled by name rather than normalised away:

| # | Axis | Example |
|---|---|---|
| 1 | **Column added over time** | `cbd_congestion_fee` exists in 2025+ files only, because the CBD charge took effect 2025-01-05. `union_by_name=true` is mandatory across 2024/2025, and the column resolves to **NULL, never 0**, for earlier vintages |
| 2 | **Case drift** | yellow/green publish `Airport_fee`; fhvhv publishes `airport_fee`. Lower-casing this away silently zeroes the yellow airport fee |
| 3 | **Naming *and* semantics** | `tpep_*` / `lpep_*` / bare timestamps; `trip_distance` vs `trip_miles`; and fhvhv publishes **no `total_amount` at all**, so silver derives it — which is why DQ rule 5 excludes fhvhv, where the rule would be tautological |

**Only 3,000 rows are committed** (1,000 per service, 98,459 bytes, about 96 KiB)
plus the 265-row zone dimension at 12,331 bytes, sha256-asserted. `data/lake/` is
entirely gitignored: committing the derived lake would create a second source of
truth that silently disagrees with a feed the city restates. Published numbers are
pinned to the **etag set** recorded in `reports/scale.json` rather than to a date.
Full provenance and the data dictionary are in [`DATA_NOTICE.md`](DATA_NOTICE.md)
and [`data/README.md`](data/README.md).

## Quickstart

Nothing here needs a GPU, MPS, CUDA, PyTorch, or `brew install libomp` — DuckDB,
dbt-duckdb and Dagster all ship self-contained wheels, and there is **no model training
anywhere in this repository**.

```bash
# 1. Offline, no network. This is exactly what CI runs.
cp .env.example .env
make setup                     # uv sync --frozen --all-extras
make all SCOPE=ci              # runs against the committed 3,000-row sample

# 2. The real thing: 3 remote files, ~24.2M rows, ~0.5 GB downloaded.
make count  SCOPE=smoke        # footer reads only -> reports/scale.json
make all    SCOPE=smoke        # bootstrap -> ingest -> silver -> dq -> marts -> report
make bench  SCOPE=smoke

# 3. Or in Docker, which is what scripts/verify_fresh_clone.sh checks.
docker compose up -d --build --wait
docker compose exec -T lakehouse make all SCOPE=ci
```

Ports, all overridable and none of them a framework default: dashboard **3260**,
Dagster **3261** (its own default 3000 is forbidden), DuckDB UI **9260**, dbt docs
**9261**. See [`docs/ports.example.md`](docs/ports.example.md).

```bash
make dashboard    # Streamlit on 3260
make dbt-docs     # the lineage graph on 9261
make dagster      # Dagster webserver on 3261
```

## Pipeline

Seven numbered stages at the repository root. `ls` **is** the architecture diagram;
each is a thin CLI shim over a package, with argparse confined to the `__main__` guard
so every stage stays importable and testable.

### `00_bootstrap.py` — schemas, meta tables, zone dimension

Idempotent: `CREATE ... IF NOT EXISTS` plus a sha256 comparison, so a second run does
no network I/O and no writes.

#### Output
`data/lake/nyc.duckdb` with schemas `meta` / `bronze` / `silver` / `gold` and tables
`meta._ingest_manifest`, `meta._run_log`, `gold.fct_data_quality`,
`gold.quarantine_trip` · `dbt/seeds/taxi_zones.csv` (265 rows, 12,331 bytes)

#### Usage
```bash
make bootstrap SCOPE=smoke
```

### `01_ingest_bronze.py` — measure remotely, then land bronze

Two modes. `--count-only` reads **only Parquet footers** and writes
`reports/scale.json`; it downloads nothing and is the only writer of a published row
count anywhere in the repository. Default mode lands each partition through the
manifest state machine. A partition skips only when its manifest state is terminal,
its bronze Parquet exists, and the etag does not prove an upstream restatement.

#### Output
`reports/scale.json` (total, per-service, per-partition, etag set, git SHA, peak RSS) ·
`data/lake/bronze/service=<s>/year=<Y>/month=<MM>/part-0.parquet` (byte-faithful plus
`_source_file`, `_ingested_at`, `_source_etag`) · `meta._ingest_manifest`

#### Usage
```bash
make count  SCOPE=dev                                  # 36 files, footers only
make ingest SCOPE=full MAX_FILES_PER_RUN=40 HTTP_SLEEP_S=5
```

### `02_build_silver.py` — the unified schema contract

Reads **bronze Parquet from disk only** — never re-fetches remote, asserted by a test
that greps `lakehouse/` for the upstream host. Row-preserving: it raises if the output
count differs from the input, because filtering belongs to the DQ layer where it is
counted.

#### Output
`data/lake/silver/.../part-0.parquet`, exactly the 16 columns of
`UNIFIED_TRIP_SCHEMA` · `reports/silver_build.json`

#### Usage
```bash
make silver SCOPE=smoke
```

### `03_data_quality.py` — 14 rules into a fact table

One scan per partition, not fourteen: every rule becomes an aggregate expression in a
single `SELECT`. ERROR-severity rows are routed to `gold.quarantine_trip`, **never
deleted**.

#### Output
`gold.fct_data_quality` (rule × service × partition, with `run_id` and `git_sha`, so
fail rates are trendable across months *and* across code versions) ·
`gold.quarantine_trip` · `dbt/macros/dq_error_predicate.sql`, **generated** from
`dq/rules.py` so the marts and the fact table cannot disagree about the quarantine
boundary · `reports/DATA-QUALITY.md` · `reports/dq_summary.json`

#### Usage
```bash
make dq SCOPE=smoke
```

### `04_build_marts.py` — dbt staging, intermediate, marts

#### Output
`gold.fct_trip` (incremental, `delete+insert` on a scalar partition key) ·
`gold.dim_zone`, `gold.dim_date` · the five marts · `dbt/target/manifest.json` (the
lineage graph) · `reports/marts_build.json`, including the accounting invariant and
separate Python-parent/dbt-child peak RSS fields

#### Usage
```bash
make marts SCOPE=smoke
cd dbt && uv run dbt test --target dev
```

### `05_benchmark.py` — three published backends, ten queries, mechanical verdicts

Detects `/.dockerenv`, prints a loud banner, and tags container trials so they can
never be aggregated into a published summary
([ADR-0007](docs/adr/0007-benchmarks-run-on-host-not-in-docker.md)).
`remote_httpfs` is implemented but was not run in the published sweep.

#### Output
`reports/benchmarks/raw/trials_<run_id>.jsonl` (append-only; the published 539-line
file is committed) · `reports/benchmarks/summary.json` (committed, with raw SHA-256,
line count, and trials run id)

#### Usage
```bash
make bench SCOPE=smoke
make ablations SCOPE=smoke
```

### `06_report.py` — the only writer of published numbers

#### Output
`reports/RESULTS.md` · the generated block in `README.md`

#### Usage
```bash
make report SCOPE=smoke
uv run python scripts/check_numbers.py
```

## Data quality

<img src="reports/figures/dq_fail_rates.png" width="820" alt="Measured data-quality fail rate per rule on a log x-axis, orange bars for ERROR-severity rules that quarantine and blue for WARN rules that are recorded and kept">

Log scale, because the real rates span from 0.0001 % to 37 %. A linear axis would
render the two most interesting findings as an invisible sliver against the axis.
Regenerate with `make figures`; it is rendered from `reports/dq_summary.json`, so it
cannot show a number no make target produced.

```mermaid
flowchart TB
    s[("silver partition")] --> fan["14-rule evaluation<br/>dq/rules.py — pure predicates, one scan"]
    fan --> sev{"severity?"}
    sev -->|WARN| rec[("gold.fct_data_quality<br/>rule × service × partition<br/>fail_rate · run_id · git_sha")]
    rec --> cont["build continues"]
    sev -->|ERROR| q[("gold.quarantine_trip<br/>routed, NEVER deleted")]
    q --> mark["partition marked failed"]
    mark --> thr{"partition fail_rate above<br/>cfg/dq_rules.yaml threshold?"}
    thr -->|yes| halt["BUILD HALTS"]
    thr -->|no| cont
    inv{{"accounting invariant, asserted in tests:<br/>count fct_trip + count quarantine_trip == count silver"}}
    q --- inv
    rec --> trend["trend figures · make figures"]
    rec --> checks["Dagster asset_check surface"]
```

The invariant node is what stops a builder from quietly deleting inconvenient rows —
DQ results are a **queryable fact table**, not log output.

Full scorecard: [`reports/DATA-QUALITY.md`](reports/DATA-QUALITY.md). One threshold
was adjusted post hoc: `dropoff_after_pickup` moved from 1.0% to 2.5% in commit
`0613c2c` after observing the data. The exact observed breakdown is disclosed in
[`data/README.md`](data/README.md) and in the commit message.

## Benchmark methodology

```mermaid
sequenceDiagram
    participant H as harness
    participant P as fresh connection
    participant D as DuckDB
    participant C as OS page cache
    participant J as JSONL sink
    H->>P: open (cold mode = new connection per trial)
    loop 2 warmups — DISCARDED
        P->>D: execute query
        D-->>C: reads pages
        D-->>P: result (not recorded)
    end
    loop 7 measured repeats
        P->>D: execute query
        D-->>P: wall_ms · rows_out
        P->>P: process_peak_rss_gb_cumulative<br/>RUSAGE_SELF ru_maxrss
        P->>J: append one trial (never overwrite)
    end
    H->>D: separate unrecorded run with profiling on, for bytes_read
    J->>H: aggregate to p50 · p95 · bootstrap 95% CI
    H->>H: verdict = WIN or NULL or REGRESSION, from the CI vs 0
    Note over C: NOT purged by default. sudo purge required,<br/>so cold means cold connection with a WARM OS cache
    Note over P,J: ru_maxrss is a monotonic process-wide high-water mark<br/>including earlier cells, NOT a per-query peak
    Note over H,J: NOT controlled: thermal state, background processes,<br/>network variance on the remote backend
```

Publishing your own confounders inside the diagram is the cheapest credibility signal
in the repository.

<img src="reports/figures/a6_thread_scaling.png" width="700" alt="Ablation A6 thread scaling: measured median wall time against DuckDB thread count, with a dotted perfect-scaling reference line and the mechanical verdict annotated at each point">

The dotted line is perfect scaling. The measured curve leaves it after about four
threads — which is what the 4 performance + 6 efficiency core split predicts — but it
does **not** flatten: every point's 95 % CI excludes zero, so the harness assigned WIN
to all four, contradicting the hypothesis written down before the measurement.

<img src="reports/figures/ablation_verdicts.png" width="620" alt="Bar chart of ablation verdict counts: six WIN, four NULL, one REGRESSION, all assigned mechanically from the bootstrap confidence interval">

**Cold-cache semantics, verbatim:** *"Cold" = a fresh DuckDB connection per trial; the
macOS page cache is **NOT** purged (that requires `sudo purge`, which is off by default
for reproducibility). Warm = same connection, post-warmup.* Full protocol, including
what is **not** controlled:
[`docs/benchmark-methodology.md`](docs/benchmark-methodology.md).

## Configuration

All configuration is data, split by rate of change. `cfg/schema.py` validates every
file with Pydantic, so a typo fails at **load** time rather than forty minutes into a
backfill.

| File | Controls |
|---|---|
| `cfg/scope_{ci,smoke,dev,full}.yaml` | which months and services a run touches, plus its rate-shaping. **Scope is the only dial**: widening the published window is a flag, not a code change |
| `cfg/sources.yaml` | per-service upstream column names, the three drift axes, dropped columns **with a reason**, and the pinned zone-file sha256 |
| `cfg/dq_rules.yaml` | the 14 rule ids, severities and thresholds, including the disclosed post-hoc `dropoff_after_pickup` change in commit `0613c2c` |
| `cfg/bench.yaml` | queries, backends, repeats, warmups, bootstrap resamples, thread grid |
| `cfg/schema.py` | the Pydantic models that make all of the above fail loudly |

<details>
<summary>What a scope file looks like</summary>

```yaml
name: smoke
description: "2025-06 across three services; the local dev loop and the published lake"
source: remote            # remote | sample (sample = offline, what CI uses)
services: [yellow, green, fhvhv]
remote_threads: 1         # the CloudFront RATE-LIMIT dial, not the CPU dial
local_threads: 8
http_sleep_s: 5.0         # minimum gap between two remote file fetches
max_files_per_run: 3      # a backfill is bounded sessions, not one unbounded command
months:
  - "2025-06"
```
</details>

## Reproducibility

- **`uv.lock` is committed** and `uv lock --check` is gated in CI: a drifted lock is a
  build failure, not a warning. Installed and verified: `duckdb 1.5.5`,
  `dbt-core 1.11.12`, `dagster 1.13.15`, `polars 1.43.0`.
- **DuckDB PRAGMAs are set in exactly one module.** Enforced twice — a grep step in
  `ci.yml` and `tests/test_architecture.py`.
- **Every report artifact carries a `run_meta` block** with the run id, git SHA,
  timestamp, platform, and whether measurement-relevant files were dirty. The three
  tracked Markdown documents regenerated by the reporting workflow are excluded via
  the same shared path constants their writers use; a source or config edit is not.
- **Benchmark trials are append-only JSONL.** Nothing is overwritten, so an aggregate
  can always be recomputed from the raw record.
- **Tables are generated, never typed.** `docs-drift.yml` re-renders the README and
  `RESULTS.md` from `reports/*.json` and fails on any diff.
- **`scripts/check_numbers.py`** asserts every grouped-digit number in the README is
  the comma rendering of an integer found in a report artifact.

## Testing

```bash
make test                       # full offline suite
make lint types                 # ruff + ruff format --check + mypy --strict
uv run pytest -q tests/dq       # the 14 predicates vs a hand-labelled fixture
```

**CI never touches `d37ci6vzurychx.cloudfront.net`.** That is enforced three ways: an
autouse socket guard in `tests/conftest.py` fails any test that opens a non-localhost
connection, `SCOPE=ci` reads only `data/sample/`, and a grep step fails the build if a
CI-scoped code path names the host.

CI runs, in order: `ruff check` → `ruff format --check` → `mypy --strict` on
`cfg ingestion lakehouse dq bench` → pytest with a coverage gate → the PRAGMA-writer
grep → the offline sample pipeline → `dbt build --target ci` → the CloudFront grep →
`scripts/check_numbers.py`, plus a `docker build` job and a fresh-clone verification
job.

The five tests that carry the repository:

| Test | Asserts |
|---|---|
| `tests/lakehouse/test_conform.py` | each service conforms to `UNIFIED_TRIP_SCHEMA` **exactly** — names, order and dtypes, checked against what DuckDB actually produces |
| `tests/lakehouse/test_schema_drift.py` | six source vintages (19/20/21/25 columns, pre- and post-2025) all conform identically, and an injected unknown column raises a **named** error |
| `tests/lakehouse/test_idempotency.py` | land once, then re-run twice: both consecutive re-runs write zero rows; a missing terminal-state parquet re-lands; per-file sha256s stay stable and no `.tmp` survives |
| `tests/dq/test_engine.py` | the quarantine accounting invariant, severity gating, and that the committed generated macro is not stale |
| `tests/test_architecture.py` | the AST import graph, plus each numbered stage importing with `orchestration` blocked |

## Limitations

1. **Single city, single dataset.** Every conclusion is about NYC TLC Parquet on one
   laptop's NVMe. The storage-layout verdicts may not transfer to network storage,
   spinning disks, or a different engine.
2. **"Cold" means cold connection, warm OS cache.** `sudo purge` is off by default for
   reproducibility, so the cold numbers understate a true cold start.
3. **The congestion-pricing result is descriptive, not causal.** No control group, no
   seasonality adjustment; 2025 also carries post-pandemic recovery, weather and
   fare-schedule changes. A credible causal estimate would need a comparison area or a
   synthetic control that this dataset alone cannot supply.
4. **Benchmarks are host-native and single-machine.** Docker numbers are deliberately
   excluded ([ADR-0007](docs/adr/0007-benchmarks-run-on-host-not-in-docker.md)). Nothing
   here is a distributed-systems claim.
5. **DQ thresholds are judgement calls.** `dropoff_after_pickup` was adjusted post
   hoc from 1.0% to 2.5% after observing the data (commit `0613c2c`); the thresholds
   remain choices, not facts.
6. **The upstream feed is restated occasionally.** Published numbers are pinned to the
   etag set in `reports/scale.json`, not to a date; a later re-run may legitimately
   differ, and the manifest will re-land the changed partition.
7. **The published scope is bounded and named on every table.** The `full` 159-file
   window exists in `cfg/scope_full.yaml` and is one flag away, but it has **not** been
   executed, and no number here pretends otherwise.

There is **no LLM anywhere in this repository** — no model, no forecaster, no agent, and
therefore no cost table to look for. That is a decision, recorded in
[ADR-0008](docs/adr/0008-no-llm-component-and-why.md).

## License

[MIT](LICENSE) © 2026 Armando Gonzalez — **for the code only**. The NYC TLC trip records
are open public data published by the City of New York under the city's own terms; see
the `NOTE ON DATA` section of `LICENSE` and
[ADR-0002](docs/adr/0002-data-provenance-and-redistribution.md).

## Author

**Armando Gonzalez** — [LinkedIn](https://www.linkedin.com/in/armandogon94/)
