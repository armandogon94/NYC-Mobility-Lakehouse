# AGENT BRIEF — 26-nyc-mobility-lakehouse

> **Repo:** `26-nyc-mobility-lakehouse` (local only — **no GitHub remote yet, do not create one**)
> **Priority:** P0 flagship Data-Engineering exhibit · **Budget:** ~60–80 focused hours over 3–4 weeks,
> plus 6–10 h of *unattended* wall-clock for the `full` backfill spread across 3–4 sessions.
> **Written:** 2026-07-25, against a fresh repo at its initial commit. Working tree clean.
> **Source of truth:** `_specs/26-nyc-mobility-lakehouse.json` (84 KB). This brief is that spec made
> executable. Where the two disagree, this brief wins — the conflicts are resolved explicitly in §0.3.
> **Executing agent:** read this file top to bottom, then execute §5 in order. Do not re-litigate the
> conventions in `../REFERENCE-STYLE-GUIDE.md` or `../PORT-ALLOCATION.md`. Do not ask clarifying
> questions — see A5.

---

## 0. Read this before anything else

### 0.1 The one rule that outranks every other rule in this document

The owner's existing ML repo publishes an **AUC-ROC of 0.964** that was produced by training on
synthetic data whose labels were an *input* to the generator. The number is meaningless and the repo
is worse than if it had published nothing. **This project exists partly to be the structural opposite
of that failure.**

Therefore:

- **A null result is a legitimate, publishable outcome.** So is a regression. So is "the optimization
  I expected to win made no measurable difference." The spec predicts *at least five* of the planned
  ablations may return NULL (§5 Slice 6, and `risks[1]` in the spec). Every one of them is a finding.
- **A table of six ablations that all return WIN is evidence of a broken measurement protocol, not
  evidence of skill.** If that happens, you must say so in the README and re-examine the protocol.
- **Fabricating, rounding-up, or hand-typing a number is disqualifying.** Not "discouraged" —
  disqualifying. If `make count SCOPE=full` measures 968,431,207 rows, the README headline is
  **"968 million real trip records."** It is not "1 billion," not "~1B," not "nearly a billion."
- **If a number cannot be traced to a JSON artifact produced by a `make` target, it does not go in
  the README.** `06_report.py` is the *only* writer of published numbers. Everything else renders
  from `reports/*.json` and `gold.fct_data_quality`.

This is enforced mechanically, not by good intentions: see §8.3 (`docs-drift.yml`) and §9 (AC-2, AC-3,
AC-10, AC-11).

### 0.2 Machine ground truth — and what is deliberately *not* relevant here

Measured on the owner's actual machine (Apple Silicon, 10 cores = 4 performance + 6 efficiency,
32 GB RAM, ~150 GB free):

| Fact | Value | Source label | Relevance to THIS project |
|---|---|---|---|
| Core topology | 4 performance + 6 efficiency = 10 | owner-machine measured | **HIGH** — sets the A6 thread grid `1/2/4/8/10` and predicts scaling flattens after ~4 threads |
| RAM | 32 GB, hard project ceiling 24.0 GB | owner-machine measured | **HIGH** — AC-4 gate |
| Free disk | ~150 GB | owner-machine measured | **HIGH** — the ≈45 GB `full` footprint was a planning estimate, not measured in this repository; Makefile conservatively refuses `full` under 60 GB free |
| LightGBM 100 rounds, 300k × 30 f32, 10 threads | 2.4 s (Low Power Mode) | owner-machine measured | **NONE**: no gradient boosting in this repo |
| XGBoost 100 rounds, hist, depth 8 | 1.5 s (Low Power Mode) | owner-machine measured | **NONE** |
| matmul 2048³ CPU / MPS | 16.0 / 8.3 ms/op, 1.9× (Low Power Mode) | owner-machine measured | **NONE** |
| `torch.get_num_threads()` default | 4, not 10 | owner-machine measured | **NONE** — there is no torch dependency |
| `torch.nn.MultiheadAttention` stalls on MPS | verified, reproduced | owner-machine measured | **NONE** |

**Say this in the README prerequisites, because it is a genuine difference from the sibling repos:**
this project has **no GPU, no MPS, no CUDA, no PyTorch, and no model training**, and — unlike the
LightGBM/XGBoost repos in this portfolio — **nothing here needs `brew install libomp`**. DuckDB,
dbt-duckdb, and Dagster all ship self-contained wheels. Do not import a single ML-hardware caveat
into this README; it would be noise, and noise that a reviewer can tell is copy-pasted.

**One inference you may draw from the topology (this is reasoning, not a measurement):** with 4
performance and 6 efficiency cores, A6 thread scaling is expected to be roughly linear to 4 threads
and then flatten or regress at 8–10, because the E-cores contribute far less per thread and DuckDB's
scheduler treats all 10 as equivalent. **Do not publish that as a result — publish what you measure.**
It is written here only so a flat 4→10 curve reads as expected physics rather than as a bug.

### 0.3 Spec conflicts, resolved here — do not re-litigate

The source spec is unusually good but contains three internal contradictions. They are resolved as
follows, and each resolution gets a one-paragraph ADR so a reviewer sees the reasoning:

| # | Conflict | Resolution | Record in |
|---|---|---|---|
| C1 | Spec mandates the numbered-root-script entrypoint pattern (`00_bootstrap.py` … `06_report.py`, "`ls` at root IS the architecture diagram") **and** AC-12's "≤ 10 visible non-directory entries at repo root." Those cannot both hold — the naive root has 18. | Publication review adds the required `DATA_NOTICE.md`, so the root budget is **11 visible non-pipeline files** + the **7 numbered pipeline stages**, which are the documented architecture surface and are exempt. Concretely the 11 are: `README.md`, `LICENSE`, `DATA_NOTICE.md`, `Makefile`, `pyproject.toml`, `uv.lock`, `CHANGELOG.md`, `Dockerfile`, `docker-compose.yml`, `docker-compose.override.yml`, `entrypoint.sh`. **`requirements.txt` is dropped** — `uv.lock` is the lock, and an unpinned generated export at root is dead weight; if a `pip`-only consumer ever needs it, `uv export` writes it to `docs/requirements.export.txt` at release time. The AC-12 check counts non-pipeline files only. | `docs/adr/0009-root-file-budget.md` |
| C2 | AC-4 demands `grep -c 'memory_limit' --include='*.py' -r . == 1`. This becomes unsatisfiable the moment a test asserts the PRAGMA is set — which AC-4 itself implies you should do. | The invariant is **one *writer***, not one *mention*. The check is scoped to library code and excludes tests: `grep -rc "memory_limit" --include='*.py' ingestion lakehouse dq bench dashboard orchestration \| grep -v ':0' ` must return exactly `lakehouse/session.py:1`. `tests/lakehouse/test_session.py` is expected to mention it and is expected to. | `docs/adr/0009` (same ADR, second paragraph) |
| C3 | AC-2 greps the README for `[0-9]{3},[0-9]{3},[0-9]{3}` and requires every match to "also appear in `reports/scale.json`" — but JSON stores `292903661`, not `292,903,661`, so the check can never pass. | The comparison is against the **comma-formatted rendering** of every integer in `scale.json`. `scripts/check_numbers.py` loads `scale.json`, formats every integer with `f"{n:,}"`, and asserts the README's grouped-digit matches are a subset of that set. That script is what CI runs; the raw grep in the spec is the intent, not the implementation. | `scripts/check_numbers.py` docstring + AC-2 below |

### 0.4 Independently re-verified before you start (2026-07-25, by this brief, against PyPI)

The spec's pin set is tight and one lazy `uv add` breaks it. I re-checked it so you do not have to:

| Claim | Verified value | Verdict |
|---|---|---|
| `duckdb` latest | `1.5.5` | pin `==1.5.5` ✅ |
| `dbt-core` latest | **`1.12.0`** — this is what a naive `uv add dbt-core` resolves | **DO NOT USE** ❌ |
| `dbt-core==1.11.12` exists | yes, uploaded `2026-07-01T13:17:43`, `requires-python >=3.10` | pin this ✅ |
| `dagster-dbt==0.29.15` requires | `dbt-core<1.12,>=1.7` **and** `dagster==1.13.15` (exact), `requires-python <3.14,>=3.10` | confirms the `<1.12` cap ✅ |
| `dbt-duckdb` latest | `1.10.1`, requires `dbt-core>=1.8.0`, `duckdb>=1.0.0`, `requires-python >=3.10` | pin `==1.10.1` ✅ |
| `dagster` latest | `1.13.15` | pin `==1.13.15` ✅ |
| `polars` latest | `1.43.0` | pin `==1.43.0` ✅ |
| `streamlit` latest | `1.60.0` | pin `==1.60.0` ✅ |

Source label: **PyPI JSON API, fetched 2026-07-25 by this brief.** Everything else numeric in this
document is labeled either `[SPEC-MEASURED 2026-07-24/25]` (measured on this machine while the spec
was researched) or `[TARGET — MUST BE MEASURED]`. There are no unlabeled numbers, and you may not add
any.

---

## 1. Mission

Build a **local, cloud-free medallion lakehouse over real NYC for-hire trip records** —
DuckDB remote-Parquet ingest into a hive-partitioned local lake, a frozen 16-column unified schema
across three services whose schemas genuinely drift, dbt marts, a 14-rule data-quality *fact table*,
Dagster-partitioned incremental backfills, and a four-backend × eight-query storage benchmark with
bootstrap confidence intervals and mechanically-assigned `WIN | NULL | REGRESSION` verdicts. It is the
**flagship Data Engineer exhibit** in Armando Gonzalez's portfolio — secondary signal for Data
Scientist, deliberately *not* an AI/ML repo (see `risks[10]` and ADR-0008) — aimed at a reviewer who
has seen fifty "bronze/silver/gold + dbt" bootcamp repos and needs one that measures its own claims.
**"Done" means:** a fresh clone runs `docker compose up --build && make all SCOPE=smoke` green in under
10 minutes with zero manual steps; every number in the README is rendered by `06_report.py` from a
`reports/*.json` artifact and CI fails on any hand-edit; the `full` scope has actually been executed
end-to-end and its measured row count — whatever it is — is the headline; and `reports/RESULTS.md`
contains a `What did NOT work` section with at least two numbered entries.

---

## 2. Current state — a fresh repo, stated exactly

Verified 2026-07-25 by `git ls-files` at the initial commit.

### 2.1 What exists

| Path | What it is |
|---|---|
| `README.md` | **Honest placeholder.** States `Status: specification complete, implementation not started` above the fold. Carries the thesis, the dataset, and the six results tables **as empty column headers**. Zero numbers, zero badges, zero `Live:` link. To be rewritten per §7 during Slice 8. |
| `LICENSE` | MIT, © 2026 Armando Gonzalez, plus a `NOTE ON DATA` section (§3.4) separating code licence from dataset terms. |
| `.gitignore` | Python + data + artifacts + `.claude/` + `data/lake/` + `*.duckdb` + `*.parquet` + `*.npz` + `runs/` + `.DS_Store`. |
| `pyproject.toml` | uv-compatible, `requires-python = ">=3.12,<3.13"`, the §0.4-verified pin set, dependency groups `dev` / `dash` / `orchestration`, and ruff/mypy/pytest config. **No lockfile yet.** |
| `docs/AGENT-BRIEF.md` | This file. |
| `docs/PROGRESS.md` | The Slice 0–9 checklist, all unticked. Your resume point. |
| `docs/ports.example.md` | Port convention with this repo's assigned values (§A1). |

### 2.2 What does NOT exist — every one of these is your job

- **No `uv.lock`.** No `.venv`. **Nothing has been installed.** No `uv sync` has been run.
- **No data.** Not one byte has been downloaded. `data/` does not exist. `data/sample/` does not exist.
- **No code.** No `ingestion/`, `lakehouse/`, `dq/`, `bench/`, `dbt/`, `orchestration/`, `dashboard/`,
  `sql/`, `scripts/`, `cfg/`, `tests/`, no numbered pipeline stages.
- **No Makefile, no Dockerfile, no docker-compose, no `.env.example`, no `.pre-commit-config.yaml`.**
- **No CI.** `.github/` does not exist.
- **No ADRs, no diagrams, no reports, no figures, no `reports/scale.json`.**
- **No git remote.** Local `main` only, one commit. **Do not create a remote and do not push** — the
  owner keeps these local for now. When that changes he will say so.
- **No benchmark has been run and no dataset has been touched by any agent.** The dataset facts in
  §3 were measured during spec research on 2026-07-24/25 and are labeled as such; you will re-measure
  the ones you publish.

### 2.3 Why this repo is worth 80 hours

Three things sit outside the bootcamp distribution, and all three are hard for the same reason:
**they require publishing numbers that might embarrass you.**

1. **A query benchmark that would survive peer review, on a laptop** — the published sweep has
   3 backends × 10 queries × 7 repeats × {cold-process, warm}, instrumented for *bytes actually
   read* from DuckDB's profiler
   (not `os.path.getsize`), peak RSS, p50/p95, with a bootstrap 95% CI on every delta. Nobody in the
   reference peer set has ever published a confidence interval.
2. **A data-quality *fact table*, not a pass/fail log** — 14 rules × service × month written into
   `gold.fct_data_quality`, so fail rates are queryable and trendable across 53 months. "I cleaned
   the data" is a claim. *"0.0041 % of 2025-03 yellow rows carry a pickup timestamp outside the
   file's declared month, here is the query, here is the trend"* is evidence.
3. **Schema drift as a first-class contract, verified live** — 19/20/21/25-column sources unified into
   a frozen 16-column schema, with a CI-enforced contract test that fails **loudly and by name** when
   an upstream column appears.

---

## 3. Dataset + access

### 3.1 The dataset — NYC TLC Trip Record Data (yellow + green + FHVHV)

**Ungated. No account, no DUA, no API key, no login.** NYC government open public data served from a
CloudFront asset host. **This is the only dataset in the repo.** There is no second dataset and no
synthetic substitute for any published number.

```
Trip data — hardcode this pattern. Do NOT scrape nyc.gov (it 403s non-browser UAs):
  https://d37ci6vzurychx.cloudfront.net/trip-data/{service}_tripdata_{YYYY}-{MM}.parquet
    service ∈ {yellow, green, fhvhv}        MM is ZERO-PADDED

Zone dimension (265 rows, the one legitimately committed dataset):
  https://d37ci6vzurychx.cloudfront.net/misc/taxi_zone_lookup.csv        12,331 B   [SPEC-MEASURED]

Zone geometry (optional, Slice 8 map only):
  https://d37ci6vzurychx.cloudfront.net/misc/taxi_zones.zip           1,022,574 B   [SPEC-MEASURED]

Landing page — for citation only, never for scraping:
  https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page
```

**Measured facts** — all `[SPEC-MEASURED 2026-07-24/25]` on this machine, all re-derivable by you:

