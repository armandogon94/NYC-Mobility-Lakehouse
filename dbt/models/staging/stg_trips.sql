{{
  config(
    materialized = 'view',
    tags = ['staging']
  )
}}

-- Staging over the silver lake.
--
-- Rows failing an ERROR-severity DQ rule are QUARANTINED, not deleted: they are
-- excluded here and materialised in gold.quarantine_trip by 03_data_quality.py.
-- The predicate below is the GENERATED macro dq_error_predicate(), written from
-- dq/rules.py, so the boundary used by the marts and the boundary used by the DQ
-- fact table cannot drift apart.
--
-- The accounting invariant that makes this honest:
--     count(stg_trips) + count(gold.quarantine_trip) == count(silver)
-- asserted in tests/dq/test_engine.py and by the singular test
-- tests/assert_quarantine_accounting.sql.

WITH silver_source AS (

    SELECT
        service,
        trip_id,
        pickup_ts,
        dropoff_ts,
        pu_location_id,
        do_location_id,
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
        CAST(year AS INTEGER) AS year,
        CAST(month AS INTEGER) AS month
    FROM {{ silver_relation() }}

),

silver AS (

    SELECT
        *,
        count(*) OVER (PARTITION BY service, year, month, trip_id)
            AS _trip_id_group_size
    FROM silver_source

)

SELECT * EXCLUDE (_trip_id_group_size)
FROM silver
WHERE {{ dq_error_predicate() }}
