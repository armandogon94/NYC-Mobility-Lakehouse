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
%%{init: {'htmlLabels': false, 'fontFamily': 'arial, helvetica, sans-serif', 'flowchart': {'htmlLabels': false, 'padding': 16, 'nodeSpacing': 60, 'rankSpacing': 70, 'useMaxWidth': true}}}%%
flowchart TD
    src[("CloudFront remote<br/>Parquet<br/>d37ci6vzurychx.<br/>cloudfront.net<br/>159 files · 3 services")]

    subgraph write[" "]
        policy["write path: owns the network<br/>threads=1 ·<br/>sleep>=5s ·<br/>max-files-per-run"]
        ing["ingestion/<br/>urls · probe ·<br/>landing · retry"]
        bronze[("bronze/<br/>hive service=/<br/>year=/<br/>month=<br/>24,240,359 rows ·<br/>0.53 GB")]
        silver[("silver/<br/>UNIFIED_TRIP_SCHEMA<br/>16 cols<br/>24,240,359 rows ·<br/>0.85 GB")]
    end

    subgraph ctrl["control plane"]
        man[("meta._ingest_manifest<br/>etag · state ·<br/>rows_landed")]
        condition["terminal state +<br/>parquet present => skip<br/>etag change or<br/>missing parquet =><br/>re-land"]
    end

    subgraph read[" "]
        dbtx["read path: gold only, read-only conn<br/>dbt<br/>staging →<br/>intermediate →<br/>marts"]
        gold[("gold/<br/>5 marts +<br/>fct_data_quality<br/>fct_trip 24,171,426 rows")]
        dash["dashboard/ ·<br/>Streamlit :3260"]
        rep["reports/ ·<br/>RESULTS.md ·<br/>summary.json"]
    end

    src --> policy --> ing
    ing --> bronze --> silver --> dbtx --> gold
    gold --> dash
    gold --> rep
    ing -.->|"upsert state"| man
    man -.-> condition -.-> ing
```

The manifest is drawn as a **separate control plane with dashed edges** because incrementality is *state*, not a flag: the dashed edges are the only ones that carry a decision rather than data. A terminal state permits a skip only while the corresponding partition Parquet exists. The write/read boundary is asserted by `tests/test_architecture.py` walking the AST import graph, so it cannot decay the first time somebody needs one function from the other side.

## D2 — Ingest state machine

[`ingest-state-machine.mmd`](diagrams/ingest-state-machine.mmd) · [`ingest-state-machine.svg`](diagrams/ingest-state-machine.svg)

```mermaid
%%{init: {'htmlLabels': false, 'fontFamily': 'arial, helvetica, sans-serif'}}%%
stateDiagram-v2
    [*] --> DISCOVERED : probe.py HEAD<br/>returns 200
    [*] --> FAILED : first probe<br/>returns 403<br/>(WAF penalty box)
    DISCOVERED --> CLAIMED : new partition
    CLAIMED --> LANDED : COPY TO .tmp<br/>then os.replace
    CLAIMED --> FAILED : HTTP 403<br/>(CloudFront WAF,<br/>919-byte body)
    FAILED --> CLAIMED : retry with bounded<br/>backoff,<br/>attempts < 8
    LANDED --> VERIFIED : row_count(bronze)<br/>== expected
    LANDED --> FAILED : row count mismatch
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
    note left of FAILED
        The [*] --> FAILED edge
        is not decorative. A
        partition whose FIRST
        probe is rate-limited
        has no prior state;
        refusing that transition
        crashed a real run on
        2026-07-25.
    end note
```

This is the visual answer to *"is your pipeline actually idempotent?"* — the two edges into `SKIPPED_UNCHANGED` encode consecutive zero-write re-runs, while both terminal states re-enter `CLAIMED` if the parquet is missing or the etag changes. The `[*] --> FAILED` edge is not decorative either: a partition whose FIRST probe is rate-limited has no prior state, and refusing that transition crashed a real run on 2026-07-25 before it was added.

## D3 — Medallion lineage and the schema-drift contract

[`medallion-lineage.mmd`](diagrams/medallion-lineage.mmd) · [`medallion-lineage.svg`](diagrams/medallion-lineage.svg)

```mermaid
%%{init: {'htmlLabels': false, 'fontFamily': 'arial, helvetica, sans-serif', 'flowchart': {'htmlLabels': false, 'padding': 16, 'nodeSpacing': 60, 'rankSpacing': 70, 'useMaxWidth': true}}}%%
flowchart TB
    subgraph sources["three sources, three<br/>kinds of drift"]
        y["yellow · 19-or-20 cols<br/>tpep_pickup_datetime<br/>Airport_fee ·<br/>trip_distance ·<br/>total_amount"]
        g["green · 21 cols<br/>lpep_pickup_datetime<br/>ehail_fee + trip_type<br/>DROPPED, with a reason"]
        f["fhvhv · 25 cols<br/>pickup_datetime<br/>airport_fee lowercase! ·<br/>trip_miles<br/>base_passenger_fare ·<br/>driver_pay ·<br/>NO total_amount"]
    end
    conform["conform/:<br/>pure expression<br/>builders,<br/>zero I/O"]
    u["UNIFIED_TRIP_SCHEMA:<br/>frozen, 16 cols<br/>service · trip_id ·<br/>pickup_ts · dropoff_ts<br/>pu_location_id ·<br/>do_location_id ·<br/>trip_miles · trip_seconds<br/>base_fare · tips · tolls<br/>surcharges ·<br/>cbd_congestion_fee<br/>total_amount · driver_pay*<br/>passenger_count*"]
    y --> conform
    g --> conform
    f --> conform
    conform --> u
    u --> stg["staging: stg_trips;<br/>ERROR rows QUARANTINED,<br/>not deleted"]
    stg --> inter["intermediate:<br/>int_trips_enriched ·<br/>int_trip_economics"]
    inter --> marts["marts: fct_trip ·<br/>dim_zone · dim_date<br/>zone_hour_demand ·<br/>od_matrix<br/>congestion_pricing_impact<br/>service_mix ·<br/>driver_economics"]
    note1["cbd_congestion_fee<br/>appears 2025-01+ only<br/>union_by_name=true<br/>MANDATORY across<br/>2024/2025"]
    note2["* null-by-construction:<br/>driver_pay null for<br/>yellow/green<br/>passenger_count null<br/>for fhvhv"]
    note1 -.-> conform
    note2 -.-> u
