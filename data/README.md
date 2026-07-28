# Data

## Source and provenance

NYC TLC Trip Record Data: yellow taxi, green (boro) taxi, and high-volume for-hire
vehicles (Uber/Lyft). Published by a New York City government agency as **open public
data with no account, no data-use agreement, no API key and no click-through licence**,
served from a CloudFront asset host.

- Landing page, for citation only. Never scraped, it 403s non-browser user agents:
  <https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page>
- Trip files: `https://d37ci6vzurychx.cloudfront.net/trip-data/{service}_tripdata_{YYYY}-{MM}.parquet`
- Zone dimension: <https://d37ci6vzurychx.cloudfront.net/misc/taxi_zone_lookup.csv>
  12,331 bytes, sha256 `1a99e105092230f8620f301edcca7f80d3080642ff404d28ed957d3fa222c8ed`,
  asserted on every fetch by `ingestion/zones.py`

**Licence.** MIT covers the CODE ONLY. See [`DATA_NOTICE.md`](../DATA_NOTICE.md),
the `NOTE ON DATA` section of `LICENSE`, and
[ADR-0002](../docs/adr/0002-data-provenance-and-redistribution.md).

## What is committed, and what is not

Committed: **3,000 rows** (98,459 bytes, about 96 KiB) across 3 files, plus the
265-row zone dimension.

| File | Service | Rows | Dirty rows preserved | Bytes | sha256 (first 16) |
|---|---|---:|---:|---:|---|
| `fhvhv_sample.parquet` | fhvhv | 1,000 | 40 | 44,194 | `6b47249200d68686` |
| `green_sample.parquet` | green | 1,000 | 40 | 26,909 | `ee4f393119ee6b5d` |
| `yellow_sample.parquet` | yellow | 1,000 | 40 | 27,356 | `3cf20932a04140e8` |

**Not committed:** `data/lake/` in its entirety: no bronze, silver or gold Parquet, and
no `*.duckdb`. Regenerate it with `make all SCOPE=smoke`.

The dirty rows are preserved **on purpose**. A data-quality suite that has never been
shown a row it should reject is not a suite, and `SCOPE=ci` runs the full 14 rules
against these files offline. Regenerate with
`uv run python scripts/make_sample.py --rows 1000 --keep-dirty-rows 5`, which reads from
bronze rather than the network.

## Data dictionary: UNIFIED_TRIP_SCHEMA

The frozen 16-column silver spine. Order and types are part of the contract and are
asserted exactly by `tests/lakehouse/test_conform.py`.

| # | Column | Type | Nullable | Null by construction for | Meaning and units |
|---|---|---|---|---|---|
| 1 | `service` | VARCHAR | no | none | source service: yellow | green | fhvhv (DQ rule 12) |
| 2 | `trip_id` | VARCHAR | no | none | md5 of the natural key (service, pickup_ts, dropoff_ts, pu, do, miles, total). Deterministic across rebuilds; NOT a row number, so a duplicate is a real duplicate (DQ rule 13). Landing idempotency is enforced separately by the manifest-plus-file invariant below. |
| 3 | `pickup_ts` | TIMESTAMP | yes | none | trip start, local NYC wall clock exactly as published, never normalised to UTC, because the feed does not say which offset applied |
| 4 | `dropoff_ts` | TIMESTAMP | yes | none | trip end, same clock and same non-normalisation as pickup_ts |
| 5 | `pu_location_id` | INTEGER | yes | none | TLC pickup zone id, expected in 1-265 (DQ rule 7) |
| 6 | `do_location_id` | INTEGER | yes | none | TLC dropoff zone id, expected in 1-265 (DQ rule 8) |
| 7 | `trip_miles` | DOUBLE | yes | none | distance travelled, in statute miles as metered |
| 8 | `trip_seconds` | BIGINT | yes | none | duration in seconds: derived from the timestamps for yellow/green, taken from fhvhv's published trip_time, which is already in seconds |
| 9 | `base_fare` | DOUBLE | yes | none | metered or quoted fare in USD, before extras |
| 10 | `tips` | DOUBLE | yes | none | tip in USD; card tips only, cash tips are not captured upstream |
| 11 | `tolls` | DOUBLE | yes | none | bridge and tunnel tolls passed through, in USD |
| 12 | `surcharges` | DOUBLE | yes | none | sum of every non-CBD surcharge in USD: extra, mta_tax, improvement_surcharge, congestion_surcharge and the airport fee for yellow/green; bcf, sales_tax, congestion_surcharge and airport_fee for fhvhv |
| 13 | `cbd_congestion_fee` | DOUBLE | yes | none | Manhattan CBD congestion charge in USD, effective 2025-01-05. NULL for any file published before 2025 because the column does not exist there; this is drift axis 1 and the reason union_by_name=true is mandatory |
| 14 | `total_amount` | DOUBLE | yes | none | total charged in USD. Published directly by yellow/green; DERIVED for fhvhv, which has no total_amount column |
| 15 | `driver_pay` | DOUBLE | yes | yellow, green | driver payout in USD, published by fhvhv only and NULL by construction elsewhere |
| 16 | `passenger_count` | BIGINT | yes | fhvhv | passengers as entered by the driver; fhvhv does not publish it |

