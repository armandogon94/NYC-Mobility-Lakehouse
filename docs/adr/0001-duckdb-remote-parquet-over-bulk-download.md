# ADR-0001: Query remote Parquet over httpfs instead of bulk-downloading the dataset

**Status:** accepted · **Date:** 2026-07-25 · **Deciders:** Armando Gonzalez

## Context

The configured full NYC TLC feed is 159 monthly Parquet files published on a
CloudFront asset host. Its complete local footprint has not been measured because
the full run has not been executed. The obvious first move is `curl` in a loop and
then work locally. That is what most bootcamp lakehouse repos do.

It is the wrong move here, and the reason is measurable rather than aesthetic.

## Decision

**Remote query first, cache on first touch, never bulk download.** DuckDB's
`httpfs` extension answers `count(*)` from the Parquet *footer*, and answers a
projection from the relevant column chunks, using HTTP range requests. Data is
only written to local disk when a partition is deliberately landed into bronze,
and landing is one file per invocation through a manifest.

## Measured evidence, 2026-07-25 on this machine

| Question | Cost | Bytes downloaded |
|---|---|---|
| Row count, 3 files (`SCOPE=smoke`) | 11.7 s | footers only |
| Row count, 36 files (`SCOPE=dev`), 292,903,661 rows | 211.5 s | footers only |
| Out-of-year pickup timestamps across 12 yellow 2025 files | 204.4 s | one column |
| Peak RSS for the 36-file count | **0.07 GB** | n/a |

Counting 292.9 million rows across 36 remote files cost 211 seconds and 0.07 GB
of memory. The same answer by download would have cost roughly 7 GB of transfer
and the disk to hold it, for a number that was never going to be looked at twice.

## Consequences

Good:

- A reviewer can clone this repo and get a real nine-figure row count in under
  four minutes without bulk-downloading the configured full dataset.
- `reports/scale.json` can be regenerated cheaply, which is what makes the
  headline number a *measurement* rather than a historical artifact.
- Peak RSS stays under 1 GB for questions that would otherwise need the data
  resident.

Bad, and accepted:

- Every remote read is exposed to the CloudFront WAF (see ADR-0003), and one of
  them failed during implementation. The manifest is the mitigation.
- Remote reads are slower per query than local ones, which is precisely why the
  benchmark measures both rather than assuming.

## Alternatives rejected

**Bulk download, then work locally.** Slower to first answer, requires storing
every configured source file, and exposes the client to 159 full-file transfers.

**Download a sample and extrapolate.** Would make the headline number an estimate.
The entire point of this repository is that published numbers are measured.