```

A reviewer should see **in one image** exactly what problem the conform layer solves: which columns are renamed, which are dropped and why, and which are null by construction rather than merely missing. The two note nodes carry the facts that are easiest to get wrong — that `cbd_congestion_fee` postdates 2025-01, and that a NULL in `driver_pay` means "this service publishes no such column" and not "zero".

## D4 — Data-quality gate flow

[`dq-gate-flow.mmd`](diagrams/dq-gate-flow.mmd) · [`dq-gate-flow.svg`](diagrams/dq-gate-flow.svg)

```mermaid
%%{init: {'htmlLabels': false, 'fontFamily': 'arial, helvetica, sans-serif', 'flowchart': {'htmlLabels': false, 'padding': 16, 'nodeSpacing': 60, 'rankSpacing': 70, 'useMaxWidth': true}}}%%
flowchart TB
    s[("silver partition")] --> fan["14-rule evaluation<br/>dq/rules.py:<br/>pure predicates,<br/>one scan"]
    fan --> sev{"severity?"}
    sev -->|WARN| rec[("gold.fct_data_quality<br/>rule × service ×<br/>partition<br/>fail_rate · run_id ·<br/>git_sha")]
    rec --> cont["build continues"]
    sev -->|ERROR| q[("gold.quarantine_trip<br/>routed, NEVER deleted")]
    q --> mark["partition marked failed"]
    mark --> thr{"partition fail_rate<br/>above<br/>cfg/dq_rules.yaml<br/>threshold?"}
    thr -->|yes| halt["BUILD HALTS"]
    thr -->|no| cont
    inv{{"accounting invariant,<br/>asserted in tests:<br/>count fct_trip +<br/>count quarantine_trip ==<br/>count silver"}}
    q --- inv
    rec --> trend["trend figures ·<br/>make figures"]
    rec --> checks["Dagster<br/>asset_check surface"]
```

The invariant node is what stops a builder from quietly deleting inconvenient rows. It is the reason DQ results are a **queryable fact table** rather than log output: a log tells you a check ran, a fact table lets you ask what the rate was in 2025-03 and whether it moved.

## D5 — Partition pruning, and why A1 returned NULL

[`partition-pruning.mmd`](diagrams/partition-pruning.mmd) · [`partition-pruning.svg`](diagrams/partition-pruning.svg)

```mermaid
%%{init: {'htmlLabels': false, 'fontFamily': 'arial, helvetica, sans-serif', 'flowchart': {'htmlLabels': false, 'padding': 16, 'nodeSpacing': 60, 'rankSpacing': 70, 'useMaxWidth': true}}}%%
flowchart TD
    pred["WHERE service='fhvhv'<br/>AND year=2025<br/>AND month=06"]
    subgraph lake[" "]
        direction TB
        f1["service=yellow/<br/>year=2025/<br/>month=06"]:::pruned
        f2["service=green/<br/>year=2025/<br/>month=06"]:::pruned
        f3["service=fhvhv/<br/>year=2025/<br/>month=06"]:::kept
    end
    pred --> f3
    f3 --> rg["inside the surviving<br/>file:<br/>row-group min/max on<br/>pickup_ts"]
    rg --> out["files scanned: 1 of 3<br/>MEASURED delta: -3.4 ms<br/>95% CI -4.4 to -2.4 ms<br/>verdict: WIN"]
    note["silver partitions<br/>Ablation A1 measured a<br/>WIN at this scope.<br/>The value of pruning<br/>remains a function of<br/>partition count:<br/>at SCOPE=full the same<br/>predicate would prune<br/>159 files to 1,<br/>but that scope has<br/>not been run."]
    out -.-> note
    classDef pruned fill:#eeeeee,stroke:#bbbbbb,color:#999999
    classDef kept stroke-width:3px
```

This diagram is what makes the Table 3 A1 row legible. Pruning three files down to
one measured a WIN: the median delta was -3.4 ms with a 95% CI of -4.4 to -2.4 ms.
The value of partitioning remains a function of partition count; the 159-file full
scope has not been run.

## D6 — Benchmark protocol

[`benchmark-protocol.mmd`](diagrams/benchmark-protocol.mmd) · [`benchmark-protocol.svg`](diagrams/benchmark-protocol.svg)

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

Publishing your own confounders inside the diagram is the cheapest credibility signal in the repository. The two `Note` blocks are the load-bearing part: they state that "cold" means a cold connection with a warm OS page cache, and they name the four things the harness does not control.

## What is deliberately not here

**No C4 container diagram.** D1 replaces it: the containers in this system are a CLI
process, a dbt process and a Streamlit process, and drawing three boxes labelled
"process" would say less than showing which of them may touch the network.

**No ERD.** D3 replaces it. The entities here are Parquet layers, not tables, and the
interesting relationships are between *schemas over time* rather than between rows.
The lower half of D3 is the pipeline DAG; the full model-level lineage graph is
generated by dbt itself and served with `make dbt-docs` on port 9261.
