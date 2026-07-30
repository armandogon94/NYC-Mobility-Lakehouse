# NYC Mobility Lakehouse: a medallion lakehouse on one laptop, with measured storage tradeoffs

![Python](https://img.shields.io/badge/python-3.12-blue)
![DuckDB](https://img.shields.io/badge/duckdb-1.5.5-yellow)
![dbt](https://img.shields.io/badge/dbt--duckdb-1.10.1-orange)
![License](https://img.shields.io/badge/license-MIT-green)

A local, cloud-free medallion lakehouse over real NYC for-hire trip records: DuckDB
queries the city's Parquet **remotely over HTTP range requests**, lands a
hive-partitioned lake, conforms three drifting source schemas onto one
frozen 16-column spine, and publishes a 14-rule data-quality **fact table** plus a
storage benchmark whose verdicts are assigned by a bootstrap confidence interval
rather than by the author.

The measured remote scale, bounded lake build, data-quality findings, and benchmark
results are rendered below from committed artifacts. Unmeasured values remain empty.

## The three business questions, before any technology

1. **Where and when is demand, by zone and hour?** → `mart_zone_hour_demand`, `mart_od_matrix`
2. **What do the observed June 2025 trips show about the Manhattan CBD congestion charge?** → `mart_congestion_pricing_impact`
3. **What share of an fhvhv passenger fare reaches the driver?** → `mart_driver_economics`

**Focus:** lakehouse engineering and storage-layout measurement ·
**Data:** [NYC TLC](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page)
yellow + green + fhvhv, with the configured window and each published measurement
named by scope ·
**Stack:** Python 3.12 · DuckDB 1.5.5 · dbt-duckdb 1.10.1 · Dagster 1.13.15 ·
Streamlit · Docker ·
**Output:** a medallion lake + 5 marts + a 14-rule DQ fact table + a benchmark with
confidence intervals

📄 **[Read the full results & analysis →](reports/RESULTS.md)**

---

## The one rule this repository is built around

`06_report.py` is the only writer of the generated tables. It renders them from
`reports/*.json`, and `.github/workflows/docs-drift.yml` re-renders them in CI and
**fails the build on any diff**. `scripts/check_numbers.py` separately scans every
tracked Markdown document: each grouped integer, decimal, or percentage must match an
exact or standard rendering available somewhere in the committed JSON measurement
artifacts, or a used in-code exception with a justification. That gate checks
repository-wide set membership; it does not prove that a prose claim is bound to the
correct artifact field. A measurement that was not taken renders as an empty cell
with a stated reason, never as a zero.

<!-- BEGIN GENERATED: 06_report.py -->

## Key findings



- **292,903,661 real NYC trip records** counted across 36 remote Parquet files in 211.5 s at a peak RSS of 0.07 GB, against a stated 24.0 GB ceiling; Parquet footer ranges transferred, with no complete source file persisted. Transferred metadata bytes were not measured.
- **29 of 48,722,602 yellow 2025 rows (0.00006%) carry a pickup timestamp outside 2025**, including 2007-12 (1), 2008-12 (1), 2009-01 (6), 2024-12 (21). The city's own 2025 files contain trips dated 2007 and 2008.
- **37.2955% of 4,372,350 checked rows fail `fare_components_reconcile`** (green, yellow), a rule this project defines in `cfg/dq_rules.yaml`. TLC publishes no reconciliation contract, so this measures disagreement with a rule stated here, not a defect the publisher acknowledges.
- **Something that did not work:** `a2_compression` / snappy changed nothing measurable: Δ 0.1 ms, 95% CI [-1.2, +6.0], verdict **NULL**. The interval contains zero, so the harness assigned the word, not the author.

## Results



### Table 1: Lakehouse scale and build



| Layer | Units | Rows | Footprint (GB; remote = upstream bytes) | Build wall-clock (s) | Peak RSS (GB; gold = dbt child) | Throughput (rows/s) |
|---|---|---:|---:|---:|---:|---:|
| remote source | 36 source files | 292,903,661 | 6.34 | 211.5 | 0.07 | 1.39 M rows/s |
| bronze | 3 partitions | 24,240,359 | 0.53 |  |  |  |
| silver | 3 partitions | 24,240,359 | 0.85 | 10.1 | 3.42 | 2.41 M rows/s |
| gold (DuckDB catalog file) | 8 relations | 24,171,424 | 6.06 | 57.5 | 13.81 | 0.42 M rows/s |
| **LOCAL TOTAL / RECORDED MAX** | | | **7.45** |  | **13.81** | |

<sub>An end-to-end build wall time was not measured: the rows combine a dev remote count with smoke lake stages, and bronze landing has no recorded stage timing. The remote footprint is upstream HTTP Content-Length, not local disk usage or measured transferred bytes.</sub>

<sub>The `remote source` row was measured at **SCOPE=dev** (`make count SCOPE=dev`, Parquet footer ranges only; no complete source file persisted). The bronze/silver/gold rows are the lake actually built, at **SCOPE=smoke**. Reproduce: `make count SCOPE=dev && make all SCOPE=smoke`. This table composites separate runs, so each contributing artifact carries its own commit: remote count `f7f0cd2 (working-tree state not recorded; reproducibility unverified)`; silver build `bb615be (DIRTY WORKING TREE; not reproducible from this commit)`; gold marts `bb615be (DIRTY WORKING TREE; not reproducible from this commit)`; on-disk sizes `bb615be (DIRTY WORKING TREE; not reproducible from this commit)`. MacBook Pro, Apple Silicon, host-native, not Docker.</sub>

<sub>Storage note: the `gold (DuckDB catalog file)` figure is the size of the whole `nyc.duckdb` file. That catalogue also holds a benchmark-native copy of silver and dbt backup relations, so the figure is an **upper bound** on the gold marts rather than their size. `reports/lake_size.json` records relation row counts as supporting evidence; DuckDB does not expose a per-relation byte breakdown here.</sub>

### Table 2: Query latency by storage backend



| # | Query | Backend | Mode | Rows out | p50 (ms) | 95% CI for p50 (ms) | p95 (ms) | Bytes read (MB) | Process peak RSS (GB, cumulative) | Speedup vs remote |
|---|---|---|---|---:|---:|---|---:|---:|---:|---:|
| 1 | `q10_projection_narrow` | `duckdb_native` | cold | 1 | 34.6 | [33.5, 40.0] | 41.6 |  | 4.10 |  |
| 2 | `q10_projection_narrow` | `duckdb_native` | warm | 1 | 65.0 | [62.6, 71.4] | 72.9 |  | 4.10 |  |
| 3 | `q10_projection_narrow` | `local_parquet_flat` | cold | 1 | 40.1 | [37.0, 41.2] | 42.4 | 0.1 | 4.10 |  |
| 4 | `q10_projection_narrow` | `local_parquet_flat` | warm | 1 | 51.6 | [47.6, 53.7] | 56.4 | 0.1 | 4.10 |  |
| 5 | `q10_projection_narrow` | `local_parquet_hive` | cold | 1 | 47.3 | [43.1, 48.5] | 50.9 | 0.1 | 4.10 |  |
| 6 | `q10_projection_narrow` | `local_parquet_hive` | warm | 1 | 61.5 | [54.7, 69.3] | 69.5 | 0.1 | 4.10 |  |
| 7 | `q1_full_scan_agg` | `duckdb_native` | cold | 1 | 24.0 | [21.7, 27.1] | 29.4 |  | 4.10 |  |
| 8 | `q1_full_scan_agg` | `duckdb_native` | warm | 1 | 35.3 | [28.9, 42.7] | 42.8 |  | 4.10 |  |
| 9 | `q1_full_scan_agg` | `local_parquet_flat` | cold | 1 | 41.3 | [40.4, 46.9] | 47.0 | 0.1 | 4.10 |  |
| 10 | `q1_full_scan_agg` | `local_parquet_flat` | warm | 1 | 53.0 | [44.5, 57.3] | 60.2 | 0.1 | 4.10 |  |
| 11 | `q1_full_scan_agg` | `local_parquet_hive` | cold | 1 | 43.8 | [43.2, 51.7] | 53.5 | 0.1 | 4.10 |  |
| 12 | `q1_full_scan_agg` | `local_parquet_hive` | warm | 1 | 56.6 | [53.2, 63.0] | 63.4 | 0.1 | 4.10 |  |
| 13 | `q2_partition_point` | `duckdb_native` | cold | 1 | 32.5 | [30.5, 34.9] | 36.4 |  | 4.10 |  |
| 14 | `q2_partition_point` | `duckdb_native` | warm | 1 | 41.0 | [36.8, 46.0] | 46.6 |  | 4.10 |  |
| 15 | `q2_partition_point` | `local_parquet_flat` | cold | 1 | 49.5 | [48.7, 53.0] | 54.0 | 0.0 | 4.10 |  |
| 16 | `q2_partition_point` | `local_parquet_flat` | warm | 1 | 73.7 | [70.5, 74.1] | 78.3 | 0.0 | 4.10 |  |
| 17 | `q2_partition_point` | `local_parquet_hive` | cold | 1 | 37.6 | [37.0, 39.1] | 39.8 | 0.1 | 4.10 |  |
| 18 | `q2_partition_point` | `local_parquet_hive` | warm | 1 | 43.0 | [38.8, 46.0] | 46.7 | 0.1 | 4.10 |  |
| 19 | `q3_high_card_groupby` | `duckdb_native` | cold | 43,485 | 114.5 | [109.6, 124.7] | 128.8 | 147.2 | 4.10 |  |
| 20 | `q3_high_card_groupby` | `duckdb_native` | warm | 43,485 | 108.4 | [104.4, 118.8] | 143.1 | 147.2 | 4.10 |  |
| 21 | `q3_high_card_groupby` | `local_parquet_flat` | cold | 43,485 | 181.7 | [156.3, 187.6] | 200.6 | 0.1 | 4.10 |  |
| 22 | `q3_high_card_groupby` | `local_parquet_flat` | warm | 43,485 | 176.0 | [172.3, 201.9] | 210.8 | 0.1 | 4.10 |  |
| 23 | `q3_high_card_groupby` | `local_parquet_hive` | cold | 43,485 | 163.6 | [150.6, 170.7] | 189.5 | 0.1 | 4.10 |  |
| 24 | `q3_high_card_groupby` | `local_parquet_hive` | warm | 43,485 | 162.1 | [154.2, 188.5] | 193.8 | 0.1 | 4.10 |  |
| 25 | `q4_topn_sort` | `duckdb_native` | cold | 50 | 45.5 | [41.9, 46.4] | 46.7 | 48.2 | 4.10 |  |
| 26 | `q4_topn_sort` | `duckdb_native` | warm | 50 | 52.2 | [39.9, 55.9] | 60.8 | 48.2 | 4.10 |  |
| 27 | `q4_topn_sort` | `local_parquet_flat` | cold | 50 | 51.5 | [51.3, 52.9] | 55.7 | 0.1 | 4.10 |  |
| 28 | `q4_topn_sort` | `local_parquet_flat` | warm | 50 | 59.0 | [49.0, 75.1] | 82.1 | 0.1 | 4.10 |  |
| 29 | `q4_topn_sort` | `local_parquet_hive` | cold | 50 | 67.3 | [59.4, 74.9] | 97.9 | 0.1 | 4.10 |  |
| 30 | `q4_topn_sort` | `local_parquet_hive` | warm | 50 | 80.5 | [70.4, 87.6] | 88.3 | 0.1 | 4.10 |  |
| 31 | `q5_zone_join` | `duckdb_native` | cold | 8 | 146.7 | [143.4, 149.4] | 153.4 | 48.5 | 4.10 |  |
| 32 | `q5_zone_join` | `duckdb_native` | warm | 8 | 222.1 | [221.2, 226.8] | 229.7 | 48.5 | 4.10 |  |
| 33 | `q5_zone_join` | `local_parquet_flat` | cold | 8 | 200.8 | [179.2, 206.9] | 212.5 | 0.3 | 4.10 |  |
| 34 | `q5_zone_join` | `local_parquet_flat` | warm | 8 | 243.1 | [240.2, 256.8] | 260.5 | 0.3 | 4.10 |  |
| 35 | `q5_zone_join` | `local_parquet_hive` | cold | 8 | 221.0 | [211.0, 257.0] | 275.8 | 0.3 | 4.10 |  |
| 36 | `q5_zone_join` | `local_parquet_hive` | warm | 8 | 253.6 | [248.1, 311.4] | 316.1 | 0.3 | 4.10 |  |
| 37 | `q6_window` | `duckdb_native` | cold | 7,859 | 71.6 | [68.0, 84.3] | 88.3 | 147.2 | 4.10 |  |
| 38 | `q6_window` | `duckdb_native` | warm | 7,859 | 86.1 | [82.1, 103.0] | 111.1 | 147.2 | 4.10 |  |
| 39 | `q6_window` | `local_parquet_flat` | cold | 7,859 | 113.0 | [111.5, 118.3] | 118.4 | 0.1 | 4.10 |  |
| 40 | `q6_window` | `local_parquet_flat` | warm | 7,859 | 136.8 | [110.6, 140.3] | 143.9 | 0.1 | 4.10 |  |
| 41 | `q6_window` | `local_parquet_hive` | cold | 7,859 | 130.1 | [124.7, 133.9] | 134.3 | 0.1 | 4.10 |  |
| 42 | `q6_window` | `local_parquet_hive` | warm | 7,859 | 157.2 | [133.8, 182.6] | 183.1 | 0.1 | 4.10 |  |
| 43 | `q7_od_selfjoin` | `duckdb_native` | cold | 3,873 | 50.5 | [49.3, 61.1] | 74.1 | 96.5 | 4.10 |  |
| 44 | `q7_od_selfjoin` | `duckdb_native` | warm | 3,873 | 51.7 | [45.1, 63.5] | 66.7 | 96.5 | 4.10 |  |
| 45 | `q7_od_selfjoin` | `local_parquet_flat` | cold | 3,873 | 87.9 | [84.7, 89.4] | 94.4 | 0.1 | 4.10 |  |
| 46 | `q7_od_selfjoin` | `local_parquet_flat` | warm | 3,873 | 106.3 | [104.9, 108.0] | 111.0 | 0.1 | 4.10 |  |
| 47 | `q7_od_selfjoin` | `local_parquet_hive` | cold | 3,873 | 101.5 | [98.8, 105.5] | 112.6 | 0.1 | 4.10 |  |
| 48 | `q7_od_selfjoin` | `local_parquet_hive` | warm | 3,873 | 115.2 | [109.6, 122.6] | 124.7 | 0.1 | 4.10 |  |
| 49 | `q8_needle` | `duckdb_native` | cold | 0 | 3.1 | [2.9, 3.9] | 4.0 | 6.0 | 4.10 |  |
| 50 | `q8_needle` | `duckdb_native` | warm | 0 | 1.3 | [1.2, 1.5] | 1.6 | 6.0 | 4.10 |  |
| 51 | `q8_needle` | `local_parquet_flat` | cold | 0 | 71.7 | [70.5, 87.5] | 100.8 | 0.1 | 4.10 |  |
| 52 | `q8_needle` | `local_parquet_flat` | warm | 0 | 110.9 | [86.6, 118.6] | 130.0 | 0.1 | 4.10 |  |
| 53 | `q8_needle` | `local_parquet_hive` | cold | 0 | 82.0 | [73.4, 95.8] | 95.9 | 0.1 | 4.10 |  |
| 54 | `q8_needle` | `local_parquet_hive` | warm | 0 | 84.1 | [75.5, 96.4] | 105.4 | 0.1 | 4.10 |  |
| 55 | `q9_projection_wide` | `duckdb_native` | cold | 1 | 400.9 | [229.1, 503.3] | 543.2 | 147.5 | 4.10 |  |
| 56 | `q9_projection_wide` | `duckdb_native` | warm | 1 | 624.9 | [598.9, 677.6] | 721.0 | 147.5 | 4.10 |  |
| 57 | `q9_projection_wide` | `local_parquet_flat` | cold | 1 | 410.1 | [372.6, 432.8] | 453.8 | 0.2 | 4.10 |  |
| 58 | `q9_projection_wide` | `local_parquet_flat` | warm | 1 | 442.8 | [436.7, 466.2] | 474.9 | 0.2 | 4.10 |  |
| 59 | `q9_projection_wide` | `local_parquet_hive` | cold | 1 | 436.2 | [400.6, 476.0] | 494.0 | 0.2 | 4.10 |  |
| 60 | `q9_projection_wide` | `local_parquet_hive` | warm | 1 | 500.7 | [459.4, 512.4] | 513.9 | 0.2 | 4.10 |  |

<sub>The RSS field is a monotonic process-wide high-water mark from `ru_maxrss`: it includes every earlier cell in the same benchmark process and is **not a per-query peak**. Trials run id `20260730T062825Z-b0d71d52` · raw observations `reports/benchmarks/published_trials.jsonl` (539 lines, sha256 `a4690edf04aad5e24c65964b25cae3f8fb37e6371be10b71abe8c4c540895e33`) · commit `bb615be (DIRTY WORKING TREE; not reproducible from this commit)`.</sub>

<sub>"Cold" = a fresh DuckDB connection per trial; the macOS page cache is NOT purged (that requires `sudo purge`, which is off by default for reproducibility). Warm = same connection, post-warmup. p50/p95 over 7 repeats after 2 warmups. The RSS column is a cumulative process high-water mark and is not a per-query peak. **`Bytes read` is NOT comparable across backends here.** It is taken verbatim from DuckDB 1.5.5's detailed profile, and that profile populates a scan-bytes counter for the native table scan but not for the Parquet reader. The Parquet rows report a near-zero figure that is a gap in the instrumentation, not evidence of pruning. `os.path.getsize` measures a different quantity and is not substituted into this column. See [benchmark methodology](docs/benchmark-methodology.md). Benchmark scope: SCOPE=smoke, services=yellow,green,fhvhv, months=2025-06.</sub>

### Table 3: Ablations, with mechanical verdicts



| Ablation | Variant | Median (ms) | Δ vs control (ms) | Δ (%) | 95% CI of Δ | Bytes read (MB) | On-disk (GB) | **Verdict** |
|---|---|---:|---:|---:|---|---:|---:|---|
| `a1_partition_pruning` | flat, no partition keys (control) | 126.2 |  |  |  | 0.0 | 0.85 | control |
| `a1_partition_pruning` | hive service=/year=/month= | 62.6 | -63.6 | -50.4% | [-101.9, -30.7] | 0.1 | 0.85 | **WIN** |
| `a5_projection` | wide projection, 13 columns (control) | 548.8 |  |  |  | 0.2 |  | control |
| `a5_projection` | narrow projection, 2 columns | 65.8 | -483.0 | -88.0% | [-494.4, -444.9] | 0.1 |  | **WIN** |
| `a6_threads` | threads=1 | 224.5 |  |  |  | 0.1 |  | control |
| `a6_threads` | threads=2 | 113.5 | -111.0 | -49.4% | [-120.4, -106.3] | 0.1 |  | **WIN** |
| `a6_threads` | threads=4 | 65.8 | -158.7 | -70.7% | [-167.1, -149.3] | 0.1 |  | **WIN** |
| `a6_threads` | threads=8 | 50.7 | -173.8 | -77.4% | [-183.8, -169.0] | 0.1 |  | **WIN** |
| `a6_threads` | threads=10 | 37.6 | -186.9 | -83.2% | [-195.9, -181.4] | 0.1 |  | **WIN** |
| `a2_compression` | zstd | 9.8 |  |  |  | 0.0 | 0.14 | control |
| `a2_compression` | snappy | 9.9 | 0.1 | +1.2% | [-1.2, +6.0] | 0.0 | 0.22 | **NULL** |
| `a2_compression` | uncompressed | 9.1 | -0.7 | -7.1% | [-1.4, -0.3] | 0.0 | 0.26 | **WIN** |
| `a3_row_group_size` | row_group_size=122,880 | 18.2 | -51.7 | -74.0% | [-80.9, -48.1] | 0.1 | 0.14 | **WIN** |
| `a3_row_group_size` | row_group_size=1,000,000 | 69.9 |  |  |  | 0.0 | 0.14 | control |
| `a3_row_group_size` | row_group_size=10,000,000 | 202.8 | 132.8 | +190.0% | [+105.9, +153.6] | 0.0 | 0.14 | **REGRESSION** |
| `a4_sort_within_partition` | insertion order (control) | 85.0 |  |  |  | 0.0 | 0.14 | control |
| `a4_sort_within_partition` | sorted on pu_location_id | 66.5 | -18.5 | -21.7% | [-28.1, +18.6] | 0.0 | 0.15 | **NULL** |

<sub>`Verdict` is computed from the bootstrap 95% CI of Δ and nothing else: **NULL** iff the interval contains 0, **REGRESSION** iff it lies entirely on the worse side. Benchmark scope: SCOPE=smoke, services=yellow,green,fhvhv, months=2025-06.</sub>

### Table 4: Data-quality scorecard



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
| `trip_id_unique_within_partition` | ERROR | fhvhv, green, yellow | 24,240,359 | 2 | 0.0000% | 2.0000% | yellow/2025-06 |
| `cbd_fee_only_after_effective_date` | ERROR | fhvhv, green, yellow | 24,240,359 | 0 | 0.0000% | 1.0000% | yellow/2025-06 |
| `do_location_id_in_zone_dim` | ERROR | fhvhv, green, yellow | 24,240,359 | 0 | 0.0000% | 1.0000% | yellow/2025-06 |
| `null_by_construction_contract` | ERROR | fhvhv, green, yellow | 24,240,359 | 0 | 0.0000% | 0.0000% | yellow/2025-06 |
| `pu_location_id_in_zone_dim` | ERROR | fhvhv, green, yellow | 24,240,359 | 0 | 0.0000% | 1.0000% | yellow/2025-06 |
| `service_value_in_enum` | ERROR | fhvhv, green, yellow | 24,240,359 | 0 | 0.0000% | 0.0000% | yellow/2025-06 |

<sub>DQ scope: SCOPE=smoke, services=yellow,green,fhvhv, months=2025-06. 68,935 rows (0.2844%) failed an ERROR-severity rule and were routed to `gold.quarantine_trip` rather than deleted. `count(fct_trip) + count(quarantine_trip) == count(silver)` is asserted in `tests/dq/test_engine.py`. Fail rates use four decimal places: several real rates here are ~0.0001%, and two decimals would render them `0.00%`.</sub>

### Table 5: Incrementality and idempotency



| Operation | Partitions touched | Rows written | Wall-clock (s) | Peak RSS (GB) | Row count after | Idempotent? |
|---|---:|---:|---:|---:|---:|---|
| initial build (3 partitions) [1] | 3 | 24,240,359 |  |  | 24,240,359 | not measured |
| re-run 1, nothing changed upstream [2] | 0 | 0 | 0.0 | 0.14 | 24,240,359 | not measured |
| re-run 2, nothing changed upstream [3] | 0 | 0 | 0.0 | 0.14 | 24,240,359 | not measured |

[1] This script does not execute the initial build, so its wall-clock and peak RSS were not measured. Row counts are carried from the recorded build.

[2] At least one upstream HEAD request failed in this execution environment, so the complete no-change skip path was not observed.

[3] At least one upstream HEAD request failed in this execution environment, so the complete no-change skip path was not observed.

Filesystem assertion: orphaned .tmp files after the re-run; observed 0, expected 0 (PASS). This is a filesystem assertion, not an executed operation, so it has no operation wall-clock, RSS, rows-written, or lake row-count measurement.

<sub>Incrementality scope: SCOPE=smoke, services=yellow,green,fhvhv, months=2025-06.</sub>

### Table 6: Analytical findings



| Question | Metric | Observed result | Δ | Δ (%) | Caveat |
|---|---|---|---:|---:|---|
| Q1 where and when is demand? | busiest pickup zone (LaGuardia Airport, Queens) | 550,537 trips |  |  | scope months: 2025-06; ranking may not hold across other seasons |
| Q1 where and when is demand? | trips in the busiest hour of day vs the quietest | busiest: hour 18: 1,433,175; quietest: hour 04: 349,796 | 1,083,379 | +309.72% | hour-of-day totals aggregated over the scope; not a time series |
| Q2 observed CBD congestion-charge metrics | share of trips carrying a nonzero CBD fee (9,772,321 trips) | 40.43% of 24,171,424 |  |  | The measured scope contains months 2025-06. No control group or seasonality adjustment is available. This is descriptive only, NOT a causal estimate. |
| Q2 observed CBD congestion-charge metrics | average total fare, CBD-charged vs not charged | CBD-charged trips: $43.67 (CBD fee charged); CBD-uncharged trips: $26.99 (no CBD fee) | $+16.68 | +61.78% | The charged and uncharged groups differ in trip length and geography by selection; selection bias prevents attributing their fare gap to the fee. The measured scope contains months 2025-06. No control group or seasonality adjustment is available. This is descriptive only, NOT a causal estimate. |
| Q2 observed CBD congestion-charge metrics | CBD fee revenue collected in the scope | $12,312,335.75 |  |  | Sum of a published per-trip fee column. The measured scope contains months 2025-06. No control group or seasonality adjustment is available. This is descriptive only, NOT a causal estimate. |
| Q3 what share of an fhvhv fare reaches the driver? | driver_pay / total_amount over 19,868,009 fhvhv trips | 61.63% |  |  | the fhvhv total is DERIVED from published components (the feed has no total_amount column), so the denominator is arithmetic, not a published figure. yellow and green publish no driver_pay at all and are excluded rather than counted as zero. |

<sub>Findings scope: SCOPE=smoke, services=yellow,green,fhvhv, months=2025-06. Every row carries a caveat. Congestion rows are descriptive, make no causal estimate, and label the charged-versus-uncharged comparison with its selection bias.</sub>

<!-- END GENERATED: 06_report.py -->

---

## The dashboard

Three tabs, one per business question, use a read-only connection. Run
`make dashboard` to inspect them. The congestion view labels its
charged-vs-uncharged comparison as descriptive and selection-biased. The driver
view excludes yellow and green because those feeds publish no `driver_pay` column.

The prior committed screenshots were removed after this audit because they
contained stale prose and could not be regenerated in the port-restricted audit
environment. `scripts/capture_screenshots.py` remains the committed, seeded
regenerator. Until that command is run successfully, dashboard screenshots are
not measured for this revision.

## The transformation graph

`make dbt-docs` generates and serves dbt's own documentation, including the lineage
graph below. Every edge here is derived from the `ref()` and `source()` calls in the
models. The committed screenshot is a captured artifact; regenerate it after model
changes with the documented screenshot script.

<img src="docs/images/dbt-lineage.png" width="900" alt="dbt lineage graph: the lake and taxi_zones sources feed stg_trips and stg_zones, which feed dim_date, dim_zone and int_trips_enriched, which fans out to fct_trip, the five gold marts and int_trip_economics, with three assert tests hanging off fct_trip and mart_congestion_pricing_impact">

Reading left to right: the two sources land in staging, staging conforms into
`int_trips_enriched`, and that intermediate model fans out to `fct_trip`, the five
gold marts, and `int_trip_economics`. The three `assert_` nodes on the right are
singular data tests, not models: `assert_cbd_fee_date_boundary`,
`assert_fare_reconciliation` and `assert_no_causal_column_naming` fail the build
rather than warn.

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
%%{init: {'htmlLabels': false, 'fontFamily': 'arial, helvetica, sans-serif', 'flowchart': {'htmlLabels': false, 'padding': 16, 'nodeSpacing': 60, 'rankSpacing': 70, 'useMaxWidth': true}}}%%
flowchart TD
    src[("CloudFront remote<br/>Parquet<br/>explicit URLs from<br/>validated scope config")]

    subgraph write[" "]
        policy["write path: owns the network<br/>rate-shaped probes ·<br/>bounded files per run"]
        ing["ingestion/<br/>urls · probe ·<br/>landing · retry"]
        bronze[("bronze/<br/>hive<br/>service=/<br/>year=/<br/>month=<br/>scope-filtered")]
        silver[("silver/<br/>UNIFIED_TRIP_SCHEMA<br/>scope-filtered")]
    end

    subgraph ctrl["control plane"]
        man[("meta._ingest_manifest<br/>etag · state · rows_landed")]
        condition["terminal state +<br/>parquet present => skip<br/>etag change or<br/>missing parquet =><br/>re-land"]
    end

    subgraph read[" "]
        dbtx["read path: gold only, read-only conn<br/>dbt<br/>staging →<br/>intermediate →<br/>marts"]
        gold[("gold/<br/>marts +<br/>fct_data_quality<br/>fct_trip")]
        dash["dashboard/ ·<br/>Streamlit"]
        rep["reports/ ·<br/>RESULTS.md ·<br/>summary.json"]
    end

    src --> policy --> ing
    ing --> bronze --> silver --> dbtx --> gold
    gold --> dash
    gold --> rep
    ing -.->|"upsert state"| man
    man -.-> condition -.-> ing
```

The manifest is drawn as a **separate control plane with dashed edges** because
incrementality is *state*, not a flag; the write ⊥ read boundary is asserted by
`tests/test_architecture.py`, not by convention. A terminal manifest state
(`VERIFIED` or `SKIPPED_UNCHANGED`) permits a skip only while the expected partition
Parquet is still present; the manifest never substitutes for the file.

```mermaid
%%{init: {'htmlLabels': false, 'fontFamily': 'arial, helvetica, sans-serif', 'flowchart': {'htmlLabels': false, 'padding': 16, 'nodeSpacing': 60, 'rankSpacing': 70, 'useMaxWidth': true}}}%%
flowchart TB
    subgraph sources["three sources, three<br/>kinds of drift"]
        y["yellow<br/>tpep_pickup_datetime<br/>Airport_fee ·<br/>trip_distance ·<br/>total_amount"]
        g["green<br/>lpep_pickup_datetime<br/>ehail_fee + trip_type<br/>DROPPED, with a reason"]
        f["fhvhv<br/>pickup_datetime<br/>airport_fee lowercase! ·<br/>trip_miles<br/>base_passenger_fare ·<br/>driver_pay ·<br/>NO total_amount"]
    end
    conform["conform/:<br/>pure expression<br/>builders,<br/>zero I/O"]
    u["UNIFIED_TRIP_SCHEMA:<br/>frozen schema<br/>service · trip_id ·<br/>pickup_ts · dropoff_ts<br/>pu_location_id ·<br/>do_location_id ·<br/>trip_miles · trip_seconds<br/>base_fare · tips · tolls<br/>surcharges ·<br/>cbd_congestion_fee<br/>total_amount · driver_pay*<br/>passenger_count*"]
    y --> conform
    g --> conform
    f --> conform
    conform --> u
    u --> stg["staging:<br/>stg_trips:<br/>ERROR rows QUARANTINED,<br/>not deleted"]
    stg --> inter["intermediate:<br/>int_trips_enriched ·<br/>int_trip_economics"]
    inter --> marts["marts: fct_trip ·<br/>dim_zone · dim_date<br/>zone_hour_demand ·<br/>od_matrix<br/>congestion_pricing_impact<br/>service_mix ·<br/>driver_economics"]
    note1["cbd_congestion_fee<br/>appears only in later<br/>source vintages;<br/>union_by_name=true<br/>is mandatory"]
    note2["* null-by-construction:<br/>driver_pay null for<br/>yellow/green<br/>passenger_count null<br/>for fhvhv"]
    note1 -.-> conform
    note2 -.-> u
```

In one image, the diagram shows the conform layer's problem: which columns are
renamed, which are dropped and why, and which are null by construction rather than
merely missing.

The boundary has three enforced constraints:

- `ingestion/` owns the network and knows nothing about marts, dbt or dashboards.
- `dashboard/` reads gold marts through a **read-only** connection and imports nothing
  from `ingestion/`, `lakehouse/` or `dq/`.
- **The lake on disk is the only contract between them**, and
  `tests/test_architecture.py` walks the AST import graph to prove it.

Every remaining diagram, with its rationale, is in
[`docs/architecture.md`](docs/architecture.md); the authoritative `.mmd` sources
are in [`docs/diagrams/`](docs/diagrams/). SVG export is not measured for this
revision for the reason recorded there. Decisions are recorded as
[10 ADRs](docs/adr/).

## Data

**Source.** NYC TLC Trip Record Data: yellow taxi, green (boro) taxi, and
high-volume for-hire vehicles. It is published by a New York City government agency as
**open public data with no account, no data-use agreement, and no API key**, served
from a CloudFront asset host.

**Licence.** MIT covers the **code only**. The dataset carries the city's own terms;
see [`DATA_NOTICE.md`](DATA_NOTICE.md), the `NOTE ON DATA` section of
[`LICENSE`](LICENSE).

**The three drift axes** are encoded in `cfg/sources.yaml`, exercised by committed
fixtures, and handled by name rather than normalised away. A live footer profile was
not retained, so this section does not claim a current live-schema census:

| # | Axis | Example |
|---|---|---|
| 1 | **Column added over time** | `cbd_congestion_fee` exists in 2025+ files only, because the CBD charge took effect 2025-01-05. `union_by_name=true` is mandatory across 2024/2025, and the column resolves to **NULL, never 0**, for earlier vintages |
| 2 | **Case drift** | yellow/green publish `Airport_fee`; fhvhv publishes `airport_fee`. Lower-casing this away silently zeroes the yellow airport fee |
| 3 | **Naming *and* semantics** | `tpep_*` / `lpep_*` / bare timestamps; `trip_distance` vs `trip_miles`; and fhvhv publishes **no `total_amount` at all**, so silver derives it; this is why DQ rule 5 excludes fhvhv, where the rule would be tautological |

**Only 3,000 rows are committed** (1,000 per service, 98,459 bytes, about 96 KiB)
plus the 265-row zone dimension at 12,331 bytes, sha256-asserted. `data/lake/` is
entirely gitignored: committing the derived lake would create a second source of
truth that silently disagrees with a feed the city restates. The remote-count artifact
is pinned to the **etag set** recorded in `reports/scale.json`; landed rows carry their
source etag in bronze and manifest metadata.
Full provenance and the data dictionary are in [`DATA_NOTICE.md`](DATA_NOTICE.md)
and [`data/README.md`](data/README.md).

## Quickstart

Nothing here needs a GPU, MPS, CUDA, PyTorch, or `brew install libomp`: DuckDB,
dbt-duckdb and Dagster all ship self-contained wheels, and there is **no model training
anywhere in this repository**.

```bash
# 1. Offline, no network. This is exactly what CI runs.
cp .env.example .env
make setup                     # uv sync --frozen --all-extras
make all SCOPE=ci              # runs against the committed 3,000-row sample

# 2. Remote smoke scope. Its measured size is written by the commands below.
make count  SCOPE=smoke        # footer reads only -> reports/scale.json
make all    SCOPE=smoke        # bootstrap -> ingest -> silver -> dq -> marts -> report
make bench  SCOPE=smoke

# 3. Or in Docker. The fresh-clone verifier prefers this path.
#    If Docker is unavailable it uses the host and labels the PASS as a fallback;
#    only the Docker path checks dashboard health.
docker compose up -d --build --wait
docker compose exec -T lakehouse make all SCOPE=ci
```

Ports, all overridable and none of them a framework default: dashboard **3260**,
Dagster **3261** (its own default 3000 is forbidden), and dbt docs **9261**.
Port **9260** is reserved for a possible DuckDB UI, but this repository does not
launch one. See [`docs/ports.example.md`](docs/ports.example.md).

```bash
make dashboard    # Streamlit on 3260
make dbt-docs     # the lineage graph on 9261
make dagster      # Dagster webserver on 3261
```

## Pipeline

Seven numbered stages at the repository root. `ls` **is** the architecture diagram;
each is a thin CLI shim over a package, with argparse confined to the `__main__` guard
so every stage stays importable and testable.

### `00_bootstrap.py`: schemas, meta tables, zone dimension

Idempotent: `CREATE ... IF NOT EXISTS` plus a sha256 comparison, so a second run does
no network I/O and no writes.

#### Output
`data/lake/nyc.duckdb` with schemas `meta` / `bronze` / `silver` / `gold` and tables
`meta._ingest_manifest`, `gold.fct_data_quality`,
`gold.quarantine_trip` · `dbt/seeds/taxi_zones.csv` (265 rows, 12,331 bytes)

#### Usage
```bash
make bootstrap SCOPE=smoke
```

### `01_ingest_bronze.py`: measure remotely, then land bronze

Two modes. `--count-only` reads **only Parquet footer ranges** and writes
`reports/scale.json`; it does not persist a complete source file and is the only
writer of a published remote row count anywhere in the repository. Default mode lands each partition through the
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

### `02_build_silver.py`: the unified schema contract

Reads **bronze Parquet from disk only**; it never re-fetches remote, as asserted by a test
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

### `03_data_quality.py`: 14 rules into a fact table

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

### `04_build_marts.py`: dbt staging, intermediate, marts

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

### `05_benchmark.py`: three published backends, ten queries, mechanical verdicts

Detects `/.dockerenv` and tags container trials so they cannot be aggregated into a
published summary.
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

### `06_report.py`: the only writer of published numbers

#### Output
`reports/RESULTS.md` · the generated block in `README.md`

#### Usage
```bash
make report SCOPE=smoke
uv run python scripts/check_numbers.py
```

## Data quality

<img src="reports/figures/dq_fail_rates.png" width="820" alt="Measured data-quality fail rate per rule on a log x-axis, orange bars for ERROR-severity rules that quarantine and blue for WARN rules that are recorded and kept">

The log scale keeps small nonzero fail rates visible beside larger ones. Regenerate
with `make figures`; it is rendered from `reports/dq_summary.json`, so it cannot show
a value no make target produced. What this does not support: between-month
uncertainty, because only the built scope was evaluated.

```mermaid
%%{init: {'htmlLabels': false, 'fontFamily': 'arial, helvetica, sans-serif', 'flowchart': {'htmlLabels': false, 'padding': 16, 'nodeSpacing': 60, 'rankSpacing': 70, 'useMaxWidth': true}}}%%
flowchart TB
    s[("silver<br/>partition")] --> fan["configured-rule evaluation<br/>dq/rules.py:<br/>pure predicates,<br/>one scan"]
    fan --> rec[("gold.fct_data_quality<br/>rule × service ×<br/>partition<br/>fail_rate · run_id ·<br/>git_sha")]
    rec --> cont["build continues"]
    fan -->|row fails any ERROR rule| q[("gold.quarantine_trip<br/>routed, NEVER deleted")]
    rec --> thr{"ERROR fail_rate<br/>above configured<br/>threshold?"}
    thr -->|yes| halt["BUILD HALTS<br/>unless measured with<br/>--no-gate"]
    thr -->|no| cont
    inv{{"accounting invariant,<br/>asserted in tests:<br/>count fct_trip +<br/>count quarantine_trip ==<br/>count silver"}}
    q --- inv
    rec --> trend["trend figures ·<br/>make figures"]
    rec --> checks["Dagster<br/>asset_check surface"]
```

The invariant node is what stops a builder from quietly deleting inconvenient rows;
DQ results are a **queryable fact table**, not log output.

Full scorecard: [`reports/DATA-QUALITY.md`](reports/DATA-QUALITY.md). One threshold
was adjusted post hoc: `dropoff_after_pickup` moved from 1.0% to 2.5% in commit
`0613c2c` after observing the data. The exact observed breakdown is disclosed in
[`data/README.md`](data/README.md) and in the commit message.

## Benchmark methodology

```mermaid
%%{init: {'htmlLabels': false, 'fontFamily': 'arial, helvetica, sans-serif'}}%%
sequenceDiagram
    participant H as Harness
    participant P as Connection
    participant D as DuckDB
    participant C as OS cache
    participant J as JSONL
    H->>P: open cold connection
    Note over H,P: fresh connection per cold trial
    P->>D: execute configured warmups
    D-->>C: read pages
    D-->>P: discard warmup result
    Note over P,D: warmup results are discarded
    P->>D: run configured measured repeats
    D-->>P: wall_ms and rows_out
    P->>P: update cumulative process RSS
    Note over P: RUSAGE_SELF<br/>ru_maxrss
    P->>J: append to run-specific trial log
    H->>D: profile bytes_read separately
    J->>H: quantiles and bootstrap interval
    H->>H: classify WIN, NULL, or REGRESSION
    Note over H,J: verdict uses CI relative to zero
    Note over C: OS cache is not<br/>purged by default
    Note over C: cold means a cold<br/>DB connection
    Note over C: the OS cache<br/>stays warm
    Note over P,J: ru_maxrss is process-wide
    Note over P,J: it includes earlier benchmark cells
    Note over P,J: it is not a per-query peak
    Note over H,J: not controlled: thermal state
    Note over H,J: not controlled: background processes
    Note over H,J: not controlled: remote network variance
```

The diagram states the uncontrolled confounders alongside the benchmark protocol.

<img src="reports/figures/a6_thread_scaling.png" width="700" alt="Ablation A6 thread scaling: median wall-time delta from the one-thread control, with bootstrap confidence intervals">

The chart shows the delta from the measured one-thread control with a bootstrap
interval for each variant. What this does not support: a hardware-general scaling
claim; the measurement covers one host and one query.

<img src="reports/figures/ablation_verdicts.png" width="620" alt="Bar chart of ablation verdict counts, each assigned mechanically from the bootstrap confidence interval">

This distribution is descriptive of the configured comparisons. What this does not
support: that every tuning helps, or a multiplicity-adjusted claim across the
comparison set.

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
- **DuckDB PRAGMAs are set in exactly one module.** Enforced twice: a grep step in
  `ci.yml` and `tests/test_architecture.py`.
- **Every report artifact carries a `run_meta` block** with the run id, git SHA,
  timestamp, platform, and whether measurement-relevant files were dirty. The three
  tracked Markdown documents regenerated by the reporting workflow are excluded via
  the same shared path constants their writers use; a source or config edit is not.
- **Benchmark trials are append-only JSONL.** Nothing is overwritten, so an aggregate
  can always be recomputed from the raw record.
- **Tables are generated, never typed.** `docs-drift.yml` re-renders the README and
  `RESULTS.md` from `reports/*.json` and fails on any diff.
- **`scripts/check_numbers.py`** scans every tracked Markdown file for grouped
  integers, decimals, and percentages. A token must be an exact or standard
  rendering available somewhere in the JSON measurement artifacts, or a used,
  justified structural exception. This is set membership, not field-level
  provenance.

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

Five repository tests:

| Test | Asserts |
|---|---|
| `tests/lakehouse/test_conform.py` | each service conforms to `UNIFIED_TRIP_SCHEMA` **exactly**: names, order and dtypes, checked against what DuckDB actually produces |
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
4. **Benchmarks are host-native and single-machine.** The published measurements
   exclude Docker trials. Nothing here is a distributed-systems claim.
5. **DQ thresholds are judgement calls.** `dropoff_after_pickup` was adjusted post
   hoc from 1.0% to 2.5% after observing the data (commit `0613c2c`); the thresholds
   remain choices, not facts.
6. **The upstream feed is restated occasionally.** Published numbers are pinned to the
   etag set in `reports/scale.json`, not to a date; a later re-run may legitimately
   differ, and the manifest will re-land the changed partition.
7. **The published scope is bounded and named on every table.** The configured `full`
window exists in `cfg/scope_full.yaml`, but it has **not** been executed, and no
full-scope result is reported.

There is **no LLM anywhere in this repository**: no model, no forecaster, no agent, and
therefore no cost table to look for.

## License

[MIT](LICENSE) © 2026 Armando Gonzalez: **for the code only**. The NYC TLC trip records
are open public data published by the City of New York under the city's own terms; see
the `NOTE ON DATA` section of `LICENSE`.

## Author

**Armando Gonzalez, AI/ML Engineer, M.S. in Data Science and AI**

[LinkedIn](https://www.linkedin.com/in/armandogon94/)
