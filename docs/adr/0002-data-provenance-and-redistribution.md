# ADR-0002 — Commit 3,000 rows, gitignore the lake, and separate code licence from data terms

**Status:** accepted · **Date:** 2026-07-25 · **Deciders:** Armando Gonzalez

## Context

NYC TLC trip records are published by a New York City government agency as open
public data: no account, no data-use agreement, no API key, no click-through, and
no redistribution restriction. Verified by fetching the files with `curl` and no
credentials of any kind.

That is genuinely permissive. It is also exactly the situation in which a
repository gets careless, because nothing stops it.

## Decision

1. **The repository commits a 3,000-row derived sample** (1,000 rows per service,
   ~1.5 MB) with source URLs and sha256s in `data/sample/MANIFEST.json`, plus the
   265-row zone dimension at 12,331 bytes, sha256-asserted by
   `ingestion/zones.py`.
2. **`data/lake/` is entirely gitignored.** No bronze, silver or gold Parquet is
   ever committed, and `.gitignore` re-includes only `data/sample/*.parquet`.
3. **`LICENSE` carries a `NOTE ON DATA` section** stating that MIT covers the
   **code only** and naming the dataset and its terms.
4. **Attribution is in `data/README.md`**, with the landing page cited and the
   measured row counts recorded.

## Why a permissive source does not license carelessness

The contrast worth drawing is with gated data. A repository built on, say, MIMIC
or another DUA-bound medical set cannot commit a single row, and every reader
understands why. This dataset *could* be committed wholesale, and the discipline
has to come from the author instead of from the licence.

Three reasons to keep it anyway:

- **A 45 GB repository is unusable.** Nobody clones it, so nobody reads the code.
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
