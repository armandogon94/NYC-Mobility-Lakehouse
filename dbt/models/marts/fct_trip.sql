{{
  config(
    materialized = 'incremental',
    unique_key = 'partition_key',
    incremental_strategy = 'delete+insert',
    tags = ['mart', 'fact']
  )
}}

-- depends_on: {{ ref('stg_trips') }}
--   ^ required: the only ref() to stg_trips sits inside an is_incremental() block,
--     so dbt cannot infer the edge and `dbt docs generate` fails on the lineage graph.
--
-- Grain: one row per trip.
--
-- Incremental strategy note, because the obvious choice is the wrong one here.
-- `merge` on trip_id would COLLAPSE genuine duplicate trip records, which would
-- (a) silently change the row count and (b) make DQ rule 13
-- (trip_id_unique_within_partition) unfalsifiable — the mart would repair the very
-- defect the rule exists to measure. `delete+insert` keyed on the PARTITION
-- replaces a month wholesale, preserves the row count exactly, and keeps the
-- accounting invariant
--     count(fct_trip) + count(quarantine_trip) == count(silver)
-- true by construction.
--
-- MEASURED, and the reason unique_key is one scalar column rather than the obvious
-- ['service','year','month'] list: with a COMPOSITE unique_key, dbt-duckdb emits
--     DELETE FROM fct_trip WHERE (service, year, month) IN (SELECT ... FROM batch)
-- and DuckDB 1.5.5 evaluates that row-wise tuple IN against a 24M-row batch. The
-- incremental step ran for over 15 minutes without completing at SCOPE=smoke.
-- Pre-computing a single VARCHAR partition_key turns the same delete into a
-- single-column mark join. Same semantics, same grain, same invariant.

SELECT
    trip_id,
    service,
    year,
    month,
    -- Scalar partition identity. See the note above: this exists for the
    -- incremental DELETE, not for analysis.
    service || '-' || year || '-' || lpad(CAST(month AS VARCHAR), 2, '0') AS partition_key,
    pickup_ts,
    dropoff_ts,
    pickup_date,
    pickup_hour,
    pickup_dow,
    hour_of_week,
    pu_location_id,
    do_location_id,
    pu_borough,
    do_borough,
    pu_is_airport,
    do_is_airport,
    trip_miles,
    trip_seconds,
    base_fare,
    tips,
    tolls,
    surcharges,
    cbd_congestion_fee,
    total_amount,
    driver_pay,
    passenger_count,
    charged_cbd_fee,
    is_post_cbd
FROM {{ ref('int_trips_enriched') }}

{% if is_incremental() %}
  -- No predicate here, deliberately. int_trips_enriched is derived FROM stg_trips,
  -- so any `WHERE (service, year, month) IN (SELECT ... FROM stg_trips)` filter is
  -- tautological — and measurably expensive: as a row-wise tuple IN over a 24M-row
  -- view it turned an 18 s build into a >12 minute one before being removed.
  --
  -- delete+insert keyed on (service, year, month) already gives exactly the
  -- behaviour wanted: dbt deletes the partitions present in this batch and
  -- reinserts them, so the row count is preserved and untouched months are not
  -- rewritten.
{% endif %}