| Fact | Value |
|---|---|
| Feed currency | through **2026-05** (≈ 2-month publication lag); `HEAD yellow_tripdata_2026-05.parquet` → 200, 69,699,174 B |
| yellow 2025 full year | **48,722,602 rows** in 1.5 s (12 remote files, Parquet footer only) |
| yellow 2023-01 → 2026-05 (41 files) | **147,201,830 rows** in 11.0 s *(planning input from spec research; not measured in this repository)* |
| **fhvhv 2025 full year** | **243,589,684 rows** in 11.0 s (12 files, `threads=1`) |
| **green 2025 full year** | **591,375 rows** in 5.0 s |
| fhvhv single month (2025-06) | **19,868,009 rows**, 490,819,474 B (468 MiB) |
| yellow single month (2026-05) | 4,090,836 rows, 66.5 MiB |
| Peak RSS, 12-file remote GROUP BY | **0.61 GB** (process peak 221 MB; planning input from spec research, not measured in this repository) |
| **All services, 2025** | **292,903,661 rows** (sum of the three above) |

### 3.2 Schema drift — verified live, and it is the project's raw material

```
yellow 2026-05 → 20 cols   [..., congestion_surcharge, Airport_fee, cbd_congestion_fee]
yellow 2023-06 → 19 cols   [..., congestion_surcharge, Airport_fee]      # NO cbd_congestion_fee
green  2025-06 → 21 cols   [VendorID, lpep_pickup_datetime, lpep_dropoff_datetime, ...,
                            ehail_fee, ..., trip_type, congestion_surcharge, cbd_congestion_fee]
fhvhv  2025-06 → 25 cols   [hvfhs_license_num, dispatching_base_num, originating_base_num,
                            request_datetime, on_scene_datetime, pickup_datetime, dropoff_datetime,
                            PULocationID, DOLocationID, trip_miles, trip_time, base_passenger_fare,
                            tolls, bcf, sales_tax, congestion_surcharge, airport_fee, tips,
                            driver_pay, shared_request_flag, shared_match_flag, access_a_ride_flag,
                            wav_request_flag, wav_match_flag, cbd_congestion_fee]
```

Three drift axes the conform layer must handle **explicitly and by name**:

1. **Column added over time.** `cbd_congestion_fee` exists in 2025+ only (the CBD congestion charge
   took effect 2025-01-05). `union_by_name=true` is **MANDATORY** on any read spanning 2024↔2025.
2. **Case drift.** yellow/green use `Airport_fee`; fhvhv uses `airport_fee`.
3. **Cross-service naming and semantics.** `tpep_*` / `lpep_*` / bare `pickup_datetime`;
   `trip_distance` vs `trip_miles`; `total_amount` vs `base_passenger_fare`; `tip_amount` vs `tips`.
   fhvhv has **no** `passenger_count` and **no** `payment_type`, and uniquely has `driver_pay`.

### 3.3 Access strategy — REMOTE QUERY FIRST, cache on first touch, NEVER bulk download

`lakehouse/session.py` is the **only** place these PRAGMAs are set (AC-4 / conflict C2):

```python
# lakehouse/session.py
import duckdb

con = duckdb.connect("data/lake/nyc.duckdb")
con.execute("INSTALL httpfs; LOAD httpfs;")
con.execute("SET memory_limit='16GB';")               # DuckDB SPILLS past this; it does not OOM
con.execute("SET temp_directory='data/.duckdb_tmp';") # gitignored
con.execute("SET threads=2;")                         # remote: 1–2 ONLY. local: 8–10.
con.execute("SET http_retries=8; SET http_retry_wait_ms=3000; SET http_retry_backoff=2;")
con.execute("SET preserve_insertion_order=false;")    # large-COPY memory saver
```

```python
# ingestion/urls.py — an explicit list, NEVER a glob
BASE = "https://d37ci6vzurychx.cloudfront.net/trip-data/"

def build_urls(service: str, months: list[tuple[int, int]]) -> list[str]:
    return [f"{BASE}{service}_tripdata_{y}-{m:02d}.parquet" for y, m in months]
```

Cache-on-first-touch — **this IS the bronze landing step**, one file per invocation:

```sql
COPY (SELECT *, '<url>' AS _source_file, now() AS _ingested_at, '<etag>' AS _source_etag
      FROM read_parquet('<url>', union_by_name=true))
TO 'data/lake/bronze/service=yellow/year=2025/month=06/part-0.parquet'
(FORMAT parquet, COMPRESSION zstd, COMPRESSION_LEVEL 3, ROW_GROUP_SIZE 1000000);
```

Write to `<path>.tmp` then `os.replace()` — atomic, so **no state is ever observed with a torn file.**

### 3.4 Licence, provenance, redistribution

NYC TLC trip records are published by the NYC Taxi & Limousine Commission, an agency of the City of
New York. Access requires no credentials, but access is not proof of redistribution rights. This
repository relies on NYC Administrative Code § 23-502 and the NYC Open Data Terms of Use as described
in `DATA_NOTICE.md`.

Policy for this repo — non-negotiable:

- The repo commits **only a 1,000-row-per-service derived sample** (3,000 rows, 98,459 bytes) with
  attribution, modifications and source URLs in `DATA_NOTICE.md` and sha256s in
  `data/sample/MANIFEST.json`.
- `data/lake/` is **fully gitignored**. No bronze/silver/gold parquet is ever committed.
- `LICENSE` carries a `NOTE ON DATA` section stating that **MIT covers the CODE ONLY** and names the
  dataset and its terms. That is already written; do not weaken it.
- `docs/adr/0002-data-provenance-and-redistribution.md` states this policy and contrasts it
  explicitly with gated data (why a permissive source does not license carelessness).

### 3.5 THREE HARD GOTCHAS — you will hit all three. Each gets an ADR.

**G1 — the CloudFront WAF penalty box.** `[SPEC-RESEARCH OBSERVATION — not measured by a recorded run
in this repository.]` After roughly **50–60 rapid range/HEAD requests**, *every* request to
`d37ci6vzurychx.cloudfront.net` returns `HTTP/2 403` with a **919-byte** CloudFront `Request blocked.`
body — **including files that succeeded seconds earlier.** Recovery takes minutes, and the second
penalty lasts longer than the first. A 159-file `full` backfill *will* trip it. Mandatory mitigations,
all of them:

- `SET threads=1` for remote scans (each thread opens its own connection stream — threads are the
  rate-limit dial, not just the CPU dial),
- the `http_retries` PRAGMAs above,
- a **≥ 5 s inter-file sleep** in the landing loop (`HTTP_SLEEP_S`),
- a `--max-files-per-run` cap (`MAX_FILES_PER_RUN`),
- a manifest that makes the whole thing resumable, so a 403 costs **one file, not the run**,
- `retry.py` classifies the 919-byte WAF body as `RETRY_LATER`, **not** `FATAL`,
- **CI must NEVER hit the remote host.** CI runs against `data/sample/`. This is AC-1.

**Plan the `full` backfill as a multi-session job** — 3–4 evening runs of ~40 files each — **not one
overnight command.**

**G2 — brace/wildcard globs do NOT work over HTTPS.** `yellow_tripdata_2026-0{1,2,3}.parquet` throws
`HTTP 0 Internal Server Error`. CloudFront exposes no LIST operation, so DuckDB cannot glob it. Always
pass a Python-generated explicit list. `tests/ingestion/test_urls.py` asserts no `{`, `*`, or `?` ever
reaches a URL.

**G3 — the data is genuinely, verifiably corrupt, and that is the point.** `[SPEC-MEASURED]` Grouping
the 2025 monthly files by `date_trunc('month', tpep_pickup_datetime)` returns groups dated
**2007-12, 2008-12, and 2009-01**. Also present: negative `total_amount`, `trip_distance = 0` with a
nonzero fare, null `passenger_count`, and dropoff-before-pickup. **Do not silently filter these.
Measure them, publish the rates, and gate on them.**

### 3.6 Scope tiers — `--scope`, defined in `cfg/scope_*.yaml`

| Scope | Window | Files | Expected rows | Est. lake size | Use |
|---|---|---|---|---|---|
| `ci` | committed `data/sample/` | 3 | 3,000 | 98,459 bytes | GitHub Actions, fully offline |
| `smoke` | 2025-06 × 3 services | 3 | ~24.5 M | ~1.2 GB | local dev loop |
| `dev` | 2025-01 → 2025-12 × 3 services | 36 | **292,903,661** `[SPEC-MEASURED]` | ~10 GB | the cross-check row in every table |
| `full` | 2022-01 → 2026-05 × 3 services | **159** | **~1.0–1.1 B `[TARGET — MUST BE MEASURED]`** | ~40–45 GB *(planning estimate, not measured in this repository)* | the published headline |

**HEADLINE-NUMBER RULE (non-negotiable).** The README says the number `make count` printed and nothing
else. `make count` writes `reports/scale.json` — per-service, per-month row counts, the total, the
etag set, the git SHA, and a timestamp — and `06_report.py` renders the README table *from that file*.
There is no hand-typed row count anywhere in the repo. Widening the window to 2021 to reach 1e9 is
permitted; **rounding is not.**

---

## 4. Target layout

Template B (Data/Analytics Platform) from `../REFERENCE-STYLE-GUIDE.md`, house-style adapted.

**DEFINING RULE:** `ingestion/` never imports `lakehouse/` marts; `dashboard/` never imports
`ingestion/` or `lakehouse/` internals. **The lake on disk is the only contract between the write path
and the read path.** Enforced by `tests/test_architecture.py`, not by convention.