## The three drift axes, as measured

Column counts read from the live Parquet footers on 2026-07-25:

| File | Columns |
|---|---:|
| `yellow_tripdata_2023-06.parquet` | 19 |
| `yellow_tripdata_2025-06.parquet` | 20 |
| `green_tripdata_2025-06.parquet` | 21 |
| `fhvhv_tripdata_2025-06.parquet` | 25 |

1. **Column added over time.** `cbd_congestion_fee` exists in 2025+ files only; the
   Manhattan CBD congestion charge took effect 2025-01-05. `union_by_name=true` is
   mandatory on any read spanning the 2024/2025 boundary, and the column resolves to
   **NULL, never 0**, for earlier vintages; a 0 would assert "no fee was charged",
   which is a different and false claim.
2. **Case drift.** yellow/green publish `Airport_fee`; fhvhv publishes `airport_fee`.
3. **Naming and semantics.** `tpep_*` / `lpep_*` / bare timestamps; `trip_distance` vs
   `trip_miles`; `trip_time` (fhvhv, already seconds) vs timestamp arithmetic.

## Columns dropped, each with a reason

**yellow**: none dropped.

**green**: 2 dropped: `ehail_fee`, `trip_type`

> ehail_fee is null in 100% of observed rows and has no yellow/fhvhv analogue; trip_type (street-hail vs dispatch) is green-only and would be null for two of three services, which would make the unified spine lie about coverage. Both are recoverable from bronze, which is byte-faithful.

**fhvhv**: 10 dropped: `hvfhs_license_num`, `dispatching_base_num`, `originating_base_num`, `request_datetime`, `on_scene_datetime`, `shared_request_flag`, `shared_match_flag`, `access_a_ride_flag`, `wav_request_flag`, `wav_match_flag`

> Base/licence identifiers and the five boolean flags are fhvhv-only and have no yellow/green analogue; request_datetime and on_scene_datetime describe a dispatch lifecycle the street-hail services do not have. Keeping them would add ten columns that are null for two of three services. All ten survive in bronze unchanged.

All of them survive untouched in bronze, which is byte-faithful.

## Derived, not published: the fhvhv total

**fhvhv has no `total_amount` column.** Silver derives it as
`base_passenger_fare + tolls + bcf + sales_tax + congestion_surcharge + airport_fee +
tips + cbd_congestion_fee`. That is arithmetic over published components, not an
estimate, but it is a derivation, and DQ rule 5 (fare reconciliation) therefore
**excludes fhvhv**, where the rule would be tautological and would report a
meaningless perfect score.

## Measured scale

`make count SCOPE=dev`: 36 remote files, footer reads only,
211.5 s, peak RSS 0.07 GB:

