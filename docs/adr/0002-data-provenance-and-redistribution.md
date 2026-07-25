# ADR-0002 — Commit 3,000 rows, gitignore the lake, and separate code licence from data terms

**Status:** accepted · **Date:** 2026-07-25 · **Deciders:** Armando Gonzalez

## Context

NYC TLC trip records are published by the NYC Taxi & Limousine Commission, an
agency of the City of New York. The repository can access the files without
credentials, but credential-free access is not evidence of redistribution
rights.

The basis this repository relies on is NYC Administrative Code § 23-502 (the Open
Data Law) and the NYC Open Data Terms of Use. This repository reads those terms
as publishing the datasets for public use, subject to requirements that may
include identifying the source, retrieval date or version, and modifications.
[`DATA_NOTICE.md`](../../DATA_NOTICE.md) records that reading, the exact committed
files, and the warning that the statute and terms were not re-fetched when the
notice was written.

## Decision

1. **The repository commits a 3,000-row derived sample** (1,000 rows per service,
   98,459 bytes) with source URLs and sha256s in `data/sample/MANIFEST.json`, plus the
   265-row zone dimension at 12,331 bytes, sha256-asserted by
   `ingestion/zones.py`.
2. **`data/lake/` is entirely gitignored.** No bronze, silver or gold Parquet is
   ever committed, and `.gitignore` re-includes only `data/sample/*.parquet`.
3. **`LICENSE` carries a `NOTE ON DATA` section** stating that MIT covers the
   **code only** and naming the dataset and its terms.
4. **Attribution and modifications are in `DATA_NOTICE.md`**, with the exact
   committed source partitions, URLs, retrieval date, row counts, byte counts,
   and checksums copied from the sample manifest.

## Why a permissive source does not license carelessness

The contrast worth drawing is with gated data. A repository built on a DUA-bound
dataset may be unable to commit a single row. Here, the repository's reading of
the Open Data Law and Terms of Use permits the small attributed sample, but that
does not remove the need for data minimisation and explicit provenance.

Three reasons to keep it anyway:

- **A repository containing the derived lake would be unusable.** Nobody clones
  it, so nobody reads the code.
- **Committed data rots.** The city restates months. A committed copy becomes a
  silent second source of truth that disagrees with the feed, and `scale.json`
  pins published numbers to an **etag set** precisely so that disagreement is
  visible rather than absorbed.
- **The habit is the point.** A reviewer evaluating this for a data-engineering
  role is evaluating judgement about data handling, and "the licence allowed it"
  is not judgement.

## Consequences

- CI runs fully offline against `data/sample/`, which is what makes AC-2
  achievable at all.
- Reproducing the published numbers requires network access; the exact commands
  are in the README, and the scope that produced each number is named.
- The sample deliberately preserves dirty rows so the DQ tests have something real
  to catch.
