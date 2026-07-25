# NYC Mobility Lakehouse — a medallion lakehouse over ~1 billion real NYC trip records, on one laptop

> ## Status: specification complete, implementation not started.
>
> This repository currently contains **a specification and nothing else**. There is no pipeline, no
> data, no lake, no marts, no benchmark, and no measured result. Every table below is intentionally
> **empty** — the columns are the contract, and they will be filled by
> [`06_report.py`](docs/AGENT-BRIEF.md) from committed JSON artifacts, never by hand.
>
> The full build specification is [`docs/AGENT-BRIEF.md`](docs/AGENT-BRIEF.md). Progress is tracked in
> [`docs/PROGRESS.md`](docs/PROGRESS.md).

---

## Thesis

Every data-engineering portfolio has "bronze / silver / gold plus dbt." The hard part is not the
medallion architecture — it is **measurement rigor applied to a dataset that fights back**.

New York City publishes a record of every taxi and Uber/Lyft trip it regulates: close to a billion
rides. This project ingests, conforms, cleans, and queries all of it **on a single laptop with no
cloud bill**, and then measures exactly how much each engineering decision actually bought —
partitioning, compression codec, row-group sizing, sort order, projection width, thread count, and
querying the files remotely versus storing them locally.

Three things are outside the usual distribution, and all three are hard for the same reason: they
require publishing numbers that might be disappointing.

1. **A query benchmark that would survive peer review, on a laptop.** Four storage backends × eight
   canonical queries × seven repeats × {cold-process, warm}, instrumented for *bytes actually read*
   from DuckDB's profiler — not file sizes — plus peak RSS, p50/p95, and a **bootstrap 95 %
   confidence interval on every delta**, with a `WIN / NULL / REGRESSION` verdict assigned
   mechanically from whether that interval excludes zero.
2. **A data-quality *fact table*, not a pass/fail log.** Fourteen named rules evaluated per service
   per month into `gold.fct_data_quality`, so failure rates are queryable and trendable across 53
   months. Failing rows are **quarantined, never deleted**, and the accounting invariant
   `fct_trip + quarantine_trip == silver` is asserted in tests.
3. **Schema drift as a first-class contract.** Three services whose schemas differ in column count
   (19 / 20 / 21 / 25), in timestamp naming (`tpep_*` / `lpep_*` / `pickup_datetime`), in case
   (`Airport_fee` vs `airport_fee`), in semantics (`trip_distance` vs `trip_miles`, `total_amount` vs
   `base_passenger_fare`), and **across time** — `cbd_congestion_fee` exists only from 2025 — unified
   into one frozen 16-column schema with a CI-enforced contract test.

### The three business questions, before any technology

1. **Where and when is demand**, by pickup zone and hour of week?
2. **What changed when the CBD congestion charge took effect on 2025-01-05** for trips entering
   Manhattan below 60th St? *(Descriptive only. There is no control group and no seasonality
   adjustment, so this project will publish a pre/post difference and explicitly refuse to call it a
   causal estimate.)*
3. **What share of an fhvhv passenger fare reaches the driver**, by year?

---

## Honesty commitments — stated before any measurement exists

These are the reason the tables below are empty rather than optimistic.

- **A null result is a legitimate, publishable outcome.** So is a regression. At least five of the
  planned ablations are genuinely expected to return "no significant difference," and each one is a
  finding when measured correctly and reported with its confidence interval.
- **Six ablations that all "win" would be evidence of a broken protocol, not of skill.** If that
  happens, this README will say so and describe the re-verification performed.
- **No number will be hand-typed.** `06_report.py` is the only writer of published numbers; every
  table renders from `reports/scale.json`, `reports/benchmarks/summary.json`, and
  `gold.fct_data_quality`, and a CI drift gate fails the build on any manual edit.
- **The headline row count will be whatever was measured.** If the full scope measures 968,431,207
  rows, this README will say *968 million* — not "1 billion," not "~1B." A CI check greps for it.
- **No badge will appear before the thing it claims is true**, and there is no hosted instance, so
  there will never be a `Live:` link.

---

## Dataset

**NYC TLC Trip Record Data** — yellow taxi + green taxi + high-volume for-hire vehicles (Uber/Lyft).

| | |
|---|---|
| Source | [NYC Taxi & Limousine Commission trip records](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page) |
| Access | Public, **ungated** — no account, no data-use agreement, no API key |
| Format | Monthly Parquet files, read remotely over HTTPS via DuckDB `httpfs` |
| Planned window | 2022-01 → 2026-05, three services, 159 files |
| Scale | to be measured — see the empty Table 1 |
| Licence | NYC open public data; **the MIT licence in this repo covers the code only** (see [`LICENSE`](LICENSE)) |
| Committed to git | **only a 3,000-row derived sample** (~1.5 MB) at `data/sample/`, for tests and the offline quickstart |

Three documented upstream realities this project treats as engineering material rather than
inconvenience: the schemas drift across services and across time; the origin host rate-limits and
returns HTTP 403 to a rapid client; and the data is verifiably dirty — the city's 2025 monthly files
contain trips timestamped 2007, 2008 and 2009. None of these will be silently filtered away.

**No GPU, no MPS, no CUDA, no PyTorch, and no model training anywhere in this project.** Unlike the
sibling ML repos in this portfolio, nothing here needs `brew install libomp` — DuckDB, dbt-duckdb and
Dagster all ship self-contained wheels.

---

## Planned stack