```bash
nyc-mobility-lakehouse/
├── README.md                           # Business questions BEFORE technology. 6 results tables. §7.
├── LICENSE                             # MIT + NOTE ON DATA (code ≠ dataset)
├── DATA_NOTICE.md                      # exact committed data, terms basis, provenance, modifications
├── CHANGELOG.md                        # one entry per slice tag
├── Makefile                            # setup|bootstrap|count|ingest|silver|dq|marts|bench|report|figures|test|all|lake-size
├── pyproject.toml                      # requires-python=">=3.12,<3.13"; groups: dev|dash|orchestration
├── uv.lock                             # committed exact resolution; `uv lock --check` gated in CI
├── Dockerfile                          # multi-stage python:3.12-slim → uv sync --frozen → non-root USER
│                                       #   → HEALTHCHECK. Header WARNS: benchmarks are NOT run here (ADR-0007)
├── docker-compose.yml                  # pinned tags, named volumes, healthchecks, depends_on: service_healthy
│                                       #   services: lakehouse (CLI/jobs) | dagster | dashboard
├── docker-compose.override.yml         # local dev bind mounts
├── entrypoint.sh                       # set -e, BOUNDED wait-for-lake, per-stage banner, exec "$@"
│                                       #   ── 11 visible non-pipeline root files. See ADR-0009 (conflict C1).
├── .python-version                     # 3.12
├── .gitignore                          # data/lake/ data/.duckdb_tmp/ reports/benchmarks/raw/ target/
│                                       #   logs/ .dagster_home/ .claude/ *.duckdb *.duckdb.wal *.parquet
├── .dockerignore                       # excludes data/, reports/, .venv  [a reference repo bakes 43 MB into its image]
├── .env.example                        # committed template, ZERO credentials. Real .env gitignored.
│                                       #   LAKE_PATH SCOPE DUCKDB_MEMORY_LIMIT DUCKDB_THREADS REMOTE_THREADS
│                                       #   HTTP_SLEEP_S MAX_FILES_PER_RUN DAGSTER_HOME + the §A1 ports
├── .pre-commit-config.yaml             # ruff, ruff-format, mypy, detect-secrets, sqlfluff (dbt dialect)
│
├── .github/workflows/
│   ├── ci.yml                          # ruff → format --check → mypy --strict → pytest+cov → sample smoke
│   │                                   #   → dbt build --target ci → docker build. NEVER touches CloudFront.
│   ├── docs-drift.yml                  # re-renders README tree + Tables 1-6 from reports/*.json; fails on diff
│   └── verify.yml                      # runs scripts/verify_fresh_clone.sh  (A4.4)
│
├── cfg/                                # ALL configuration, no code. Split by RATE OF CHANGE.
│   ├── scope_ci.yaml                   #   data/sample/, no network
│   ├── scope_smoke.yaml                #   2025-06 × 3 services              (3 files, ~24.5M rows)
│   ├── scope_dev.yaml                  #   2025-01..2025-12 × 3             (36 files, 292,903,661 [SPEC-MEASURED])
│   ├── scope_full.yaml                 #   2022-01..2026-05 × 3             (159 files, MEASURE IT)
│   ├── sources.yaml                    #   per service: url template, timestamp cols, fee cols, min valid date
│   ├── dq_rules.yaml                   #   14 rules: id, expr, severity(error|warn), services, threshold
│   ├── bench.yaml                      #   queries, backends, repeats(7), warmups(2), cold mode, thread grid
│   └── schema.py                       #   Pydantic models validating every file above. A typo fails at LOAD,
│                                       #   not 40 minutes into a 159-file backfill. (0/7 reference repos do this.)
│
├── ingestion/                          # ══ WRITE PATH ══ Owns the network. Knows NOTHING of marts or dbt.
│   ├── config.py                       #   pydantic-settings; the ONLY module calling os.getenv
│   ├── urls.py                         #   build_urls(service, months) -> list[str]. Explicit, NEVER a glob (G2)
│   ├── probe.py                        #   HEAD each url -> (status, content_length, etag, last_modified)
│   ├── manifest.py                     #   THE incrementality core. meta._ingest_manifest:
│   │                                   #   (service, year, month, url, etag, content_length, state, rows_landed,
│   │                                   #    bytes_written, attempts, first_seen_at, landed_at, error, run_id)
│   │                                   #   DISCOVERED→CLAIMED→LANDED→VERIFIED | FAILED | SKIPPED_UNCHANGED
│   │                                   #   Skip iff state is terminal AND partition parquet exists; etag change
│   │                                   #   or a missing parquet ⇒ re-land that partition.
│   ├── landing.py                      #   land_partition(): remote read_parquet → COPY TO bronze hive path.
│   │                                   #   .tmp + atomic os.replace. Enforces HTTP_SLEEP_S and MAX_FILES_PER_RUN.
│   ├── retry.py                        #   bounded exponential backoff; classifies the 919-byte CloudFront 403
│   │                                   #   WAF body as RETRY_LATER, not FATAL (G1)
│   └── zones.py                        #   taxi_zone_lookup.csv + taxi_zones.zip → seeds/, checksum-asserted
│
├── lakehouse/                          # ══ STORAGE + ENGINE ══ Never touches the network.
│   ├── session.py                      #   THE single place DuckDB PRAGMAs are set. Context manager. (C2)
│   ├── connection.py                   #   LakeConnection ABC → DuckDBLake. Pure I/O, zero business logic.
│   ├── layout.py                       #   Hive path algebra, pathlib only: {layer}/service=X/year=YYYY/month=MM/
│   ├── bronze.py                       #   MEDALLION L1 — byte-faithful landing + lineage cols. NO cleaning, ever.
│   ├── silver.py                       #   MEDALLION L2 — MUST read bronze parquet, never re-fetch remote.
│   │                                   #   [a reference repo re-reads its CSV here, making raw a dead end.]
│   └── conform/                        #   The schema-drift contract. Pure expression builders, zero I/O.
│       ├── unified.py                  #   UNIFIED_TRIP_SCHEMA — frozen 16-col spine:
│       │                               #   service, trip_id, pickup_ts, dropoff_ts, pu_location_id,
│       │                               #   do_location_id, trip_miles, trip_seconds, base_fare, tips, tolls,
│       │                               #   surcharges, cbd_congestion_fee, total_amount,
│       │                               #   driver_pay (null unless fhvhv), passenger_count (null for fhvhv)
│       ├── yellow.py                   #   tpep_* → pickup_ts/dropoff_ts; Airport_fee; cbd absent pre-2025
│       ├── green.py                    #   lpep_*; ehail_fee + trip_type dropped WITH a comment saying why
│       └── fhvhv.py                    #   pickup_datetime; trip_miles; base_passenger_fare;
│                                       #   airport_fee (lowercase!); driver_pay; no passenger_count/payment_type
│
├── dq/                                 # ══ DATA QUALITY ══ The differentiator. Rules PURE; engine does I/O.
│   ├── rules.py                        #   14 named builders returning SQL predicates. No I/O ⇒ unit-testable
│   │                                   #   against a 50-row fixture. This is the file that justifies the repo.
│   ├── severity.py                     #   ERROR (fails the build) vs WARN (recorded, trended). Thresholds in cfg.
│   ├── engine.py                       #   rule × service × partition → gold.fct_data_quality
│   │                                   #   (rule_id, service, year, month, rows_checked, rows_failed, fail_rate,
│   │                                   #    severity, run_id, git_sha, evaluated_at) — a FACT TABLE, not a log.
│   └── report.py                       #   fct_data_quality → reports/DATA-QUALITY.md + trend figures
│
├── dbt/                                # ══ MARTS ══ dbt-duckdb 1.10.1 on dbt-core 1.11.12 (ADR-0006)
│   ├── dbt_project.yml
│   ├── profiles.yml                    #   duckdb profile, path from env; targets: ci | dev | full
│   ├── packages.yml                    #   dbt_utils only. Pinned.
│   ├── seeds/taxi_zones.csv            #   265 zones, committed (12 KB)
│   ├── models/
│   │   ├── sources.yml                 #   external silver parquet as sources + freshness + column tests
│   │   ├── staging/     stg_trips.sql (DQ-ERROR rows QUARANTINED, not deleted) · stg_zones.sql
│   │   ├── intermediate/ int_trips_enriched.sql (borough, service_zone, is_cbd_entry, is_airport,
│   │   │                 hour_of_week) · int_trip_economics.sql (fare/mile, fare/min, tip_rate, pay share)
│   │   └── marts/
│   │       ├── dim_zone.sql  dim_date.sql
│   │       ├── fct_trip.sql                        #   grain: one row per trip. INCREMENTAL, month-partitioned.
│   │       ├── mart_zone_hour_demand.sql           #   Q: where and when is demand?
│   │       ├── mart_od_matrix.sql                  #   Q: origin→destination flows by hour bucket
│   │       ├── mart_congestion_pricing_impact.sql  #   Q: CBD charge from 2025-01-05. THE headline mart.
│   │       ├── mart_service_mix.sql                #   Q: yellow vs green vs fhvhv share over 53 months
│   │       ├── mart_driver_economics.sql           #   Q: fhvhv driver_pay share of passenger fare
│   │       └── schema.yml                          #   every model: description + tests (not_null,
│   │                                               #   accepted_values, relationships, dbt_utils.expression_is_true)
│   ├── macros/  hive_external.sql · assert_row_count_stable.sql
│   └── tests/                          #   singular: fare reconciliation · cbd fee date boundary
│
├── orchestration/                      # ══ DAGSTER ══ A THIN WRAPPER over the same functions the CLI calls.
│   ├── definitions.py                  #   If this package is DELETED, `make all` still works. Test-enforced.
│   ├── partitions.py                   #   MonthlyPartitionsDefinition(start="2022-01-01")
│   │                                   #   × StaticPartitionsDefinition([yellow,green,fhvhv]) → MultiPartitions
│   ├── assets_ingest.py                #   @asset bronze_partition / silver_partition
│   ├── assets_dq.py                    #   @asset_check per DQ rule ⇒ failures visible in the UI
│   ├── assets_dbt.py                   #   @dbt_assets from the dbt manifest ⇒ marts DAG auto-derived
│   ├── sensors.py                      #   monthly: HEAD for new months, materialize only new/changed etags
│   └── resources.py                    #   DuckDBResource, DbtCliResource, IngestionConfigResource
│
├── bench/                              # ══ BENCHMARK ══ Produces README Tables 2 & 3. Zero hand numbers.
│   ├── queries/                        #   Q1..Q8, one .sql each, {{backend_ref}} templated so ALL backends run
│   │   ├── q1_full_scan_agg.sql        #     count + sum(total_amount) over the whole scope
│   │   ├── q2_partition_point.sql      #     single service+month
│   │   ├── q3_high_card_groupby.sql    #     PULocationID × hour_of_week (265 × 168)
│   │   ├── q4_topn_sort.sql            #     top-50 zones by revenue
│   │   ├── q5_zone_join.sql            #     join dim_zone, group by borough
│   │   ├── q6_window.sql               #     7-day trailing avg per zone
│   │   ├── q7_od_selfjoin.sql          #     OD matrix for one borough pair
│   │   └── q8_needle.sql               #     highly selective predicate over the configured scope
│   ├── backends.py                     #   remote_httpfs | local_parquet_hive | local_parquet_flat | duckdb_native
│   ├── harness.py                      #   2 warmups + 7 repeats; cold(fresh process) & warm; captures wall_ms,
│   │                                   #   bytes_read (EXPLAIN ANALYZE), peak RSS (getrusage), rows_out.
│   │                                   #   Appends JSONL to reports/benchmarks/raw/. NEVER overwrites.
│   ├── ablations.py                    #   A1 pruning | A2 zstd/snappy/none | A3 row-group 122880/1M/10M
│   │                                   #   | A4 sorted-vs-unsorted | A5 projection 3-vs-all | A6 threads 1/2/4/8/10
│   ├── stats.py                        #   p50/p95, bootstrap 95% CI on the delta, verdict WIN|NULL|REGRESSION
│   └── profile.py                      #   DuckDB profiling JSON → bytes-read / rows-scanned extraction
│
├── dashboard/                          # ══ READ PATH ══ gold marts ONLY, read-only connection. Port 3260.
│   ├── app.py                          #   NEVER imports ingestion/, lakehouse/, or dq/. Grep-enforced by a test.
│   └── components/ congestion.py · service_mix.py · driver_economics.py   # 3 tabs = the 3 business questions
│
├── sql/
│   ├── ddl/ 001_create_schemas.sql (meta|bronze|silver|gold) · 002_create_meta_tables.sql
│   └── queries/                        #   every named analytical query defined EXACTLY ONCE, loaded by name
│                                       #   [a reference repo copy-pastes one score formula into 4 dashboard tabs]
│
├── data/
│   ├── README.md                       #   data dictionary (column|dtype|units|nullable|service|source),
│   │                                   #   provenance URLs, TLC terms, measured counts, checksums,
│   │                                   #   the 3 drift axes, the measured dirtiness rates
│   ├── sample/                         #   COMMITTED, 98,459 bytes. CI + quickstart run against these.
│   │   ├── yellow_sample.parquet       #     1,000 rows from 2025-06, INCLUDING ≥5 deliberately preserved
│   │   ├── green_sample.parquet        #     dirty rows (out-of-month ts, negative total, zero-distance
│   │   ├── fhvhv_sample.parquet        #     nonzero-fare) so the DQ tests have something real to catch
│   │   └── MANIFEST.json               #     sha256 + source url + extraction query per file
│   ├── lake/                           #   GITIGNORED. bronze/ silver/ gold/ nyc.duckdb
│   └── .duckdb_tmp/                    #   GITIGNORED. DuckDB spill directory.
│
├── scripts/
│   ├── make_sample.py                  #   regenerates data/sample/ from remote (documented, rarely run)
│   ├── verify_urls.py                  #   HEADs the scope; availability + sizes + etag drift. Run before backfill.
│   ├── render_readme_tree.py           #   emits the README tree; docs-drift.yml fails on diff
│   ├── check_numbers.py                #   README grouped-digit numbers ⊆ comma-rendered scale.json ints (C3)
│   ├── capture_screenshots.py          #   Playwright → docs/images/. Seeded demo data only. (A2)
│   └── verify_fresh_clone.sh           #   the A4 harness. Committed, executable, called by CI.
│
├── 00_bootstrap.py                     # Numbered stages as THIN CLI SHIMS (~15 lines) over the packages.
├── 01_ingest_bronze.py                 #   `ls` at root IS the architecture diagram. Each: def main(...) with
├── 02_build_silver.py                  #   argparse confined to the __main__ guard ⇒ importable + testable.
├── 03_data_quality.py                  #   Uniform flags: --scope --services --months --dry-run --force
├── 04_build_marts.py                   #   thin wrapper over `dbt build`
├── 05_benchmark.py                     #   --backends --queries --ablations --repeats
├── 06_report.py                        #   reports/*.json(l) → README tables + RESULTS.md + DATA-QUALITY.md
│                                       #   THE ONLY WRITER of published numbers. Nothing is hand-typed.
│
├── tests/                              # Mirrors source 1:1. [0/7 reference repos have any test at all.]
│   ├── conftest.py                     #   tiny fixture lake built from data/sample/ in a tmp dir
│   │                                   #   + autouse socket guard: any non-localhost connect FAILS the test
│   ├── ingestion/ test_urls.py · test_manifest.py · test_retry.py
│   ├── lakehouse/ test_layout.py · test_session.py
│   │   ├── test_conform.py             #   ★ CONTRACT: each service conforms to UNIFIED_TRIP_SCHEMA exactly
│   │   ├── test_schema_drift.py        #   ★ 2024-shaped and 2025-shaped inputs both conform
│   │   └── test_idempotency.py         #   ★ land once + TWO re-runs ⇒ both write zero; missing file re-lands
│   ├── dq/ test_rules.py (all 14 vs a hand-labelled 50-row fixture) · test_engine.py (severity gating)
│   ├── dbt/test_marts.py               #   ★ PARITY: mart output == an independent Polars computation
│   ├── bench/test_stats.py             #   p50/p95 + bootstrap CI vs a known reference
│   ├── test_architecture.py            #   ★ ast import-graph: dashboard ⊥ {ingestion,lakehouse,dq};
│   │                                   #   ingestion ⊥ {dbt,dashboard,orchestration}; deleting orchestration/ is safe;
│   │                                   #   no pl.read_parquet on a lake path (Polars is the OOM hazard, not DuckDB)
│   ├── test_config.py                  #   every cfg/*.yaml validates against cfg/schema.py
│   └── test_smoke.py                   #   ★ full pipeline on data/sample/ in < 90 s — the test CI actually runs
│
├── reports/
│   ├── RESULTS.md                      #   THE deliverable. Tables 1-6 + why + a `What did NOT work` section.
│   ├── DATA-QUALITY.md                 #   the 14-rule scorecard + 53-month trend
│   ├── scale.json                      #   MEASURED rows per service/month + total + etag set + git SHA.
│   │                                   #   SOURCE OF THE HEADLINE. Nothing else may claim a row count.
│   ├── benchmarks/ raw/*.jsonl (GITIGNORED, every trial) · summary.json (COMMITTED, p50/p95/CI)
│   └── figures/                        #   regenerated by `make figures`. NEVER hand-exported.
│
├── docs/
│   ├── AGENT-BRIEF.md                  #   ← this file (gitignore or delete before any future publish)
│   ├── PROGRESS.md                     #   the slice checklist — your resume point
│   ├── ports.example.md                #   §A1 values
│   ├── architecture.md                 #   the 6 Mermaid diagrams, inline, each with its rationale sentence
│   ├── benchmark-methodology.md         #  what "cold" means, repeats, CI method, what is NOT controlled
│   ├── images/                         #   README screenshots, from scripts/capture_screenshots.py only
│   ├── diagrams/                       #   *.mmd sources + exported *.svg (both committed, per style guide)
│   └── adr/
│       ├── 0001-duckdb-remote-parquet-over-bulk-download.md
│       ├── 0002-data-provenance-and-redistribution.md      # contrasts with gated medical data
│       ├── 0003-cloudfront-waf-rate-limit-mitigation.md    # the measured 403 penalty box
│       ├── 0004-medallion-boundaries-and-unified-schema.md
│       ├── 0005-dagster-as-a-thin-wrapper-not-the-core.md
│       ├── 0006-dbt-core-pinned-below-1.12-for-dagster-dbt.md
│       ├── 0007-benchmarks-run-on-host-not-in-docker.md    # Docker-on-Mac virtiofs invalidates I/O numbers
│       ├── 0008-no-llm-component-and-why.md
│       └── 0009-root-file-budget.md                        # conflicts C1 + C2 (§0.3)
└── images/                             # README hero SVG + the benchmark chart. Nothing else.
```

---

## 5. Execution plan — vertical slices, in order

Every slice is **independently demoable** and ends with a **verification step you actually run**.
Commit after each. Tag at each slice boundary (`slice-0`, `slice-1`, …). Tick `docs/PROGRESS.md`.

Natural stopping points, each portfolio-complete on its own:
**after S4 (~40 h)** a working lakehouse with marts, a DQ scorecard, and one real finding;
**after S6 (~55 h)** the measured benchmark and the honest nulls — *this is where the project becomes
distinctive rather than merely competent, and is the recommended minimum if time runs short*;
**after S8 (~75 h)** the full deliverable.

---

### Slice 0 — Skeleton, and `make count` prints a real nine-figure number (4–6 h)

**Build:** `pyproject.toml` with the §0.4 pin set → `uv lock` → commit `uv.lock`. `.python-version`,
full `.gitignore`, `.dockerignore`, `.env.example`, `.pre-commit-config.yaml`, `Makefile`,
`cfg/schema.py` + the four `cfg/scope_*.yaml`, `ci.yml` **green on an empty test suite before any
feature code exists**. Then `ingestion/urls.py`, `ingestion/probe.py`, `lakehouse/session.py`,
`00_bootstrap.py`, `scripts/verify_urls.py`, and the `count` path.

