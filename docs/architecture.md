# Architecture

Six diagrams, each with **one sentence naming the design decision it encodes**. A
diagram with no rationale is decoration.

Every diagram below is authored as `docs/diagrams/<name>.mmd`; the same source is
embedded inline so GitHub renders it. `scripts/export_diagrams.sh` is the committed
SVG regenerator, and `make diagrams-check` verifies rendered label containment.
The prior SVGs were removed because they were stale after this audit. SVG export is
not measured for this revision because the audit sandbox blocked Mermaid CLI from
launching Chrome. Publishing no SVG is preferable to publishing one whose labels
contradict its authoritative source.

Measured values remain in generated report tables rather than being copied into these
manually maintained diagrams.

## D1: System architecture

[`system-architecture.mmd`](diagrams/system-architecture.mmd)

```mermaid
%%{init: {'htmlLabels': false, 'fontFamily': 'arial, helvetica, sans-serif', 'flowchart': {'htmlLabels': false, 'padding': 16, 'nodeSpacing': 60, 'rankSpacing': 70, 'useMaxWidth': true}}}%%
flowchart TD
    src[("CloudFront remote<br/>Parquet<br/>explicit URLs from<br/>validated scope config")]

    subgraph write[" "]
        policy["write path: owns the network<br/>rate-shaped probes ·<br/>bounded files per run"]
        ing["ingestion/<br/>urls · probe ·<br/>landing · retry"]
        bronze[("bronze/<br/>hive<br/>service=/<br/>year=/<br/>month=<br/>scope-filtered")]
        silver[("silver/<br/>UNIFIED_TRIP_SCHEMA<br/>scope-filtered")]
    end

    subgraph ctrl["control plane"]
        man[("meta._ingest_manifest<br/>etag · state · rows_landed")]
        condition["terminal state +<br/>parquet present => skip<br/>etag change or<br/>missing parquet =><br/>re-land"]
    end

    subgraph read[" "]
        dbtx["read path: gold only, read-only conn<br/>dbt<br/>staging →<br/>intermediate →<br/>marts"]
        gold[("gold/<br/>marts +<br/>fct_data_quality<br/>fct_trip")]
        dash["dashboard/ ·<br/>Streamlit"]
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

## D2: Ingest state machine

[`ingest-state-machine.mmd`](diagrams/ingest-state-machine.mmd)

```mermaid
%%{init: {'htmlLabels': false, 'fontFamily': 'arial, helvetica, sans-serif'}}%%
stateDiagram-v2
    [*] --> DISCOVERED : probe.py HEAD<br/>succeeds
    [*] --> FAILED : first probe<br/>is rate-limited
    DISCOVERED --> CLAIMED : new partition
    CLAIMED --> LANDED : COPY TO .tmp<br/>then os.replace
    CLAIMED --> FAILED : HTTP failure<br/>(including CloudFront WAF)
    FAILED --> CLAIMED : retry with bounded<br/>backoff and attempt cap
    LANDED --> VERIFIED : row_count(bronze)<br/>== expected
    LANDED --> FAILED : row count mismatch
    VERIFIED --> SKIPPED_UNCHANGED : etag unchanged AND<br/>parquet present
    state "SKIPPED_UNCHANGED" as SKIPPED_UNCHANGED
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
        would prevent a resumable
        first attempt.
    end note
```

This is the visual answer to *"is your pipeline designed to be idempotent?"*: the
two edges into `SKIPPED_UNCHANGED` encode the no-change path, while both terminal
states re-enter `CLAIMED` if the parquet is missing or the etag changes. The
current upstream verification was not measured because HEAD requests were
unavailable in the audit environment. The `[*] --> FAILED` edge is not decorative:
a partition whose first probe is rate-limited has no prior state, so that failure
must still be recorded.

## D3: Medallion lineage and the schema-drift contract

[`medallion-lineage.mmd`](diagrams/medallion-lineage.mmd)

```mermaid
%%{init: {'htmlLabels': false, 'fontFamily': 'arial, helvetica, sans-serif', 'flowchart': {'htmlLabels': false, 'padding': 16, 'nodeSpacing': 60, 'rankSpacing': 70, 'useMaxWidth': true}}}%%
flowchart TB
    subgraph sources["three sources, three<br/>kinds of drift"]
        y["yellow<br/>tpep_pickup_datetime<br/>Airport_fee ·<br/>trip_distance ·<br/>total_amount"]
        g["green<br/>lpep_pickup_datetime<br/>ehail_fee + trip_type<br/>DROPPED, with a reason"]
        f["fhvhv<br/>pickup_datetime<br/>airport_fee lowercase! ·<br/>trip_miles<br/>base_passenger_fare ·<br/>driver_pay ·<br/>NO total_amount"]
    end
    conform["conform/:<br/>pure expression<br/>builders,<br/>zero I/O"]
    u["UNIFIED_TRIP_SCHEMA:<br/>frozen schema<br/>service · trip_id ·<br/>pickup_ts · dropoff_ts<br/>pu_location_id ·<br/>do_location_id ·<br/>trip_miles · trip_seconds<br/>base_fare · tips · tolls<br/>surcharges ·<br/>cbd_congestion_fee<br/>total_amount · driver_pay*<br/>passenger_count*"]
    y --> conform
    g --> conform
    f --> conform
    conform --> u
    u --> stg["staging:<br/>stg_trips:<br/>ERROR rows QUARANTINED,<br/>not deleted"]
    stg --> inter["intermediate:<br/>int_trips_enriched ·<br/>int_trip_economics"]
    inter --> marts["marts: fct_trip ·<br/>dim_zone · dim_date<br/>zone_hour_demand ·<br/>od_matrix<br/>congestion_pricing_impact<br/>service_mix ·<br/>driver_economics"]
    note1["cbd_congestion_fee<br/>appears only in later<br/>source vintages;<br/>union_by_name=true<br/>is mandatory"]
    note2["* null-by-construction:<br/>driver_pay null for<br/>yellow/green<br/>passenger_count null<br/>for fhvhv"]
    note1 -.-> conform
    note2 -.-> u
