# ADR-0003: Treat a CloudFront 403 as a rate limit, and shape every remote loop

**Status:** accepted · **Date:** 2026-07-25 · **Deciders:** Armando Gonzalez

## Context

Spec research observed an unpublished request-rate limit on
`d37ci6vzurychx.cloudfront.net`: after roughly 50–60 rapid range or HEAD
requests, **every** request returned `HTTP 403` with a CloudFront
`Request blocked.` body, *including files that succeeded seconds earlier*. The
response-body byte size was not retained as a repository measurement.
That approximate threshold is a planning input and was not measured by a
recorded run in this repository.

**This is not theoretical.** It fired during implementation on 2026-07-25: after a
3-file count, a 36-file count with 5-second spacing, and the footer reads behind
them, the next `make ingest SCOPE=smoke` got a 403 on its first HEAD. A retry
about five minutes later succeeded with no code change.

A 403 normally means "you are not allowed". Here it means "you are going too
fast". Getting that classification backwards turns a rate limit into an abandoned
backfill.

## Decision

Six mitigations, all of them, all on by default:

1. **`threads=1` for remote scans.** Each DuckDB thread opens its own HTTP stream,
   so threads are the *rate-limit* dial, not just the CPU dial.
   `lakehouse/session.py` **raises** if a remote session is asked for more than 2.
2. **`http_retries=8`, `http_retry_wait_ms=3000`, `http_retry_backoff=2`**, set in
   the one place PRAGMAs are set.
3. **`HTTP_SLEEP_S=5`** minimum between two file fetches in the landing loop, and
   in every probe loop.
4. **`MAX_FILES_PER_RUN=40`**, so a 159-file backfill is a sequence of bounded
   sessions rather than one unbounded overnight command.
5. **A manifest**, so a 403 costs **one file, not the run**. Its skip invariant is
   deliberately two-part: the existing state must be terminal (`VERIFIED` or
   `SKIPPED_UNCHANGED`) **and** the expected partition Parquet must still be
   present. A terminal row whose file is missing re-enters `CLAIMED`; an etag
   change does the same.
6. **`ingestion/retry.py` classifies a 403 from this host as `RETRY_LATER`, never
   `FATAL`**, and `RETRY_LATER` stops the run *cleanly* rather than retrying in
   place, because retrying inside the penalty box lengthens it.

CI never touches this host at all (AC-2); it runs `SCOPE=ci` against the committed
sample, enforced by an autouse socket guard in `tests/conftest.py` plus a grep in
the workflow.

## A bug this ADR is the reason for

The first 403 crashed the ingest rather than recording it. A partition whose *very
first* probe fails has no prior manifest state, and the state machine refused the
`None -> FAILED` transition. Fixed, and
`tests/ingestion/test_manifest.py::test_new_partition_may_enter_as_failed` pins it.
A rate-limit response has to be *recordable*, or resumability is theatre.

## Consequences

- A `full` backfill is planned as 3–4 sessions of ~40 files, not one command.
- `make count SCOPE=full` issues 159 HEADs and is itself near the threshold. It is
  documented as a run-once operation, never a loop.
- Remote benchmark cells are expensive and WAF-exposed, so some are published
  **empty with a stated reason** rather than estimated.