**DEMO 1:** `make count SCOPE=dev` HEADs 36 URLs and runs one remote `count(*)`, printing
`292,903,661 rows across 36 files in N.N s, peak RSS X.XX GB` and writing `reports/scale.json`.
**DEMO 2:** `make count SCOPE=full` does the same for 159 files and writes the measured total,
whatever it is.

**VERIFY:**
```bash
uv lock --check                                    # resolution is reproducible
uv run pytest -q                                   # green (tests/test_config.py, tests/ingestion/test_urls.py)
make count SCOPE=dev
python -c "import json; d=json.load(open('reports/scale.json')); print(d['total_rows'])"
# must equal 292903661 exactly. If it does not, DO NOT adjust the expectation — investigate.
# Upstream restatement is a real possibility (risks[9]); if the etag set moved, say so in the commit.
```
This slice establishes the headline-number-comes-from-a-file discipline on day one, and it is already
screenshot-worthy. **Respect G1 while doing it:** `make count SCOPE=full` HEADs 159 URLs — that is
already near the WAF threshold. Space the two demos apart.

---

### Slice 1 — Bronze landing: manifest-driven, resumable, idempotent (8–10 h)

**Build:** `sql/ddl/*`, `meta._ingest_manifest` and the `DISCOVERED→CLAIMED→LANDED→VERIFIED` state
machine (plus `FAILED`, `SKIPPED_UNCHANGED`); `landing.py` writing `.tmp` + atomic `os.replace` into
hive paths; `retry.py` classifying the 919-byte CloudFront 403 as `RETRY_LATER`; `HTTP_SLEEP_S` and
`MAX_FILES_PER_RUN` enforcement; `01_ingest_bronze.py --scope --services --months --dry-run --force`.

**DEMO:** `make ingest SCOPE=smoke`; **Ctrl-C it mid-file**; re-run — it resumes exactly where it
stopped and leaves **no partial parquet on disk**. Then run it twice more: both consecutive
no-change runs write **zero** new rows (`VERIFIED → SKIPPED_UNCHANGED` and
`SKIPPED_UNCHANGED → SKIPPED_UNCHANGED`). A skip requires both a terminal manifest state and a
present partition parquet; deleting the parquet forces a re-land. Show
`SELECT state, count(*) FROM meta._ingest_manifest GROUP BY 1`.

**VERIFY:**
```bash
make ingest SCOPE=smoke            # then Ctrl-C during file 2
find data/lake/bronze -name '*.tmp' | wc -l     # MUST be 0
make ingest SCOPE=smoke            # resumes; completes
make ingest SCOPE=smoke            # first no-change re-run: writes 0
make ingest SCOPE=smoke            # second consecutive no-change re-run: writes 0
# assert from per-run summaries: rows written == 0 on BOTH re-runs
uv run pytest -q tests/ingestion tests/lakehouse/test_idempotency.py
```
The ★ idempotency test lands **here**, not later. This is the single most convincing behaviour in the
repo for a data-engineering reviewer — one reference repo's bare `INSERT` silently doubles every
metric on rerun.

---

### Slice 2 — Silver: the unified schema contract across three drifting services (6–8 h)

**Build:** `conform/unified.py` freezing `UNIFIED_TRIP_SCHEMA` (16 columns, exact order and dtypes);
`yellow.py` / `green.py` / `fhvhv.py` mapping each source onto it and handling every drift axis in
§3.2 by name; `02_build_silver.py` reading **bronze parquet only** — never re-fetching remote.

**DEMO:** `make silver SCOPE=smoke`, then one query that `UNION ALL`s all three services and returns a
single coherent result set; plus a 2024-month and a 2025-month conforming to the identical 16 columns.

**VERIFY:**
```bash
uv run pytest -q tests/lakehouse/test_conform.py tests/lakehouse/test_schema_drift.py
# then prove the loud-failure property: inject a fake column into a fixture and confirm the
# conform layer raises a NAMED error rather than silently dropping it (AC-6).
grep -rn "read_parquet('https" lakehouse/ || echo "OK: silver never touches the network"
```

---

### Slice 3 — Data-quality fact table + published scorecard (8–10 h)

**Build:** all **14** rules in `dq/rules.py` as **pure predicates** (no I/O); `dq/severity.py`;
`dq/engine.py` writing `gold.fct_data_quality` per rule × service × partition; ERROR severities fail
the build, WARN severities are recorded and trended; `03_data_quality.py`; `dq/report.py` →
`reports/DATA-QUALITY.md`.

The spec names six rules explicitly; the remaining eight are **proposed by this brief** and marked as
such. Freeze all 14 IDs and thresholds **before** the first `full` run — `risks[8]` is that thresholds
get quietly loosened until the data looks clean, and the defence is that any later threshold change
must be its own commit with a rationale in the message.

| # | `rule_id` | Severity | Services | Predicate sketch | Origin |
|---|---|---|---|---|---|
| 1 | `pickup_ts_in_file_month` | ERROR | all | `date_trunc('month', pickup_ts) = make_date(year, month, 1)` | **spec-mandated — the headline finding (2007-12/2008-12/2009-01)** |
| 2 | `dropoff_after_pickup` | ERROR | all | `dropoff_ts > pickup_ts` | spec-mandated |
| 3 | `total_amount_non_negative` | WARN | yellow, green | `total_amount >= 0` | spec-mandated |
| 4 | `distance_positive_when_fare_positive` | WARN | all | `NOT (trip_miles = 0 AND total_amount > 0)` | spec-mandated |
| 5 | `fare_components_reconcile` | WARN | yellow, green | `abs(base_fare+tips+tolls+surcharges+cbd_congestion_fee - total_amount) <= 0.02` | spec-mandated |
| 6 | `passenger_count_not_null` | WARN | yellow, green | `passenger_count IS NOT NULL` | spec-mandated |
| 7 | `pu_location_id_in_zone_dim` | ERROR | all | `pu_location_id BETWEEN 1 AND 265` | brief-proposed |
| 8 | `do_location_id_in_zone_dim` | ERROR | all | `do_location_id BETWEEN 1 AND 265` | brief-proposed |
| 9 | `trip_duration_within_bounds` | WARN | all | `trip_seconds BETWEEN 1 AND 86400` | brief-proposed |
| 10 | `trip_miles_within_bounds` | WARN | all | `trip_miles < 500` | brief-proposed |
| 11 | `cbd_fee_only_after_effective_date` | ERROR | all | `cbd_congestion_fee IS NULL OR cbd_congestion_fee = 0 OR pickup_ts >= '2025-01-05'` | brief-proposed |
| 12 | `service_value_in_enum` | ERROR | all | `service IN ('yellow','green','fhvhv')` | brief-proposed |
| 13 | `trip_id_unique_within_partition` | ERROR | all | `count(*) = count(DISTINCT trip_id)` | brief-proposed |
| 14 | `null_by_construction_contract` | ERROR | all | `driver_pay IS NULL` for yellow/green; `passenger_count IS NULL` for fhvhv | brief-proposed |

**DEMO:** the scorecard shows a real, measured, **nonzero** fail rate for `pickup_ts_in_file_month` —
proving the 2025 files really do contain trips timestamped 2007-12 / 2008-12 / 2009-01 — plus real
rates for negative totals, zero-distance-nonzero-fare, and fare reconciliation.

**VERIFY:**
```bash
uv run pytest -q tests/dq                          # 14 predicates vs a hand-labelled 50-row fixture
make dq SCOPE=dev
# assert the accounting invariant — nothing is ever silently dropped (AC-8):
#   count(fct_trip) + count(quarantine_trip) == count(silver)
# assert fail_rate for pickup_ts_in_file_month > 0 at SCOPE=dev, printed to 4 decimal places
```
**This slice is independently portfolio-worthy even if the project stops here** — the artifact is
published evidence about a government dataset that nobody else has measured. Report fail rates to
**4 decimal places**; several real rates are ~0.001–0.01 % and rounding to `0.00%` destroys the
finding.

---

### Slice 4 — dbt marts + the first real business answer (10–12 h)

**Build:** dbt project on dbt-core 1.11.12 / dbt-duckdb 1.10.1; staging → intermediate → marts;
`fct_trip` **incremental** with a monthly partition predicate and a deterministic surrogate
`unique_key`; `dim_zone` from the committed 265-row seed; the five marts; `schema.yml` tests on every
model; `04_build_marts.py`.

**DEMO:** `make marts SCOPE=dev && dbt test` all green, then answer business question #1 out loud —
the pre/post 2025-01-05 CBD-congestion-charge table (trip volume, average fare, fee incidence for
trips entering Manhattan below 60th St) — **immediately followed by the written statement that this is
descriptive, not causal, and why.**

**VERIFY:**
```bash
uv run pytest -q tests/dbt/test_marts.py     # ★ parity: mart == independent Polars computation on the sample
cd dbt && uv run dbt build --target dev && uv run dbt test --target dev
# then re-run `make marts SCOPE=dev` and assert fct_trip row count is UNCHANGED (incremental idempotency)
```
**The causality guard is part of this slice, not a later polish step.** There is no control group, no
seasonality adjustment, and 2025 also carries post-pandemic recovery, weather, and fare-schedule
changes. Publish the descriptive delta with a caveat on **every row** of Table 6 and state in
`reports/RESULTS.md` that a credible causal estimate would need a comparison area or synthetic control
this dataset alone cannot supply. *"The data cannot support a causal claim, here is why"* is the
correct and impressive answer. AC-11 greps for it.

---

### Slice 5 — Benchmark harness: three published backends × ten queries (8–10 h)

**Build:** `bench/harness.py` — 2 warmups + **7** repeats, `cold` (fresh process) and `warm` modes,
capturing `wall_ms`, `bytes_read` from `EXPLAIN ANALYZE` / DuckDB profiling output, peak RSS from
`resource.getrusage(RUSAGE_SELF).ru_maxrss`, and `rows_out`; **append-only** JSONL into
`reports/benchmarks/raw/`; `bench/stats.py` with p50/p95 + bootstrap 95 % CI; `bench/backends.py`;
the ten `bench/queries/*.sql`; `05_benchmark.py`; `docs/benchmark-methodology.md`.

`05_benchmark.py` **detects `/.dockerenv`**, prints a loud warning banner, and tags output
`environment=container` so containerized trials can never be aggregated into the published summary
(ADR-0007 — Docker Desktop for Mac routes bind-mount I/O through a virtualization layer whose
throughput is a fraction of host-native; benchmarking there would produce numbers that are both bad
and unreproducible on Linux).

**DEMO:** README Table 2 populated end-to-end — hive-partitioned local vs flat local vs DuckDB
native, with a real bytes-read column. `remote_httpfs` was not run in the published sweep.

**VERIFY:**
```bash
uv run pytest -q tests/bench/test_stats.py         # p50/p95 + CI vs a known reference distribution
make bench SCOPE=dev
python -c "
import json; s=json.load(open('reports/benchmarks/summary.json'))
cells=[(c['query'],c['backend'],c['mode'],c['n']) for c in s['cells']]
assert all(n>=7 for *_ ,n in cells), 'AC-9: every cell needs >=7 repeats'
assert all(c.get('bytes_read') is not None for c in s['cells']), 'AC-9: bytes_read mandatory'
print(len(cells),'cells OK')"
```
`docs/benchmark-methodology.md` must state the cold-cache semantics **verbatim** and list what is
**not** controlled (thermal state, background processes, network variance on the remote backend).
Publishing your own confounders is the cheapest credibility signal in the repo.

---

### Slice 6 — Six ablations, and the honest verdicts (6–8 h)

**Build:** `bench/ablations.py` — A1 partition pruning on/off · A2 zstd / snappy / uncompressed ·
A3 row-group 122,880 / 1M / 10M · A4 sorted-vs-unsorted within partition on `PULocationID` ·
A5 3-column vs full projection · A6 threads 1/2/4/8/10. Every row gets a verdict **derived
mechanically** from whether the bootstrap 95 % CI of the delta excludes zero. **You do not get to
choose the word.**

Run ablations at `SCOPE=dev` **only, never `full`** — A2 and A3 create additional *copies* of the
benchmark subset, and disk is the binding constraint (`risks[4]`). The harness owns cleanup in a
`finally` block.

**DEMO:** README Table 3 containing **at least one NULL verdict written up as a finding, not hidden**,
with a sentence explaining the mechanism.

**These five are genuinely at risk of returning NULL, and every one is publishable if measured
correctly (spec `risks[1]`):**
1. **sort-within-partition on `PULocationID`** may add ~0 % because min/max statistics on a 265-value
   integer column already prune effectively;
2. **zstd vs snappy** may be a wash on wall time despite a real size difference — the workload is
   I/O-bound on fast NVMe, not decode-bound;
3. **DuckDB native table vs hive Parquet** may show no meaningful gap, and *"the columnar file IS the
   database"* is the more interesting result;
4. **row-group size** may matter only for the needle query Q8 and be irrelevant for the other seven;
5. **remote httpfs may actually BEAT cold local Parquet** for narrow-projection aggregates, because
   footer + column-chunk range reads over a fast connection can outrun a cold local scan of a wider
   file.

**VERIFY:**
```bash
make bench SCOPE=dev ABLATIONS=all
python -c "
import json; s=json.load(open('reports/benchmarks/summary.json'))
v=[a['verdict'] for a in s['ablations']]
print(v)
assert 'NULL' in v, ('AC-10: zero NULL verdicts across six ablations means the protocol is probably '
                     'broken. Re-examine it, and if the result stands, the README must say so explicitly.')"
```
If every ablation genuinely wins, that outcome must be **flagged in the README as suspicious**, with a
description of the re-verification you performed. That paragraph is worth more than six green rows.

---

### Slice 7 — Dagster: partitioned incremental orchestration and real backfills (8–10 h)

**Build:** `MultiPartitionsDefinition` (Monthly × service); `@asset` wrappers calling the **same**
`ingestion` / `lakehouse` functions the CLI calls; `@dbt_assets` auto-derived from the dbt manifest via
`dagster-dbt` 0.29.15; `@asset_check` per DQ rule so failures surface in the UI; a monthly sensor that
HEADs for new months and materializes only new-or-changed etags. **Dagster webserver on port 3261**
(§A1 — `dagster dev` defaults to **3000**, which is forbidden; you must pass `-p 3261`).

**DEMO:** in the Dagster UI, backfill a single `(fhvhv, 2025-03)` partition and watch
bronze → silver → DQ checks → only the affected dbt models rebuild, with unrelated partitions
untouched. Then **delete `orchestration/` and show `make all SCOPE=smoke` still works.**