Python 3.12 · DuckDB · dbt-core + dbt-duckdb · Dagster · Polars (aggregated results only) ·
Streamlit · Docker · uv · pytest · ruff · mypy · GitHub Actions.

Ports (from the portfolio-wide allocation, documented in [`docs/ports.example.md`](docs/ports.example.md)):
dashboard `3260` · Dagster webserver `3261` · DuckDB UI `9260` · dbt docs `9261`.

---

## Results

**All tables below are empty by design.** They will be rendered by `06_report.py` from committed JSON
artifacts. A number appears here only after a `make` target produced it.

### Table 1 — Lakehouse scale & build

| Layer | Files | Rows | On-disk (GB) | vs source (%) | Build wall-clock | Peak RSS (GB) | Throughput (rows/s) |
|---|---|---|---|---|---|---|---|
| remote source | | | | | | | |
| bronze | | | | | | | |
| silver | | | | | | | |
| gold | | | | | | | |
| **TOTAL** | | | | | | | |

### Table 2 — Query latency by storage backend

| # | Query | Rows out | Backend | Cold p50 (ms) | Cold p95 (ms) | Warm p50 (ms) | Warm p95 (ms) | Bytes read (MB) | Peak RSS (GB) | Speedup vs remote (×) |
|---|---|---|---|---|---|---|---|---|---|---|
| | | | | | | | | | | |

<sub>8 queries × 4 backends (`remote_httpfs`, `local_parquet_hive`, `local_parquet_flat`,
`duckdb_native`) = 32 rows. `Bytes read` will come from DuckDB profiling output, not from file
sizes.</sub>

### Table 3 — Ablations, with mechanical verdicts

| Ablation | Variant | Median wall (ms) | Δ vs control (ms) | Δ (%) | 95% CI of Δ | Bytes read (MB) | On-disk (GB) | Verdict |
|---|---|---|---|---|---|---|---|---|
| | | | | | | | | |

<sub>Six blocks: partition pruning · compression codec · row-group size · sort-within-partition ·
projection width · thread count. `Verdict` ∈ {WIN, NULL, REGRESSION}, assigned mechanically —
`NULL` iff the bootstrap 95 % CI of Δ contains zero.</sub>

### Table 4 — Data-quality scorecard

| Rule ID | Description | Severity | Services | Rows checked | Rows failed | Fail rate | Worst partition | Trend (53 mo) |
|---|---|---|---|---|---|---|---|---|
| | | | | | | | | |

<sub>14 rules. Fail rates to 4 decimal places — several real rates are expected around
0.001–0.01 %, and rounding them to 0.00 % would destroy the finding.</sub>

### Table 5 — Incrementality & idempotency

| Operation | Partitions touched | Files read | Rows written | Wall-clock | Peak RSS | Row count after | Idempotent? |
|---|---|---|---|---|---|---|---|
| | | | | | | | |

### Table 6 — Analytical findings

| Question | Metric | Pre-period | Post-period | Δ | Δ (%) | Caveat |
|---|---|---|---|---|---|---|
| | | | | | | |

<sub>The `Caveat` column is mandatory on every row. The congestion-charge rows will state that the
difference is descriptive, has no control group and no seasonality adjustment, and is **not** a causal
estimate.</sub>

*(A seventh table — LLM natural-language-to-SQL evaluation with execution accuracy, p50/p95 latency
and total USD spent — exists only in the specification as an optional, hard-gated final slice. If it
is not built, it will not appear here, and `docs/adr/0008-no-llm-component-and-why.md` will stand as
the explanation.)*

---

## Planned architecture

To be authored as six Mermaid diagrams (`.mmd` sources plus exported `.svg`, both committed) covering
the system architecture, the ingest state machine, the medallion lineage and schema-drift contract,
the data-quality gate, partition pruning, and the benchmark protocol. Starter syntax for all six is in
[`docs/AGENT-BRIEF.md`](docs/AGENT-BRIEF.md) §7.4.

The defining structural rule: **the write path and the read path share nothing but the lake on disk.**
`dashboard/` may not import `ingestion/`, `lakehouse/`, or `dq/`; `ingestion/` may not import `dbt/`,
`dashboard/`, or `orchestration/`; and deleting the `orchestration/` package entirely must leave the
CLI pipeline working. All three are asserted by an import-graph test, not by convention.

---

## Repository structure

Currently:

```bash
26-nyc-mobility-lakehouse/
├── README.md              # this file — a placeholder, to be rewritten during implementation
├── LICENSE                # MIT (code only) + a note on the dataset's separate terms
├── .gitignore
├── pyproject.toml         # Python 3.12, pinned dependency set — not yet locked or installed
└── docs/
    ├── AGENT-BRIEF.md     # the full build specification
    ├── PROGRESS.md        # slice checklist, all unticked
    └── ports.example.md   # port convention for this repo
```

The target layout is in [`docs/AGENT-BRIEF.md`](docs/AGENT-BRIEF.md) §4. Once implementation starts,
this tree is regenerated from `git ls-files` by a script and a CI job fails the build if it drifts.

---

## Quickstart

**Not available yet.** There is nothing to run. When implementation lands, the documented quickstart
will be a fresh-clone-verified `docker compose up --build && make all SCOPE=smoke` that completes
offline against the committed 3,000-row sample, and a committed script will prove it from a throwaway
clone on every commit.

---

## License

MIT for the code — see [`LICENSE`](LICENSE). The MIT grant **does not extend to the NYC TLC trip
records**; that data is published by New York City under its own terms, which are named in `LICENSE`.

## Author

Armando Gonzalez