```

A reviewer should see **in one image** exactly what problem the conform layer
solves: which columns are renamed, which are dropped and why, and which are null
by construction rather than merely missing. The two note nodes carry the facts
that are easiest to get wrong: `cbd_congestion_fee` is absent from earlier source
vintages, and a NULL in `driver_pay` means "this service publishes no such column"
and not "zero".

## D4: Data-quality gate flow

[`dq-gate-flow.mmd`](diagrams/dq-gate-flow.mmd)

```mermaid
%%{init: {'htmlLabels': false, 'fontFamily': 'arial, helvetica, sans-serif', 'flowchart': {'htmlLabels': false, 'padding': 16, 'nodeSpacing': 60, 'rankSpacing': 70, 'useMaxWidth': true}}}%%
flowchart TB
    s[("silver<br/>partition")] --> fan["configured-rule evaluation<br/>dq/rules.py:<br/>pure predicates,<br/>one scan"]
    fan --> rec[("gold.fct_data_quality<br/>rule × service ×<br/>partition<br/>fail_rate · run_id ·<br/>git_sha")]
    rec --> cont["build continues"]
    fan -->|row fails any ERROR rule| q[("gold.quarantine_trip<br/>routed, NEVER deleted")]
    rec --> thr{"ERROR fail_rate<br/>above configured<br/>threshold?"}
    thr -->|yes| halt["BUILD HALTS<br/>unless measured with<br/>--no-gate"]
    thr -->|no| cont
    inv{{"accounting invariant,<br/>asserted in tests:<br/>count fct_trip +<br/>count quarantine_trip ==<br/>count silver"}}
    q --- inv
    rec --> trend["trend figures ·<br/>make figures"]
    rec --> checks["Dagster<br/>asset_check surface"]
```

The invariant node is what stops a builder from quietly deleting inconvenient rows. It is the reason DQ results are a **queryable fact table** rather than log output: a log tells you a check ran, a fact table lets you ask what the rate was in 2025-03 and whether it moved.

## D5: Partition pruning improved the measured query at the published scope

[`partition-pruning.mmd`](diagrams/partition-pruning.mmd)

```mermaid
%%{init: {'htmlLabels': false, 'fontFamily': 'arial, helvetica, sans-serif', 'flowchart': {'htmlLabels': false, 'padding': 16, 'nodeSpacing': 60, 'rankSpacing': 70, 'useMaxWidth': true}}}%%
flowchart TD
    pred["WHERE service and<br/>month match the<br/>selected scope"]
    subgraph lake[" "]
        direction TB
        f1["nonmatching service<br/>partition"]:::pruned
        f2["another nonmatching<br/>service partition"]:::pruned
        f3["matching service-month<br/>partition"]:::kept
    end
    pred --> f3
    f3 --> rg["inside the surviving<br/>file:<br/>row-group min/max on<br/>pickup_ts"]
    rg --> out["measured query improved<br/>at the published scope<br/>see generated Table 3<br/>for estimate and interval"]
    note["What this does not support:<br/>a full-scope result or a<br/>hardware-general claim.<br/>The configured full scope<br/>has not been run."]
    out -.-> note
    classDef pruned fill:#eeeeee,stroke:#bbbbbb,color:#999999
    classDef kept stroke-width:3px
```

This diagram makes the generated Table 3 A1 row legible without hand-copying its
estimate. What this does not support: a full-scope result or a hardware-general
pruning claim. The configured full scope has not been run.

## D6: Benchmark protocol

[`benchmark-protocol.mmd`](diagrams/benchmark-protocol.mmd)

```mermaid
%%{init: {'htmlLabels': false, 'fontFamily': 'arial, helvetica, sans-serif'}}%%
sequenceDiagram
    participant H as Harness
    participant P as Connection
    participant D as DuckDB
    participant C as OS cache
    participant J as JSONL
    H->>P: open cold connection
    Note over H,P: fresh connection per cold trial
    P->>D: execute configured warmups
    D-->>C: read pages
    D-->>P: discard warmup result
    Note over P,D: warmup results are discarded
    P->>D: run configured measured repeats
    D-->>P: wall_ms and rows_out
    P->>P: update cumulative process RSS
    Note over P: RUSAGE_SELF<br/>ru_maxrss
    P->>J: append to run-specific trial log
    H->>D: profile bytes_read separately
    J->>H: quantiles and bootstrap interval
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