**VERIFY:**
```bash
uv run pytest -q tests/test_architecture.py        # ★ import graph + orchestration-is-optional
uv run dagster dev -p 3261 -m orchestration.definitions    # NOT the default 3000
mv orchestration /tmp/orch-parked && make all SCOPE=smoke && mv /tmp/orch-parked orchestration
```
**Documented fallback (`risks[6]`):** if the dagster/dagster-dbt/dbt-core trio ever fails to resolve,
**drop Dagster entirely** — the CLI + Makefile + manifest already provide real incrementality. The
orchestrator is deliberately a thin wrapper precisely so this costs one slice, not the project.
**Never unpin `dbt-core` to make Dagster fit.**

---

### Slice 8 — Read path, reports, diagrams, and the `full` run (8–10 h)

**Build:** Streamlit dashboard on **port 3260**, three tabs = the three business questions, reading
gold marts through a **read-only** connection and importing nothing from the write path. All six
Mermaid diagrams authored in `docs/diagrams/*.mmd` **and exported to `.svg`** (both committed). All
**nine** ADRs written. `06_report.py` rendering every README table from `reports/*.json`.
`docs-drift.yml` enforcing that the README tree and every results table match the generated artifacts.
`scripts/capture_screenshots.py` (A2) and `scripts/verify_fresh_clone.sh` (A4).

**THEN execute the `full` scope end-to-end (2022-01 → 2026-05, 159 files) and publish the measured
numbers, whatever they are.** Budget 6–10 h of wall-clock across **3–4 sessions of ~40 files each** —
`MAX_FILES_PER_RUN=40`, `HTTP_SLEEP_S=5`. Check free disk first; the Makefile refuses `full` under
60 GB free.

**DEMO:** `git clone && docker compose up --build && make all SCOPE=smoke` completes green on a fresh
machine in under 10 minutes with zero manual steps, and the README's headline row count is
**byte-identical** to `reports/scale.json`.

**VERIFY:**
```bash
make lake-size                                     # compare with the ~45 GB planning estimate, not a repository measurement
./scripts/verify_fresh_clone.sh                    # A4 — must PASS, and you fix failures, not report them
uv run python scripts/check_numbers.py             # C3 — README digits ⊆ scale.json
rm -rf reports/figures && make figures && git status --short   # AC-14: no unexpected files, all restored
grep -nE '\b(1 billion|1B|~1B)\b' README.md        # must be EMPTY unless scale.json total > 1e9
```

---

### Slice 9 — OPTIONAL, HARD-GATED: natural-language → SQL over the marts (6–8 h)

**Do NOT start this until Slices 0–8 are complete and measured.** This is the only place in the repo
where an LLM appears. If skipped, `docs/adr/0008-no-llm-component-and-why.md` stands as the answer,
and that restraint reads as seniority — the primary target role is AI/ML Engineer, which creates
pressure to bolt a model onto a data-engineering repo, and a half-finished model would dilute the
Data-Engineer signal that is this project's entire purpose (`risks[10]`).

Scope: a **30-question** hand-written eval set with gold SQL over the five marts; one LLM translating
NL → DuckDB SQL from a supplied schema card; **execution-accuracy** scoring (result-set equality, not
string match); and a deterministic keyword-template baseline as the floor.

**Mandatory reporting (Table 7):** per-model execution accuracy, p50 **and** p95 end-to-end latency in
ms (including SQL execution, not just the API call), USD per 100 questions, and total USD spent —
**token counts from the API response usage fields, not estimated.** If accuracy does not beat the
template baseline by a margin exceeding the eval set's binomial noise, **that is the published
result.** With n=30, the noise floor is wide; say so.

---

## 6. Exact commands — scaffolding and data fetch

**Guarded and idempotent. Read the guards; they exist because of measured failures.**

### 6.1 Scaffold (Slice 0). Run once, from the repo root.

```bash
#!/usr/bin/env bash
# scripts/scaffold.sh — safe to re-run; creates only what is missing.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

# ── GUARD: refuse to run on a dirty tree ──────────────────────────────────────
if [[ -n "$(git status --porcelain)" ]]; then
  echo "FAIL: working tree is dirty. Commit or stash first." >&2; exit 1
fi

# ── GUARD: Python must be 3.12.x (pins cap at <3.13; dagster-dbt caps at <3.14) ─
python3 -c 'import sys; assert sys.version_info[:2]==(3,12), f"need 3.12, have {sys.version_info[:2]}"'

# ── DIRECTORIES (idempotent) ──────────────────────────────────────────────────
mkdir -p cfg ingestion lakehouse/conform dq dbt/{models/{staging,intermediate,marts},macros,seeds,tests} \
         orchestration bench/queries dashboard/components sql/{ddl,queries} \
         data/sample scripts tests/{ingestion,lakehouse,dq,dbt,bench} \
         reports/{benchmarks/raw,figures} \
         docs/{adr,diagrams,images} images .github/workflows
for p in ingestion lakehouse lakehouse/conform dq bench dashboard orchestration \
         tests tests/ingestion tests/lakehouse tests/dq tests/dbt tests/bench; do
  [[ -f "$p/__init__.py" ]] || : > "$p/__init__.py"
done

# ── DEPENDENCIES: lock, do not install blindly. Pins verified 2026-07-25 (§0.4) ─
# uv add reads pyproject.toml, which already carries the exact pins. NEVER `uv add dbt-core`
# without a version — latest is 1.12.0 and dagster-dbt 0.29.15 requires dbt-core<1.12.
uv lock                     # writes uv.lock  — COMMIT IT
uv lock --check             # must exit 0
uv sync --frozen            # creates .venv from the lock, nothing else
uv run pre-commit install

echo "OK: scaffold complete. Next: cfg/schema.py + cfg/scope_*.yaml, then 'make count SCOPE=dev'."
```

### 6.2 Zone dimension + the committed sample — 2 requests, run ONCE

```bash
# Zones: 12,331 B [SPEC-MEASURED]. Checksum-asserted by ingestion/zones.py.
make bootstrap        # → 00_bootstrap.py: fetches taxi_zone_lookup.csv into dbt/seeds/,
                      #   asserts sha256 + byte length, creates schemas from sql/ddl/, exits.
                      #   Idempotent: skips the fetch if the local checksum already matches.

# The committed 3,000-row sample. Regenerates data/sample/ + MANIFEST.json from remote.
# THIS IS THE ONLY SCRIPT ALLOWED TO WRITE INTO data/sample/. Run it rarely, and never in CI.
uv run python scripts/make_sample.py --rows 1000 --month 2025-06 \
    --keep-dirty-rows 5      # deliberately preserve ≥5 dirty rows per service so DQ tests bite
```

### 6.3 Before any backfill — always

```bash
# HEADs the whole scope: availability, content-length, etag drift vs the manifest.
# ~159 HEADs at SCOPE=full is ALREADY NEAR THE WAF THRESHOLD (G1). Run it once, not in a loop.
uv run python scripts/verify_urls.py --scope full --sleep 5

df -h .                  # `full` needs ≥ 60 GB free; the Makefile enforces this and will refuse
make lake-size           # current per-layer footprint
```

### 6.4 The backfill — multi-session, rate-shaped, resumable

```bash
# Session 1 of ~4. Each run lands at most 40 files with a ≥5 s gap, then stops cleanly.
make ingest SCOPE=full MAX_FILES_PER_RUN=40 HTTP_SLEEP_S=5 REMOTE_THREADS=1

# Where am I?
duckdb data/lake/nyc.duckdb -c \
  "SELECT state, count(*) AS files, sum(rows_landed) AS rows FROM meta._ingest_manifest GROUP BY 1 ORDER BY 1;"

# If you see a wall of 403s: STOP. You are in the WAF penalty box. Wait — the second penalty lasts
# longer than the first. Do not retry in a tight loop; retry.py already backs off. Resume later;
# the manifest means you lose one file, not the run.

# Then, per session:
make silver SCOPE=full
make dq SCOPE=full            # ERROR-severity breaches fail here, by design
make marts SCOPE=full
make count SCOPE=full         # rewrites reports/scale.json — the ONLY source of the headline
make report                   # 06_report.py renders every table from reports/*.json
```

### 6.5 Never do this

```bash
# ❌ HTTPS brace globs throw "HTTP 0 Internal Server Error" (G2) — CloudFront has no LIST
duckdb -c "SELECT count(*) FROM read_parquet('https://.../yellow_tripdata_2026-0{1,2,3}.parquet')"

# ❌ Bulk download. There is no reason to; footer reads answered 147M rows in 11 s.
curl -O https://d37ci6vzurychx.cloudfront.net/trip-data/yellow_tripdata_2025-{01..12}.parquet

# ❌ Parallel remote reads. Threads are the rate-limit dial. This is how you get 403-banned.
make ingest SCOPE=full REMOTE_THREADS=8

# ❌ Anything network-touching in CI. CI runs SCOPE=ci against data/sample/. (AC-1)
```

---

## 7. README rewrite spec

