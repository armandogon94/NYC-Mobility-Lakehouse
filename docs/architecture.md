# Architecture

Six diagrams, each with **one sentence naming the design decision it encodes** — a
diagram with no rationale is decoration.

Every diagram below is authored as `docs/diagrams/<name>.mmd` and exported to
`<name>.svg` by `scripts/export_diagrams.sh`. Both forms are committed: the `.mmd` is
the authoritative source and renders natively on GitHub, and the `.svg` exists so the
diagram is a file a reviewer can open without a Mermaid renderer. The four diagrams
that also appear in the README are **extracted from it**, so the two cannot drift.

Where a diagram carries a number, that number is measured. The medallion boxes in D1
are annotated with the row counts and on-disk sizes of the lake actually built, and D5
carries the measured confidence interval of the ablation it explains.

## D1 — System architecture

[`system-architecture.mmd`](diagrams/system-architecture.mmd) · [`system-architecture.svg`](diagrams/system-architecture.svg)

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

The manifest is drawn as a **separate control plane with dashed edges** because incrementality is *state*, not a flag: the dashed edges are the only ones that carry a decision rather than data. A terminal state permits a skip only while the corresponding partition Parquet exists. The write/read boundary is asserted by `tests/test_architecture.py` walking the AST import graph, so it cannot decay the first time somebody needs one function from the other side.

## D2 — Ingest state machine

[`ingest-state-machine.mmd`](diagrams/ingest-state-machine.mmd) · [`ingest-state-machine.svg`](diagrams/ingest-state-machine.svg)

```mermaid
stateDiagram-v2
    [*] --> DISCOVERED : probe.py HEAD returns 200
    [*] --> FAILED : first probe returns 403 (WAF penalty box)
    DISCOVERED --> CLAIMED : new partition
    CLAIMED --> LANDED : COPY TO .tmp then os.replace
    CLAIMED --> FAILED : HTTP 403 (CloudFront WAF, 919-byte body)
    FAILED --> CLAIMED : retry with bounded backoff, attempts < 8
    LANDED --> VERIFIED : row_count(bronze) == expected
    LANDED --> FAILED : row count mismatch
    VERIFIED --> SKIPPED_UNCHANGED : etag unchanged AND parquet present
    SKIPPED_UNCHANGED --> SKIPPED_UNCHANGED : etag unchanged AND parquet present
    VERIFIED --> CLAIMED : etag changed OR parquet missing
    SKIPPED_UNCHANGED --> CLAIMED : etag changed OR parquet missing
    SKIPPED_UNCHANGED --> [*]
    VERIFIED --> [*]
    note right of CLAIMED
        Writes go to <path>.tmp and are
        published with atomic os.replace,
        so no state is ever observed
        with a torn parquet file.
    end note
    note right of SKIPPED_UNCHANGED
        Terminal manifest state alone is
        insufficient. The expected partition
        parquet must also be present.
    end note
    note left of FAILED
        The [*] --> FAILED edge is not
        decorative. A partition whose FIRST
        probe is rate-limited has no prior
        state; refusing that transition
        crashed a real run on 2026-07-25.
    end note
```

This is the visual answer to *"is your pipeline actually idempotent?"* — the two edges into `SKIPPED_UNCHANGED` encode consecutive zero-write re-runs, while both terminal states re-enter `CLAIMED` if the parquet is missing or the etag changes. The `[*] --> FAILED` edge is not decorative either: a partition whose FIRST probe is rate-limited has no prior state, and refusing that transition crashed a real run on 2026-07-25 before it was added.

## D3 — Medallion lineage and the schema-drift contract

[`medallion-lineage.mmd`](diagrams/medallion-lineage.mmd) · [`medallion-lineage.svg`](diagrams/medallion-lineage.svg)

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

A reviewer should see **in one image** exactly what problem the conform layer solves: which columns are renamed, which are dropped and why, and which are null by construction rather than merely missing. The two note nodes carry the facts that are easiest to get wrong — that `cbd_congestion_fee` postdates 2025-01, and that a NULL in `driver_pay` means "this service publishes no such column" and not "zero".

## D4 — Data-quality gate flow

[`dq-gate-flow.mmd`](diagrams/dq-gate-flow.mmd) · [`dq-gate-flow.svg`](diagrams/dq-gate-flow.svg)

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

The invariant node is what stops a builder from quietly deleting inconvenient rows. It is the reason DQ results are a **queryable fact table** rather than log output: a log tells you a check ran, a fact table lets you ask what the rate was in 2025-03 and whether it moved.

## D5 — Partition pruning, and why A1 returned NULL

[`partition-pruning.mmd`](diagrams/partition-pruning.mmd) · [`partition-pruning.svg`](diagrams/partition-pruning.svg)

```mermaid
flowchart LR
    pred["WHERE service='fhvhv'<br/>AND year=2025 AND month=06"]
    subgraph lake["lake/silver at SCOPE=smoke — 3 files"]
        f1["service=yellow/year=2025/month=06"]:::pruned
        f2["service=green/year=2025/month=06"]:::pruned
        f3["service=fhvhv/year=2025/month=06"]:::kept
    end
    pred --> lake
    f3 --> rg["inside the surviving file:<br/>row-group min/max on pickup_ts"]
    rg --> out["files scanned: 1 of 3<br/>MEASURED delta: -5.3 ms<br/>95% CI -12.0 to +2.3 ms<br/>verdict: NULL"]
    note["Pruning 3 files to 1 is not enough to pay<br/>for itself. Ablation A1 returned NULL at this<br/>scope, and the value of pruning is a function<br/>of partition COUNT. At SCOPE=full the same<br/>predicate prunes 159 files to 1."]
    out -.-> note
    classDef pruned fill:#eeeeee,stroke:#bbbbbb,color:#999999
    classDef kept stroke-width:3px
```

This diagram is what makes the Table 3 A1 row legible. Pruning three files down to one cannot pay for itself, and the measured verdict was NULL with a 95% CI of -12.0 to +2.3 ms. The value of partitioning is a function of partition COUNT, and the honest conclusion at this scope is that it is not yet measurable — not that it does not work.

## D6 — Benchmark protocol

[`benchmark-protocol.mmd`](diagrams/benchmark-protocol.mmd) · [`benchmark-protocol.svg`](diagrams/benchmark-protocol.svg)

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

Publishing your own confounders inside the diagram is the cheapest credibility signal in the repository. The two `Note` blocks are the load-bearing part: they state that "cold" means a cold connection with a warm OS page cache, and they name the four things the harness does not control.

## What is deliberately not here

**No C4 container diagram.** D1 replaces it: the containers in this system are a CLI
process, a dbt process and a Streamlit process, and drawing three boxes labelled
"process" would say less than showing which of them may touch the network.

**No ERD.** D3 replaces it. The entities here are Parquet layers, not tables, and the
interesting relationships are between *schemas over time* rather than between rows.
The lower half of D3 is the pipeline DAG; the full model-level lineage graph is
generated by dbt itself and served with `make dbt-docs` on port 9261.
