# ADR-0007 — Benchmarks run host-native; container trials are tagged and excluded

**Status:** accepted · **Date:** 2026-07-25 · **Deciders:** Armando Gonzalez

## Context

The repository ships a Dockerfile and a compose file, and the fresh-clone verifier
runs the pipeline inside a container. It would be convenient to run the benchmark
there too, so the numbers came from the same reproducible environment.

That would make the numbers worse *and* less reproducible. Docker Desktop for Mac
runs containers inside a Linux VM and routes bind-mount I/O through a
virtualization layer (virtiofs / gRPC-FUSE). Storage-layout measurements are
exactly the thing that layer distorts: it changes the relationship between file
count, read size and latency, which is the entire dependent variable of Table 2.
A "hive vs flat" verdict measured through virtiofs would not transfer to Linux
bare metal, and would not even be stable across Docker Desktop versions.

## Decision

**Published benchmark numbers are host-native only.**

`05_benchmark.py` checks for `/.dockerenv`. Inside a container it prints a loud
warning banner and tags every trial `environment=container`. Container trials are
recorded in the raw JSONL but are **never** aggregated into
`reports/benchmarks/summary.json`, and `environment` is carried on every cell so
the exclusion is auditable rather than asserted.

CI builds the image but deliberately does **not** run the benchmark.

## Consequences

- Table 1 and Table 2 footers name the host: MacBook Pro, Apple Silicon, 10 cores
  (4 performance + 6 efficiency), 32 GB, host-native.
- Nothing here is a distributed-systems claim, and the README's Limitations
  section says so.
- The container path is still verified end to end for *correctness* by
  `scripts/verify_fresh_clone.sh` — just not for *performance*.
