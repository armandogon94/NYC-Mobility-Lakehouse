# Benchmark methodology

What was measured, how, and — the part that matters — **what was not controlled**.

## Protocol

| Parameter | Value | Why |
|---|---|---|
| Recorded repeats per cell | **7** | A p95 over fewer than 7 trials is not a p95. This is the floor, declared in `cfg/bench.yaml` and asserted by `tests/test_config.py` |
| Discarded warmups | **2** | Removes first-touch effects (extension load, catalogue open, page-cache fill) from the recorded sample |
| Modes | `cold`, `warm` | See below |
| Bootstrap resamples | **10,000** | Percentile bootstrap on the median |
| Confidence level | 95 % | |
| RNG seed | 1337, fixed | A published interval that moves between runs of the same data is not a measurement |
| Process model | **single-process** | Two concurrent benchmark processes measure each other |

## What "cold" means here, verbatim

> **"Cold" = a fresh DuckDB connection per trial; the macOS page cache is NOT purged
> (that requires `sudo purge`, which is off by default for reproducibility). Warm =
> same connection, post-warmup.**

This is stated this precisely because "cold" is the single most abused word in
storage benchmarking. Purging the page cache would need `sudo` on every trial, would
make the numbers depend on how much unrelated I/O the machine had recently done, and
would make the benchmark unrunnable in CI. The consequence is real and is stated in
the README's Limitations: **the cold numbers understate a true cold start.** A
`--truly-cold` side experiment using `sudo purge` is a documented possibility, not
part of `make bench`.

## Bytes read, and the limitation that matters

`bytes_read` is taken from **DuckDB's own detailed profile**, not from
`os.path.getsize`. That distinction is the whole point of the column: file size tells
you how big a file is, the profiler tells you how much of it the engine actually
touched, and only the second can demonstrate that pruning and projection pushdown
fired.

**It does not work for the Parquet backends at DuckDB 1.5.5.** Measured:

| Backend | Q3 (high-cardinality group-by) | Q8 (needle) |
|---|---:|---:|
| `duckdb_native` | 147.2 MB | 6.0 MB |
| `local_parquet_hive` | ~0.1 MB | ~0.1 MB |
| `local_parquet_flat` | ~0.1 MB | ~0.1 MB |

The native table scan populates a scan-bytes counter; the Parquet reader does not.
The near-zero Parquet figures are a **gap in the instrumentation, not evidence of
pruning**, and the cross-backend bytes comparison this benchmark was designed around
is therefore **unavailable** at this version.

Two options existed. Substitute `os.path.getsize` — which is a different quantity and
would have worn the same column heading, quietly turning "bytes the engine read" into
"bytes the file contains". Or publish the profiler's answer with this caveat attached.
The second is what happened. The profiling extractor in `bench/profile.py` walks the
profile tree defensively and reports a missing counter as `None`, never as `0`,
because a `0` in a bytes-read column is a false claim about pruning.

Profiling runs as a **separate, unrecorded execution** per cell, because profiling
itself costs time and must not contaminate the published timings.

## Memory field: cumulative process high-water, not per-query peak

The benchmark records `process_peak_rss_gb_cumulative` from
`resource.getrusage(RUSAGE_SELF).ru_maxrss`. All cells execute in one Python
process, so this value is a **monotonic process-wide high-water mark** that
includes every earlier cell. It is not, and is not labelled as, a per-query peak.
The repeated 0.96/1.12 GB values in the recorded sweep are therefore expected
high-water plateaus, not evidence that those individual queries had identical
memory use.

This field was retained because it still proves the benchmark process remained
within the machine ceiling. Measuring a true per-query peak would require
sampling current RSS during each execution; `ru_maxrss` cannot provide that
isolation.

## Verdicts are mechanical

`bench/stats.py::verdict` takes a confidence interval and a direction. That is its
entire signature — a test asserts there is no third parameter, so there is no
threshold to tune and no "practical significance" adjustment available:

- **NULL** iff the 95 % CI of the delta **contains zero**.
- **REGRESSION** iff the interval lies entirely on the worse side.
- **WIN** iff it lies entirely on the better side.

An interval whose bound touches exactly zero is NULL, not WIN. A NULL verdict is a
**passing outcome and a publishable finding**, and a table of six ablations that all
returned WIN would be evidence of a broken protocol rather than evidence of skill.

## What is NOT controlled

Published because publishing your own confounders is the cheapest credibility signal
available:

1. **Thermal state.** No cooldown between cells, no thermal monitoring. A long run may
   drift as the machine heats.
2. **Other processes.** The machine was not quiesced. An editor, a browser and a
   language server were running.
3. **Network variance on the remote backend.** Not applicable to the published table,
   because the remote backend is absent from it (below), but it applies to any remote
   figure quoted from Table 1.
4. **APFS free-space fragmentation.** Files were written in one session onto a
   partially-full volume. A freshly-formatted disk may lay them out differently.
5. **Page-cache contents at the start of a run.** See "cold" above.

## Why `remote_httpfs` is absent from Table 2

`remote_httpfs` was not run in the published sweep. The harness supports it, but
`reports/benchmarks/summary.json` contains no remote cells, so Table 2 publishes
three backends across ten queries and makes no remote latency claim.

## Ablations

Six, each stated as a hypothesis **before** measurement so that a NULL is a finding
rather than an absence. Two design notes:

- **A5 is a matched pair (`q9` / `q10`).** The first version compared a scan-aggregate
  against a high-cardinality group-by and returned REGRESSION — which measured the
  group-by, not the projection. The replacement holds the aggregate shape constant and
  varies only the number of columns referenced: 13 against 2.
- **A2, A3 and A4 copy one partition only** and clean up in a `finally` block. Disk is
  the binding constraint, and a benchmark that fills the disk it is measuring is not a
  benchmark.

## Environment

Every trial records `environment`. `05_benchmark.py` checks for `/.dockerenv`, prints
a warning banner, and tags container trials so they can never be aggregated into a
published summary — Docker Desktop for Mac routes bind-mount I/O through a
virtualization layer whose throughput is a fraction of host-native
([ADR-0007](adr/0007-benchmarks-run-on-host-not-in-docker.md)).

Published numbers were measured on: MacBook Pro, Apple Silicon, 10 cores
(4 performance + 6 efficiency), 32 GB RAM, host-native, DuckDB 1.5.5, Python 3.12.13.

## Raw data

Every trial is appended as one JSON line to
`reports/benchmarks/raw/trials_<run_id>.jsonl` and **nothing is ever overwritten**, so
any aggregate in `summary.json` can be recomputed from the raw record.
`summary.json` records the exact raw path, SHA-256, line count, and trials run id.
The 539-line, 188 KB raw file behind the published summary is explicitly
unignored for commit; all other raw files remain ignored so exploratory runs do
not grow the repository without bound.