| Service | Rows |
|---|---:|
| fhvhv | 243,589,684 |
| yellow | 48,722,602 |
| green | 591,375 |
| **total** | **292,903,661** |

Published numbers are pinned to the **etag set** recorded in `reports/scale.json`
(36 etags at this scope), not to a date. The city restates months;
when an etag moves, the manifest re-lands that partition. An unchanged etag skips
only when the manifest state is terminal (`VERIFIED` or `SKIPPED_UNCHANGED`) **and**
the expected bronze partition Parquet is present. If the manifest row outlives its
file, the partition is re-landed.

## Measured dirtiness

`make dq SCOPE=smoke`, 24,240,359 rows checked. Full scorecard in
[`reports/DATA-QUALITY.md`](../reports/DATA-QUALITY.md). The headline rates:

| Rule | Severity | Fail rate |
|---|---|---:|
| `fare_components_reconcile` | WARN | 37.2955% |
| `passenger_count_not_null` | WARN | 27.8279% |
| `total_amount_non_negative` | WARN | 1.7020% |
| `distance_positive_when_fare_positive` | WARN | 0.5513% |
| `trip_duration_within_bounds` | WARN | 0.2843% |
| `dropoff_after_pickup` | ERROR | 0.2842% |

And measured directly against the live feed by
`scripts/probe_ancient_timestamps.py`:

> Of 48,722,602 rows in the twelve yellow 2025 files,
> **29 (0.000060%) carry a pickup timestamp
> outside 2025**: 2007-12 (1), 2008-12 (1), 2009-01 (6), 2024-12 (21).

The city's own 2025 files contain trips dated 2007 and 2008. These rows are
**quarantined, never deleted**; see
[ADR-0004](../docs/adr/0004-medallion-boundaries-and-unified-schema.md).

## The 14 data-quality rules

| # | Rule | Severity | Services | Threshold | Origin |
|---|---|---|---|---:|---|
| 1 | `pickup_ts_in_file_month` | ERROR | yellow, green, fhvhv | 1.00% | spec-mandated |
| 2 | `dropoff_after_pickup` | ERROR | yellow, green, fhvhv | 2.50% | spec-mandated |
| 3 | `total_amount_non_negative` | WARN | yellow, green | 2.00% | spec-mandated |
| 4 | `distance_positive_when_fare_positive` | WARN | yellow, green, fhvhv | 5.00% | spec-mandated |
| 5 | `fare_components_reconcile` | WARN | yellow, green | 5.00% | spec-mandated |
| 6 | `passenger_count_not_null` | WARN | yellow, green | 10.00% | spec-mandated |
| 7 | `pu_location_id_in_zone_dim` | ERROR | yellow, green, fhvhv | 1.00% | brief-proposed |
| 8 | `do_location_id_in_zone_dim` | ERROR | yellow, green, fhvhv | 1.00% | brief-proposed |
| 9 | `trip_duration_within_bounds` | WARN | yellow, green, fhvhv | 2.00% | brief-proposed |
| 10 | `trip_miles_within_bounds` | WARN | yellow, green, fhvhv | 1.00% | brief-proposed |
| 11 | `cbd_fee_only_after_effective_date` | ERROR | yellow, green, fhvhv | 1.00% | brief-proposed |
| 12 | `service_value_in_enum` | ERROR | yellow, green, fhvhv | 0.00% | brief-proposed |
| 13 | `trip_id_unique_within_partition` | ERROR | yellow, green, fhvhv | 2.00% | brief-proposed |
| 14 | `null_by_construction_contract` | ERROR | yellow, green, fhvhv | 0.00% | brief-proposed |

The `dropoff_after_pickup` threshold moved from 1.0% to 2.5% in commit `0613c2c`
after 68,583 failures were observed in yellow 2025-06. This was a **post-hoc
adjustment**, not a threshold frozen before the backfill; the commit message
records the observed breakdown and rationale.