Target ≈ 260–320 lines (this repo has six tables; the Habit-Tracker's 180–220 does not apply). Voice:
declarative, no marketing adjectives, no emoji headers. **Rule: if a sentence cannot be traced to a
file in `git ls-files` or a number in `reports/*.json`, it does not ship.**

### 7.1 Section order (exact)

| # | Section | Required content | Backed by |
|---|---|---|---|
| 1 | `# NYC Mobility Lakehouse — a medallion lakehouse on one laptop, with measured storage tradeoffs` | H1 names the DOMAIN + ARTIFACT. Never `# README`. | — |
| 2 | Badges | CI (after a green run) · coverage (real measured %) · Python 3.12 · License MIT. **No badge before the thing it claims is true.** | `.github/workflows/ci.yml`, `--cov-fail-under`, `pyproject.toml`, `LICENSE` |
| 3 | Two-sentence hook + **a number above the fold** | The measured total row count from `reports/scale.json`, rendered by `06_report.py`. Never typed. | `reports/scale.json` |
| 4 | **The three business questions, bolded, before any technology** | (1) Where and when is demand, by zone and hour? (2) What changed when the CBD congestion charge took effect 2025-01-05? (3) What share of an fhvhv passenger fare reaches the driver? | `dbt/models/marts/` |
| 5 | Spec strip | **Focus** — lakehouse engineering + storage-layout measurement · **Data** — NYC TLC yellow+green+fhvhv, N rows, 2022-01→2026-05 ([source](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page)) · **Stack** — Python 3.12 · DuckDB 1.5.5 · dbt-duckdb 1.10.1 · Dagster 1.13.15 · Streamlit · Docker · **Output** — a medallion lake + 5 marts + a 14-rule DQ fact table + a 3-backend published benchmark with CIs | — |
| 6 | `📄 **[Read the full results & analysis →](reports/RESULTS.md)**` | one line | `reports/RESULTS.md` |
| 7 | `## Key Findings` | 4 bullets, each with a hard number. **One of them MUST be something that did not work** — a NULL ablation with its CI. | `reports/benchmarks/summary.json` |
| 8 | `## Results` | **Tables 1–6 exactly as specified in §7.3.** Each with its `<sub>` footer naming commit SHA, scope, and the reproducing `make` target. | `06_report.py` |
| 9 | Hero architecture diagram | D1 inline Mermaid + the exported `docs/diagrams/system-architecture.svg`. | §7.4 |
| 10 | `## Who this is for` | 2 personas: a data-platform engineer evaluating lakehouse tradeoffs; a NYC mobility analyst who needs the marts. | — |
| 11 | `## Architecture` | D1 + D3 + 3 sentences on the write⊥read boundary + links to `docs/adr/`. | `docs/architecture.md` |
| 12 | `## Data` | Source, licence, the 3 drift axes, why only 3,000 rows are committed, link to `data/README.md`. | §3 |
| 13 | `## Quickstart` | The **exact** commands verified by `scripts/verify_fresh_clone.sh`. Real values. Ports 3260 / 3261 / 9260 / 9261. **State that nothing here needs `brew install libomp` and there is no GPU path.** | `Makefile`, `docker-compose.yml` |
| 14 | `## Pipeline` | One block per stage `00`–`06`: description → `#### Output` (exact artifact paths and columns) → `#### Usage` (a real, copy-pasteable command). | the numbered scripts |
| 15 | `## Data quality` | D4 + Table 4 + the quarantine accounting line. | `reports/DATA-QUALITY.md` |
| 16 | `## Benchmark methodology` | D5 + D6 + the cold-cache paragraph **verbatim** + a link to `docs/benchmark-methodology.md`. | that file |
| 17 | `## Configuration` | `cfg/*` table: file → what it controls. One collapsed `<details>` example. | `cfg/` |
| 18 | `## Reproducibility` | `uv.lock`; PRAGMAs set in exactly one place; `run_meta` with git SHA; JSONL metrics; **generated-not-typed tables**; the docs-drift CI gate. | `docs-drift.yml` |
| 19 | `## Testing` | Test count, coverage %, the commands, and what CI runs. **State that CI never touches the CloudFront host.** | `ci.yml` |
| 20 | `## Limitations` | Ship all six from §7.5. | — |
| 21 | `## License` | MIT + the code-vs-data distinction. | `LICENSE` |
| 22 | `## Author` | Armando Gonzalez + LinkedIn. | — |

**Never ships:** a `Live:` line (there is no hosted instance), a Deployment section, any domain name,
any aspirational metric, any badge for a check that is not green, and the string `1 billion` unless
`reports/scale.json` says the total exceeds 1,000,000,000.

### 7.2 Key-findings bullets — claim → backing artifact

| Bullet shape | Backed by |
|---|---|
| `{N} real NYC trip records ingested and queried on one laptop, peak RSS {X} GB against a 24 GB ceiling` | `reports/scale.json`, per-stage RSS in `reports/` |
| `Hive partitioning + projection pushdown cut bytes read from {A} MB to {B} MB on Q3 ({C}× faster warm p50, 95% CI [{lo}, {hi}])` | `reports/benchmarks/summary.json` |
| `{R}% of 2025 yellow rows carry a pickup timestamp outside the file's declared month — the city's 2025 files contain trips dated 2007-12, 2008-12 and 2009-01` | `gold.fct_data_quality` |
| **`Sorting within partition on PULocationID changed nothing measurable: {Δ}% ± {CI}%, verdict NULL — min/max statistics on a 265-value integer column already prune effectively`** *(or whichever ablation actually returned NULL)* | `reports/benchmarks/summary.json` |

### 7.3 Results tables — EXACT columns. Do not add, rename, or reorder.

All six are rendered by `06_report.py` from `reports/scale.json`,
`reports/benchmarks/summary.json`, and `gold.fct_data_quality`. **No number in any table is ever
hand-typed.** `docs-drift.yml` re-renders them in CI and fails on any diff. Every table carries a
`<sub>` footer naming the producing commit SHA, the scope, and the exact `make` target.

**Table 1 — Lakehouse scale & build** (the headline; above the fold)

| Layer | Files | Rows | On-disk (GB) | vs source (%) | Build wall-clock | Peak RSS (GB) | Throughput (rows/s) |
|---|---|---|---|---|---|---|---|

One row per layer — `remote source`, `bronze`, `silver`, `gold` — plus a **TOTAL** row. `Rows` for
`remote source` comes from `scale.json` and **is** the README headline. `Peak RSS` must be populated
on **every** row: the 24 GB ceiling is a stated constraint, so proving it was never approached is
itself a result. Footer shape: `SCOPE=full (2022-01→2026-05, 159 files, 3 services). Reproduce:
make count && make ingest && make silver && make marts. Commit abc1234. MacBook Pro Apple Silicon,
32 GB, host-native (not Docker — see ADR-0007).`

**Table 2 — Query latency by storage backend** (the core measurement)

| # | Query | Rows out | Backend | Cold p50 (ms) | Cold p95 (ms) | Warm p50 (ms) | Warm p95 (ms) | Bytes read (MB) | Peak RSS (GB) | Speedup vs remote (×) |
|---|---|---|---|---|---|---|---|---|---|---|

10 queries × 3 backends × 2 modes = **60 rows**, grouped by query. Published backends:
`local_parquet_hive`, `local_parquet_flat`, `duckdb_native`; `remote_httpfs` was not run in the
published sweep. **`Bytes read` is mandatory and comes
from DuckDB's profiling output, not from file sizes** — it is the column that proves partition pruning
and projection pushdown actually fired, and it is what separates this from a stopwatch. p50/p95 over
7 repeats after 2 warmups. `Speedup vs remote` = `remote warm p50 / this warm p50`; **bold it only
where the 95 % CI of the ratio excludes 1.0.** Footer, verbatim: `"Cold" = fresh Python process; the
macOS page cache is NOT purged (that requires sudo purge, which is off by default for
reproducibility). Warm = same process, post-warmup. See docs/benchmark-methodology.md.`

**Table 3 — Ablations, with mechanical verdicts**

| Ablation | Variant | Median wall (ms) | Δ vs control (ms) | Δ (%) | 95% CI of Δ | Bytes read (MB) | On-disk (GB) | **Verdict** |
|---|---|---|---|---|---|---|---|---|

Six blocks (A1…A6), control row first in each. **`Verdict` ∈ {WIN, NULL, REGRESSION}, computed
mechanically:** `NULL` **iff** the bootstrap 95 % CI of Δ contains 0; `REGRESSION` iff the CI is
entirely worse. **A `NULL` verdict is a passing outcome. A table with zero NULL rows across six
ablations is a red flag and the README must say so.**

**Table 4 — Data-quality scorecard**

| Rule ID | Description | Severity | Services | Rows checked | Rows failed | Fail rate | Worst partition | Trend (53 mo) |
|---|---|---|---|---|---|---|---|---|

14 rows, sorted by fail rate descending. **`Fail rate` to 4 decimal places** — several real rates are
~0.001–0.01 % and rounding to `0.00%` destroys the finding. `Worst partition` names a concrete
`service/year-month`. `Trend` is a sparkline regenerated by `make figures`. Below the table, an
explicit quarantine-accounting line: `N rows (X.XXXX%) failed an ERROR-severity rule and were routed
to gold.quarantine_trip rather than deleted. fct_trip row count + quarantine row count == silver row
count (asserted in tests).`

**Table 5 — Incrementality & idempotency**

| Operation | Partitions touched | Files read | Rows written | Wall-clock | Peak RSS | Row count after | Idempotent? |
|---|---|---|---|---|---|---|---|

Six rows: `full build (159 partitions)` · `+1 new month (3 partitions)` · `re-run 1, no changes
(0 partitions)` · `re-run 2, no changes (0 partitions)` · `single-partition backfill (fhvhv
2025-03)` · `etag change forces re-land (1 partition)`. **Both consecutive `re-run, no changes`
rows MUST show `Rows written = 0` and the same unchanged `Row count after`.** Together they prove
the skip from both `VERIFIED` and `SKIPPED_UNCHANGED`; one re-run proves only the former.

**Table 6 — Analytical findings**

| Question | Metric | Pre-period | Post-period | Δ | Δ (%) | Caveat |
|---|---|---|---|---|---|---|

Three blocks matching the three business questions. **The `Caveat` column is mandatory and must be
filled on every row.** For the congestion block it reads, in substance: *descriptive pre/post
difference; no control group, no seasonality adjustment; this is NOT a causal estimate.* **A causal
claim in this table is a spec violation** (AC-11).

**Table 7 — LLM eval (Slice 9 ONLY — omit the table entirely if the slice is skipped)**

| Model | Questions | Exec accuracy | vs template baseline | p50 latency (ms) | p95 latency (ms) | Input tok / q | Output tok / q | USD / 100 q | Total USD |
|---|---|---|---|---|---|---|---|---|---|

Latency is end-to-end per question **including SQL execution**. Token counts from API response usage
fields; cost = tokens × published per-token price, with the price and its retrieval date in the
footer. `Total USD` is printed so a reviewer sees the whole experiment cost under $5. **There is no
LLM anywhere else in the repo** — the README states that explicitly so a reader does not go looking
for a missing cost section.

### 7.4 Required diagrams — starter syntax (adjust only to match the code)

Six diagrams. Each authored as `docs/diagrams/*.mmd`, **exported to `.svg`** (both committed, per the
style guide), inline in the README and in `docs/architecture.md`, and each followed by **one sentence
naming the design decision it encodes.** A diagram with no rationale is decoration.
**Annotate the medallion boxes with MEASURED row counts and GB at `SCOPE=full`** — a diagram that
carries data is worth three that do not.

**D1 — `system-architecture.mmd`** (the README hero):

````markdown
```mermaid
%%{init: {'htmlLabels': false, 'fontFamily': 'arial, helvetica, sans-serif', 'flowchart': {'htmlLabels': false, 'padding': 16, 'nodeSpacing': 60, 'rankSpacing': 70, 'useMaxWidth': true}}}%%
flowchart TD
    src[("CloudFront remote<br/>Parquet<br/>d37ci6vzurychx.<br/>cloudfront.net<br/>159 files · 3 services")]

    subgraph write[" "]
        policy["write path: owns the network<br/>threads=1 ·<br/>sleep≥5s ·<br/>max-files-per-run"]
        ing["ingestion/<br/>urls · probe ·<br/>landing · retry"]
        bronze[("bronze/<br/>hive service=/<br/>year=/<br/>month=<br/>{N} rows · {X} GB")]
        silver[("silver/<br/>UNIFIED_TRIP_SCHEMA<br/>16 cols<br/>{N} rows · {X} GB")]
    end

    subgraph ctrl["control plane"]
        man[("meta._ingest_manifest<br/>etag · state ·<br/>rows_landed")]
        condition["terminal state +<br/>parquet present => skip<br/>etag change or<br/>missing parquet =><br/>re-land"]
    end

    subgraph read[" "]
        dbtx["read path: gold only, read-only conn<br/>dbt<br/>staging →<br/>intermediate →<br/>marts"]
        gold[("gold/<br/>5 marts +<br/>fct_data_quality<br/>{N} rows · {X} GB")]
        dash["dashboard/ ·<br/>Streamlit :3260"]
        rep["reports/ ·<br/>RESULTS.md ·<br/>summary.json"]
    end

    src --> policy --> ing
    ing --> bronze --> silver --> dbtx --> gold
    gold --> dash
    gold --> rep
    ing -.->|"upsert state"| man
    man -.-> condition -.-> ing

    silver === boundary{{"write path ⊥ read path<br/>the lake on disk is<br/>the only contract<br/>no arrow crosses this<br/>in the import graph"}}
    boundary === dbtx
```
````
*Sentence beneath:* the manifest is drawn as a **separate control plane with dashed edges** because
incrementality is *state*, not a flag — and the boundary node is asserted by
`tests/test_architecture.py`, not by convention.

**D2 — `ingest-state-machine.mmd`** (the incrementality proof):

````markdown
```mermaid
%%{init: {'htmlLabels': false, 'fontFamily': 'arial, helvetica, sans-serif'}}%%
stateDiagram-v2
    [*] --> DISCOVERED : probe.py HEAD<br/>returns 200
    DISCOVERED --> CLAIMED : new partition
    CLAIMED --> LANDED : COPY TO .tmp<br/>then os.replace
    CLAIMED --> FAILED : HTTP 403<br/>(CloudFront WAF,<br/>919-byte body)
    FAILED --> CLAIMED : retry with backoff<br/>(bounded,<br/>attempts < 8)
    LANDED --> VERIFIED : row_count(bronze)<br/>== expected
    LANDED --> FAILED : row_count<br/>mismatch
    VERIFIED --> SKIPPED_UNCHANGED : etag unchanged AND<br/>parquet present
    SKIPPED_UNCHANGED --> SKIPPED_UNCHANGED : etag unchanged AND<br/>parquet present
    VERIFIED --> CLAIMED : etag changed OR<br/>parquet missing
    SKIPPED_UNCHANGED --> CLAIMED : etag changed OR<br/>parquet missing
    SKIPPED_UNCHANGED --> [*]
    VERIFIED --> [*]
    note right of CLAIMED
        Writes go to <path>.tmp
        and are published with
        atomic os.replace, so no
        state is ever observed
        with a torn parquet
        file.
    end note
    note right of SKIPPED_UNCHANGED
        Terminal manifest state
        alone is insufficient.
        The expected partition
        parquet must also be
        present.
    end note
```
````
*Sentence beneath:* this is the visual answer to *"is your pipeline actually idempotent?"* — the
two edges into `SKIPPED_UNCHANGED` are the two consecutive zero-write Table 5 rows, and the missing
parquet edges preserve the safety property that a manifest row never substitutes for data.

**D3 — `medallion-lineage.mmd`** (the schema-drift contract):

````markdown
```mermaid
%%{init: {'htmlLabels': false, 'fontFamily': 'arial, helvetica, sans-serif', 'flowchart': {'htmlLabels': false, 'padding': 16, 'nodeSpacing': 60, 'rankSpacing': 70, 'useMaxWidth': true}}}%%
flowchart TB
    subgraph sources["three sources, four<br/>kinds of drift"]
        y["yellow · 19-or-20 cols<br/>tpep_pickup_datetime<br/>Airport_fee ·<br/>trip_distance ·<br/>total_amount"]
        g["green · 21 cols<br/>lpep_pickup_datetime<br/>ehail_fee + trip_type<br/>(DROPPED, see comment)"]
        f["fhvhv · 25 cols<br/>pickup_datetime<br/>airport_fee<br/>(lowercase!) ·<br/>trip_miles<br/>base_passenger_fare ·<br/>driver_pay"]
    end
    conform["conform/ —<br/>pure expression<br/>builders,<br/>zero I/O"]
    u["UNIFIED_TRIP_SCHEMA:<br/>frozen, 16 cols<br/>service · trip_id ·<br/>pickup_ts · dropoff_ts<br/>pu_location_id ·<br/>do_location_id ·<br/>trip_miles · trip_seconds<br/>base_fare · tips · tolls<br/>surcharges ·<br/>cbd_congestion_fee<br/>total_amount · driver_pay*<br/>passenger_count*"]
    y --> conform
    g --> conform
    f --> conform
    conform --> u
    u --> stg["staging: stg_trips<br/>(ERROR rows quarantined,<br/>not deleted)"]
    stg --> inter["intermediate:<br/>int_trips_enriched ·<br/>int_trip_economics"]
    inter --> marts["marts: fct_trip ·<br/>dim_zone · dim_date<br/>zone_hour_demand ·<br/>od_matrix<br/>congestion_pricing_impact<br/>service_mix ·<br/>driver_economics"]
    note1["cbd_congestion_fee<br/>appears 2025-01+ only<br/>union_by_name=true<br/>MANDATORY across<br/>2024↔2025"]
    note2["* null-by-construction:<br/>driver_pay null for<br/>yellow/green<br/>passenger_count null<br/>for fhvhv"]
    note1 -.-> conform
    note2 -.-> u
```
````
*Sentence beneath:* a reviewer should see **in one image** exactly what problem the conform layer
solves — which columns are renamed, which are dropped and why, and which are null by construction.

**D4 — `dq-gate-flow.mmd`** (where failures go):

````markdown
```mermaid
%%{init: {'htmlLabels': false, 'fontFamily': 'arial, helvetica, sans-serif', 'flowchart': {'htmlLabels': false, 'padding': 16, 'nodeSpacing': 60, 'rankSpacing': 70, 'useMaxWidth': true}}}%%
flowchart TB
    s[("silver partition")] --> fan["14-rule evaluation<br/>dq/rules.py —<br/>pure predicates"]
    fan --> sev{"severity?"}
    sev -->|WARN| rec[("gold.fct_data_quality<br/>rule × service ×<br/>partition<br/>fail_rate · run_id ·<br/>git_sha")]
    rec --> cont["build continues"]
    sev -->|ERROR| q[("gold.quarantine_trip<br/>routed, NEVER deleted")]
    q --> mark["partition marked failed"]
    mark --> thr{"partition fail_rate ><br/>cfg/dq_rules.yaml<br/>threshold?"}
    thr -->|yes| halt["BUILD HALTS"]
    thr -->|no| cont
    inv{{"accounting invariant,<br/>asserted in tests:<br/>count(fct_trip) +<br/>count(quarantine_trip)<br/>== count(silver)"}}
    q --- inv
    rec --> trend["trend figures ·<br/>make figures"]
    rec --> checks["Dagster<br/>@asset_check surface"]
```
````
*Sentence beneath:* the invariant node is what stops a builder from quietly deleting inconvenient
rows — DQ results are a **queryable fact table**, not log output.

**D5 — `partition-pruning.mmd`** (why the benchmark numbers are what they are):

````markdown
```mermaid
%%{init: {'htmlLabels': false, 'fontFamily': 'arial, helvetica, sans-serif', 'flowchart': {'htmlLabels': false, 'padding': 16, 'nodeSpacing': 60, 'rankSpacing': 70, 'useMaxWidth': true}}}%%
flowchart TD
    pred["WHERE service='fhvhv'<br/>AND year=2025<br/>AND month=03"]
    subgraph lake[" "]
        direction TB
        f1["silver partitions<br/>service=yellow/<br/>year=2025/<br/>month=03"]:::pruned
        f2["service=green/<br/>year=2025/<br/>month=03"]:::pruned
        f3["service=fhvhv/<br/>year=2024/<br/>month=03"]:::pruned
        f4["service=fhvhv/<br/>year=2025/<br/>month=03"]:::kept
        f5["… 155 more"]:::pruned
    end
    pred --> f4
    f4 --> rg["inside the surviving<br/>file:<br/>row-group min/max on<br/>pickup_ts<br/>{K} of {M} row groups<br/>skipped [MEASURED, A1]"]
    rg --> out["files scanned: 1 of 159<br/>bytes read: {X} MB of<br/>{Y} GB [MEASURED, A1]"]
    classDef pruned fill:#eee,stroke:#bbb,color:#999
    classDef kept stroke-width:3px
```
````
*Sentence beneath:* this diagram is what makes the `Bytes read` column in Table 2 legible — it shows
**why** a lakehouse is faster rather than asserting that it is.

**D6 — `benchmark-protocol.mmd`** (the honesty diagram):

````markdown
```mermaid
%%{init: {'htmlLabels': false, 'fontFamily': 'arial, helvetica, sans-serif'}}%%
sequenceDiagram
    participant H as Harness
    participant P as Connection
    participant D as DuckDB
    participant C as OS cache
    participant J as JSONL
    H->>P: open cold connection
    Note over H,P: one connection per cold trial
    P->>D: warmup query 1 of 2
    D-->>C: read pages
    D-->>P: discard warmup result
    P->>D: repeat warmup once
    Note over P,D: 2 warmups are discarded
    P->>D: run 7 measured repeats
    D-->>P: wall_ms and rows_out
    P->>P: update cumulative process RSS
    Note over P: RUSAGE_SELF<br/>ru_maxrss
    P->>J: append trial, never overwrite
    H->>D: profile bytes_read separately
    J->>H: p50, p95, bootstrap 95% CI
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
````
*Sentence beneath:* publishing your own confounders inside the diagram is the cheapest credibility
signal in the repo.

### 7.5 Limitations section — ship all six

1. **Single city, single dataset.** Every conclusion is about NYC TLC Parquet on one laptop's NVMe;
   the storage-layout verdicts may not transfer to network storage, HDDs, or a different engine.
2. **"Cold" means cold process, warm OS cache.** `sudo purge` is off by default for reproducibility,
   so the cold numbers understate a true cold-start.
3. **The congestion-pricing result is descriptive, not causal.** No control group, no seasonality
   adjustment; 2025 also carries post-pandemic recovery and fare-schedule changes.
4. **Benchmarks are host-native and single-machine.** Docker numbers are deliberately excluded
   (ADR-0007); nothing here is a distributed-systems claim.
5. **DQ thresholds are judgment calls.** `dropoff_after_pickup` was adjusted post hoc from 1.0% to
   2.5% after observing 68,583 failures in yellow 2025-06 (commit `0613c2c`); the thresholds remain
   choices, not facts.
6. **The upstream feed is restated occasionally.** Published numbers are pinned to the etag set
   recorded in `reports/scale.json`, not to a date; a later re-run may legitimately differ.

---

## 8. Tests + CI

### 8.1 What must exist

Tests mirror source 1:1. Coverage gate: **≥ 70 % on the pure-logic core** — `ingestion/`,
`lakehouse/conform/`, `dq/rules.py`, `bench/stats.py` — enforced by `--cov-fail-under` in CI, not
aspirational. The five ★ tests carry the repo:

| Test | Asserts |
|---|---|
| `tests/lakehouse/test_conform.py` | each service conforms to `UNIFIED_TRIP_SCHEMA` **exactly** — names, order, dtypes |
| `tests/lakehouse/test_schema_drift.py` | a 2024-shaped fixture (no `cbd_congestion_fee`) and a 2025-shaped one both conform; injecting an unexpected column raises a **named** error |
| `tests/lakehouse/test_idempotency.py` | land once, then run twice ⇒ both re-runs have identical row counts/checksums and `rows_written == 0`; a missing parquet under either terminal state re-lands |
| `tests/dbt/test_marts.py` | mart output **==** an independent Polars computation over `data/sample/` |
| `tests/test_architecture.py` | `ast` import graph: `dashboard ⊥ {ingestion, lakehouse, dq}`; `ingestion ⊥ {dbt, dashboard, orchestration}`; the `00`–`06` pipeline runs with `orchestration/` deleted; no `pl.read_parquet` on a lake path |

**Offline guarantee — an autouse fixture, not a promise.** `tests/conftest.py`:

```python
import socket, pytest

@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    """Any non-localhost connect() fails the test. CI must never touch CloudFront (AC-1)."""
    real = socket.socket.connect
    def guarded(self, address, *a, **kw):
        host = address[0] if isinstance(address, tuple) else str(address)
        if host not in {"127.0.0.1", "::1", "localhost"}:
            raise RuntimeError(f"blocked network call to {host!r} — tests must run offline")
        return real(self, address, *a, **kw)
    monkeypatch.setattr(socket.socket, "connect", guarded)
```

Tests that legitimately need the network (there should be none in CI) opt out with
`@pytest.mark.network`, which is deselected by default via `addopts = "-m 'not network'"`.

### 8.2 `.github/workflows/ci.yml`

```yaml
name: CI

on:
  push:
    branches: [main]
  pull_request:
  workflow_dispatch:

concurrency:
  group: ci-${{ github.ref }}
  cancel-in-progress: true

env:
  # CI is offline by contract. SCOPE=ci points at the committed 3,000-row sample.
  SCOPE: ci
  LAKE_PATH: data/lake
  DUCKDB_MEMORY_LIMIT: 4GB
  DUCKDB_THREADS: 2
  PYTHONHASHSEED: "0"

jobs:
  quality:
    runs-on: ubuntu-latest
    timeout-minutes: 20
    strategy:
      matrix:
        python-version: ["3.12"]
    steps:
      - uses: actions/checkout@v4

      - name: Install uv
        uses: astral-sh/setup-uv@v5
        with:
          enable-cache: true

      - name: Set up Python ${{ matrix.python-version }}
        run: uv python install ${{ matrix.python-version }}

      - name: Assert the lockfile is current
        run: uv lock --check          # a drifted lock is a failure, not a warning

      - name: Sync (frozen)
        run: uv sync --frozen --all-extras

      - name: Lint
        run: uv run ruff check .

      - name: Format check
        run: uv run ruff format --check .

      - name: Types
        run: uv run mypy --strict ingestion lakehouse dq bench

      - name: Tests + coverage gate on the pure-logic core
        run: |
          uv run pytest -q \
            --cov=ingestion --cov=lakehouse.conform --cov=dq.rules --cov=bench.stats \
            --cov-report=term-missing --cov-fail-under=70

      - name: Smoke pipeline on the committed sample (< 90 s, offline)
        run: |
          uv run python 00_bootstrap.py --scope ci
          uv run python 01_ingest_bronze.py --scope ci
          uv run python 02_build_silver.py --scope ci
          uv run python 03_data_quality.py --scope ci
          uv run python 06_report.py --scope ci --dry-run

      - name: dbt build (ci target)
        working-directory: dbt
        run: |
          uv run dbt deps
          uv run dbt build --target ci

      - name: Assert CI never touched the upstream host
        run: |
          # Belt-and-braces on top of the autouse socket fixture: no committed code may
          # reach CloudFront during a CI-scoped run.
          if grep -RIn "d37ci6vzurychx" --include='*.py' cfg tests | grep -v "scope_ci"; then
            echo "FAIL: CI-scoped code path references the remote host"; exit 1
          fi

      - name: Headline numbers are file-derived, never typed
        run: uv run python scripts/check_numbers.py

  docker:
    runs-on: ubuntu-latest
    timeout-minutes: 20
    steps:
      - uses: actions/checkout@v4
      - uses: docker/setup-buildx-action@v3
      - name: Build image
        uses: docker/build-push-action@v6
        with:
          context: .
          push: false
          load: true
          tags: nyc-mobility-lakehouse:ci
          cache-from: type=gha
          cache-to: type=gha,mode=max
      # NOTE: benchmarks are deliberately NOT run here. Docker-on-Mac/CI I/O is not
      # comparable to host-native and would poison the published numbers. See ADR-0007.

  verify-fresh-clone:
    runs-on: ubuntu-latest
    timeout-minutes: 25
    needs: [quality]
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0        # the verifier clones this checkout
      - uses: astral-sh/setup-uv@v5
      - name: Fresh-clone quickstart (A4)
        run: ./scripts/verify_fresh_clone.sh
```

### 8.3 `.github/workflows/docs-drift.yml` — the anti-fabrication gate

This is the mechanism that makes §0.1 structural rather than aspirational.

```yaml
name: docs-drift

on: [push, pull_request]

jobs:
  drift:
    runs-on: ubuntu-latest
    timeout-minutes: 15
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v5
      - run: uv sync --frozen

      - name: Re-render the repository tree from git ls-files
        run: uv run python scripts/render_readme_tree.py --write

      - name: Re-render Tables 1-6 from the committed report artifacts
        run: uv run python 06_report.py --render-only

      - name: Fail on any diff — a hand-edited number is a build failure
        run: |
          if ! git diff --quiet -- README.md reports/RESULTS.md reports/DATA-QUALITY.md; then
            echo "::error::README/RESULTS drifted from reports/*.json. Regenerate with 'make report'."
            git --no-pager diff -- README.md reports/RESULTS.md reports/DATA-QUALITY.md
            exit 1
          fi

      - name: No causal overclaim in the congestion findings (AC-11)
        run: |
          if grep -nEi '\b(caused|causal effect|the impact of)\b' reports/RESULTS.md README.md \
             | grep -vi 'not a causal|descriptive, not causal|cannot support a causal'; then
            echo "::error::causal language without a disclaimer in the same paragraph"; exit 1
          fi

      - name: No rounded-up headline (AC-3)
        run: |
          total=$(uv run python -c "import json;print(json.load(open('reports/scale.json'))['total_rows'])")
          if [ "$total" -lt 1000000000 ] && grep -nE '\b(1 billion|1B|~1B)\b' README.md; then
            echo "::error::measured total is $total but README claims a billion"; exit 1
          fi
```

---

## 9. Acceptance criteria — objective and checkable

Taken from the spec, with C1–C3 resolved per §0.3. Every one is a command, not an opinion.

| # | Criterion | Check |
|---|---|---|
| AC-1 | **Clean-clone reproducibility.** `git clone && docker compose up --build && make all SCOPE=smoke` exits 0 in **< 10 min** with zero manual steps, zero hand-edited paths, zero placeholders. | `./scripts/verify_fresh_clone.sh` |
| AC-2 | **CI is green and offline.** ruff → `ruff format --check` → `mypy --strict` on `ingestion lakehouse dq bench` → pytest+cov → sample smoke → `dbt build --target ci` → `docker build`, on Python 3.12, with **zero requests to `d37ci6vzurychx.cloudfront.net`**. `test_smoke.py` completes in **< 90 s**. | the autouse socket fixture + the grep step in §8.2 |
| AC-3 | **Headline number is file-derived.** Every grouped-digit number in `README.md` also appears as a comma-rendered integer in `reports/scale.json`. Deleting `scale.json` and re-running `make count && make report` reproduces the identical README bytes. | `scripts/check_numbers.py`, `docs-drift.yml` |
| AC-4 | **Scale target met and honestly stated.** `make count SCOPE=full` completes and `scale.json` records **≥ 900,000,000** rows across 159 files. The README states that exact integer. If it is under 1e9, the strings `1 billion` / `1B` / `~1B` appear **nowhere**. | `docs-drift.yml` final step |
| AC-5 | **RAM ceiling never breached.** Every stage records `ru_maxrss` into `reports/`; **no recorded peak at `SCOPE=full` exceeds 24.0 GB**. Tables 1 and 2 both carry a populated Peak RSS column. PRAGMAs are set in exactly one place. | `grep -rc memory_limit --include='*.py' ingestion lakehouse dq bench dashboard orchestration` → only `lakehouse/session.py` (C2) |
| AC-6 | **Idempotency is proven.** `test_idempotency.py` asserts identical row count, identical per-file sha256, and `rows_written == 0` on each of two consecutive re-runs; it also proves that a terminal manifest row with a missing parquet re-lands. Table 5 carries both no-change operations separately, each with `0` partitions and `0` rows written. | `uv run pytest tests/lakehouse/test_idempotency.py` |
| AC-7 | **Schema-drift contract holds across the real boundary.** 2024-shaped and 2025-shaped fixtures plus all three service shapes (19/20/21/25 cols) each produce `UNIFIED_TRIP_SCHEMA` with identical names, order, dtypes. An injected unexpected column causes a **loud, named** failure, not a silent drop. | `uv run pytest tests/lakehouse/test_schema_drift.py` |
| AC-8 | **Architectural boundaries enforced by a test.** `ast` import-graph assertions per §8.1, and the `00`–`06` pipeline runs with `orchestration/` deleted from disk. | `uv run pytest tests/test_architecture.py` |
| AC-9 | **DQ evidence is real and accounted for.** All 14 rules implemented and evaluated; `gold.fct_data_quality` non-empty at `SCOPE=dev`; `DATA-QUALITY.md` shows a **nonzero measured** fail rate for `pickup_ts_in_file_month`; `count(fct_trip) + count(quarantine_trip) == count(silver)`. | `make dq SCOPE=dev` + `tests/dq` |
| AC-10 | **Benchmarks are statistically defensible.** `summary.json` has **≥ 7** repeats for every (query, backend, mode) cell; every delta carries a bootstrap 95 % CI; every ablation carries a mechanically-derived verdict; `bytes_read` populated for all 32 Table-2 rows **from DuckDB profiling, not `os.path.getsize`**; `benchmark-methodology.md` states cold-cache semantics and lists uncontrolled confounders. | the assertion snippet in Slice 5 |
| AC-11 | **At least one honest negative is published.** `RESULTS.md` has a `What did NOT work` section with **≥ 2** concrete numbered entries, and Table 3 has **≥ 1** `NULL` verdict. If all six ablations WIN, the README contains an explicit paragraph flagging that as suspicious and describing the re-verification. | the assertion snippet in Slice 6 |
| AC-12 | **No causal overclaim.** Table 6 presents pre/post differences only; every row has a non-empty `Caveat`; causal language never appears without a disclaimer in the same paragraph. | `docs-drift.yml` causal-language step |
| AC-13 | **Style-guide floor cleared.** MIT `LICENSE` · `DATA_NOTICE.md` · `pyproject.toml` + committed `uv.lock` + `.python-version` · **≥ 6** Mermaid diagrams as both `.mmd` and exported `.svg` · **≥ 9** ADRs · **≥ 70 %** coverage on the pure core · NumPy-style docstrings with return types on every public function · **zero `print()` in library code** (structlog only, ruff `T201`) · zero committed credentials (`detect-secrets`) · `.gitignore` covers `data/lake/`, `*.duckdb`, `target/`, `.dagster_home/`, `.claude/` · **≤ 11 visible non-pipeline root files** (C1). | `uv run ruff check .`, `git ls-files \| wc -l` spot checks |
| AC-14 | **Commit history is a portfolio artifact.** **≥ 40** atomic conventional commits (`feat(ingest):`, `fix(conform):`, `test(dq):`, `docs(adr):`) across **≥ 9** branches, tags at each slice boundary, and a `CHANGELOG.md`. No single commit adds more than one slice. | `git log --oneline`, `git tag` |
| AC-15 | **Every figure is regenerated, never hand-exported.** `rm -rf reports/figures && make figures` restores every image referenced by the README and `reports/*.md`, and `git status` reports no unexpected files. No image exists without a script that produces it. | the snippet in Slice 8 |

---

## 10. Do NOT do

1. **Do not run a benchmark, a backfill, or any heavy compute without checking the machine is free.**
   A previous agent spawned three concurrent benchmark processes and drove the owner's laptop to
   loadavg 32 while he was working. One job at a time. `make bench` is single-process by design —
   keep it that way.
2. **Do not bulk-download the dataset.** The 147,201,830-row / 11.0 s figure was a planning input
   from spec research, not measured in this repository. Bulk download is slower to the first answer,
   consumes the unmeasured full-dataset footprint, and increases WAF exposure.
3. **Do not parallelise remote reads.** `REMOTE_THREADS=1` (2 max). Threads are the rate-limit dial.
4. **Do not let CI touch `d37ci6vzurychx.cloudfront.net`.** Ever. AC-2.
5. **Do not unpin `dbt-core` to make Dagster resolve.** If the trio breaks, **drop Dagster**
   (`risks[6]`). `dbt-core==1.11.12`, verified 2026-07-25.
6. **Do not benchmark inside Docker** and never mix container trials into `summary.json`. ADR-0007.
7. **Do not silently filter dirty rows.** Quarantine them, count them, publish the rates. Deleting
   inconvenient rows is the failure this repo is built to disprove.
8. **Do not round the headline up.** 968 M is not "1 B". AC-4 greps for it.
9. **Do not make a causal claim** about the congestion charge. Descriptive pre/post + a caveat on
   every row. AC-12.
10. **Do not hand-type a number into the README** — not even a "temporary" one while a table is being
    built. `06_report.py` is the only writer. `docs-drift.yml` will fail the build.
11. **Do not hide a NULL ablation.** It is the most valuable row in Table 3.
12. **Do not add an ML model, a forecaster, or an agent.** Slice 9 is the only sanctioned LLM surface
    and it is hard-gated behind Slices 0–8. ADR-0008 states the non-goal (`risks[10]`).
13. **Do not add Redis, Postgres, Kafka, Airflow, Spark, or a cloud SDK.** DuckDB is the engine; the
    lake on disk is the contract. Postgres port 5426 is *reserved for this repo and deliberately
    unused* — do not invent a use for it.
14. **Do not bind a framework default** — `5432`, `6379`, `3000`, `8000`, `5000`, `7000`, `11434`.
    Note that `dagster dev` defaults to **3000**; you must pass `-p 3261`. See §A1.
15. **Do not commit** `data/lake/`, any `*.duckdb`, any `*.parquet` outside `data/sample/`,
    `reports/benchmarks/raw/`, `target/`, `.dagster_home/`, or `.claude/`.
16. **Do not commit real credentials or a real `.env`.** `.env.example` only, with zero secrets.
17. **Do not create a GitHub remote and do not push.** The owner keeps this local for now.
18. **Do not run `sudo purge` as part of `make bench`.** It would require sudo and destroy
    reproducibility. It is a documented `--truly-cold` side experiment only.
19. **Do not scrape `nyc.gov`.** It 403s non-browser user agents. The CloudFront URL pattern is
    hardcoded, and the landing page is for citation only.
20. **Do not leave this brief in a published repo.** Delete or gitignore `docs/AGENT-BRIEF.md` before
    any future publish — a file called AGENT-BRIEF is exactly the tell.

---

# APPENDIX A — MANDATORY COMPLETION PROTOCOL

*This section is not optional and overrides any contrary instruction above.*

## A1. Port assignments — use these exactly

This repo runs **simultaneously** with other repos on one machine. Binding a framework default causes
a collision that wastes a whole debugging cycle on a non-bug.

| Service | Port |
|---|---|
| Frontend / web UI — Streamlit dashboard | `3260` |
| Backend API | `8260` *(reserved; no HTTP API is planned — do not invent one)* |
| PostgreSQL | `5426` *(reserved and deliberately UNUSED — DuckDB is the engine)* |
| Redis | `—` *(none)* |
| Extra — DuckDB UI | `9260` |
| Extra — dbt docs serve | `9261` |
| Extra — **Dagster webserver** | `3261` *(next free in this repo's `326x` block — `dagster dev` defaults to the forbidden `3000`, so pass `-p 3261` explicitly, and record this row back into `../PORT-ALLOCATION.md`)* |

Rules:
- **Never** bind `5432`, `6379`, `3000`, `8000`, `5000`, `7000`, `11434`.
  `5000`/`7000` are taken by macOS AirPlay Receiver; `11434` by Ollama.
- Express every port as an overridable env var: `DASHBOARD_PORT=${DASHBOARD_PORT:-3260}`,
  `DAGSTER_PORT=${DAGSTER_PORT:-3261}`, `DUCKDB_UI_PORT=${DUCKDB_UI_PORT:-9260}`,
  `DBT_DOCS_PORT=${DBT_DOCS_PORT:-9261}`.
- `dbt docs serve` defaults to `8080` → pass `--port 9261`. The DuckDB UI defaults to `4213` → bind
  `9260`.
- Full scheme: `../PORT-ALLOCATION.md`. Commit `docs/ports.example.md` with these placeholder values.
- Before declaring done: `lsof -nP -iTCP:3260 -sTCP:LISTEN` and `lsof -nP -iTCP:3261 -sTCP:LISTEN`
  must show only this project.

## A2. Screenshots are required

The README must show the thing actually working. Screenshots are not decoration — they are the fastest
proof to a reviewer that it runs.

- Drive the Streamlit dashboard with **Playwright** and save PNGs to `docs/images/`.
- Commit `scripts/capture_screenshots.py` so they are **regenerable**, not hand-captured one-offs.
- Embed them in the README with descriptive alt text.
- **Use seeded demo data only. Never real or personal data.** Here that means: run the capture against
  `SCOPE=smoke` or `SCOPE=dev` marts built from public NYC TLC data — which is public by definition —
  and never against a lake containing anything else.
- **Capture at minimum:** (1) the congestion tab with the pre/post table **and its visible caveat
  line**, (2) the service-mix tab, (3) the Dagster UI showing a single `(fhvhv, 2025-03)` partition
  backfill with unrelated partitions untouched — that screenshot *is* the incrementality claim, and
  (4) a terminal capture of `make count SCOPE=full` printing the headline row count.

## A3. Diagrams are required

- Mermaid blocks **inline in the README** (GitHub renders them natively).
- Also export each to `docs/diagrams/` as `.svg` so they exist as files. **Both are committed.**
- **Minimum set for this repo is the six in §7.4** — D1 system architecture (the hero), D2 ingest
  state machine, D3 medallion lineage / schema drift, D4 DQ gate flow, D5 partition pruning,
  D6 benchmark protocol. D1 replaces the generic C4 container diagram; D3 replaces the ERD (the
  "entities" here are Parquet layers, not tables); D2 and D6 cover the critical paths; D3's lower half
  is the pipeline DAG.
- **Annotate the medallion boxes with measured row counts and on-disk GB.** A diagram that carries
  data is worth three that do not.
- Each diagram needs **one sentence beneath it** explaining the design decision it encodes. A diagram
  with no rationale is decoration.

## A4. Self-verification — an automated loop you run and FIX, not a checklist you report

**You verify your own work. The owner does not run these checks.** Build the harness, run it, read the
failures, fix them, re-run. Repeat until it passes. Only then report done.

### A4.1 Build the fresh-clone verifier — commit it

Create `scripts/verify_fresh_clone.sh`. It is a permanent artifact, not a throwaway: anyone can
re-run it, and CI calls it.

```bash
#!/usr/bin/env bash
# Clone THIS repo into a throwaway directory and run the documented quickstart
# exactly as a stranger would. Cleans up after itself, always.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORK="$(mktemp -d)"
cleanup() { cd /; rm -rf "$WORK"; }
trap cleanup EXIT INT TERM          # temp dir is removed on success, failure, or Ctrl-C

echo "==> Cloning committed HEAD into $WORK"
git clone --quiet "$REPO_ROOT" "$WORK/clone"
cd "$WORK/clone"

# Only committed files exist here. Anything untracked that the quickstart needs
# is a BUG — that is the entire point of this check.
# NOTE: data/sample/ is committed on purpose; the quickstart must NOT need the network.

echo "==> Running the documented quickstart"
# >>> These are the EXACT commands from README §Quickstart, verbatim, in order.
#     Do not "improve" them here — if they need improving, fix the README and copy
#     the fixed version back into this script.
# ---------------------------------------------------------------------------
cp .env.example .env
docker compose up -d --build --wait
docker compose exec -T lakehouse make all SCOPE=smoke
# ---------------------------------------------------------------------------

echo "==> Asserting the dashboard actually responds on this repo's assigned port"
for i in $(seq 1 30); do
  if curl -fsS "http://localhost:3260/_stcore/health" >/dev/null 2>&1; then
    echo "    dashboard healthy after ${i}s"; break
  fi
  [ "$i" -eq 30 ] && { echo "FAIL: dashboard never became healthy"; docker compose logs --tail=50; exit 1; }
  sleep 1
done

echo "==> Asserting the pipeline produced the artifacts the README claims"
test -s reports/scale.json           || { echo "FAIL: no reports/scale.json"; exit 1; }
test -s reports/DATA-QUALITY.md      || { echo "FAIL: no DQ scorecard"; exit 1; }
python3 -c "import json,sys; d=json.load(open('reports/scale.json')); sys.exit(0 if d['total_rows']>0 else 1)" \
  || { echo "FAIL: scale.json has no measured rows"; exit 1; }

echo "==> Running the test suite as documented"
docker compose exec -T lakehouse uv run pytest -q

echo "==> Confirming no published number was hand-typed"
docker compose exec -T lakehouse uv run python scripts/check_numbers.py

echo "==> Tearing down"
docker compose down -v

echo "PASS: fresh clone reproduces the documented quickstart."
```

Make it executable (`chmod +x`) and commit it.

### A4.2 The fix loop — this is the part that matters

```
run ./scripts/verify_fresh_clone.sh
  │
  ├─ PASS ─────────────────────► go to A4.3
  │
  └─ FAIL ─► diagnose the REAL cause, then fix the ROOT problem:
       • quickstart references an untracked file  → commit it, or generate it in the script
       • missing .env.example key                 → add it with a safe default
       • a step is missing from the README        → add the step
       • hardcoded absolute path under a developer's home directory → make it relative or configurable
       • port already in use                      → use this repo's assigned port from A1
       • quickstart needs the network             → it must run on data/sample/; fix SCOPE=smoke
       • docker build pulls 43 MB of data/        → fix .dockerignore
     then COMMIT the fix and RUN IT AGAIN. Loop until it passes.
```

**Never make it pass by weakening the check.** Do not delete the health assertion, skip the tests, or
replace the quickstart with something easier than what the README tells a reader to run. If the README
is wrong, fix the README — then verify the fixed version.

If you hit the same failure three times, write what you tried into `docs/PROGRESS.md`, pick the next
slice, and come back to it. Do not silently drop the check.

### A4.3 The other checks — same rule, fix don't report

```bash
# (2) NO UNVERIFIABLE README CLAIM — every live link must resolve
grep -oE 'https?://[^)"< ]+' README.md | sort -u | while read -r u; do
  printf '%s -> %s\n' "$u" "$(curl -s -o /dev/null -w '%{http_code}' --max-time 8 "$u")"
done
# Any 000/404 presented as live: delete the claim or make it true. Do not leave it.
# NOTE: do NOT loop this over the 159 CloudFront trip-data URLs — that trips the WAF (G1).
# The README should link the nyc.gov landing page and the two /misc/ assets, nothing more.

# (3) NO AGENT SCAFFOLDING TRACKED — must print nothing
git ls-files | grep -iE 'CLAUDE\.md|AGENTS\.md|PORT-MAP|PORTS\.md|^PLAN\.md|LOOP_|FABLE|\.handoff|\.claude/'

# (4) NUMBERS ARE REPRODUCIBLE — every README metric regenerates from a make target
make report && git diff --exit-code -- README.md reports/RESULTS.md reports/DATA-QUALITY.md
uv run python scripts/check_numbers.py
# A number you cannot re-derive gets DELETED from the README. Do not round, hedge, or hand-wave it.

# (5) NOTHING HEAVY IS COMMITTED — must print nothing
git ls-files | grep -E '\.(duckdb|npz)$|^data/lake/|^reports/benchmarks/raw/'
git ls-files -s | awk '$0 ~ /\.parquet$/ && $0 !~ /data\/sample\// {print "FAIL: "$0}'
```

### A4.4 Wire it into CI

Add the `verify-fresh-clone` job from §8.2 so the guarantee holds for every future commit rather than
just once.

### A4.5 Evidence

In your final message, paste the actual terminal output of a **passing**
`./scripts/verify_fresh_clone.sh` run, plus the output of checks 2–5. Summaries are not evidence. If
you fixed things to get there, list what you fixed — that list is the most useful thing you will
report.

## A5. Work autonomously in a loop

The owner is running several repos in parallel and cannot supervise this session. Work continuously
rather than stopping to ask.

- **Do not ask clarifying questions.** Every decision is already made — in this brief, in
  `../REFERENCE-STYLE-GUIDE.md`, and in `../PORT-ALLOCATION.md`. If something is genuinely ambiguous,
  choose the option most consistent with those documents, **write the assumption down in
  `docs/adr/`**, and keep going.
- Work slice by slice. **Commit after each slice** so progress survives an interruption. Tag slice
  boundaries.
- If a five-hour usage window ends mid-run, the loop resumes you. On resume: run
  `git log --oneline -15`, read `docs/PROGRESS.md`, re-read this brief, then continue from the first
  incomplete slice. **Check `meta._ingest_manifest` before re-ingesting anything** — the manifest,
  not your memory, is the source of truth for what has landed.
- Maintain `docs/PROGRESS.md` — tick each slice as it lands. That file is your resume point.
- **One heavy job at a time.** Never run two backfills, or a backfill and a benchmark, concurrently.
  The owner is using this laptop.
- **Never fabricate a result to finish a slice.** If a metric is disappointing, **report the real
  number**. A null result honestly measured is a legitimate outcome; a fabricated one is
  disqualifying and is the exact failure this whole effort is correcting.

## A6. Definition of done

Report done only when: every slice in §5 is complete and committed · all five checks in A4 pass with
output shown · the `full` scope has actually been executed and `reports/scale.json` carries its
measured total · every README table is rendered by `06_report.py` and `docs-drift.yml` is green ·
`reports/RESULTS.md` contains a `What did NOT work` section with ≥ 2 numbered entries · Table 3
contains ≥ 1 `NULL` verdict (or the README explains why not) · screenshots and all six diagrams are
committed and embedded · `docs/PROGRESS.md` is fully ticked.
