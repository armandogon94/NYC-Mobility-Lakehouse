{{ config(materialized = 'view', tags = ['intermediate']) }}

-- Per-trip unit economics. Every ratio guards its denominator explicitly with
-- nullif(): a silent division by zero would surface as inf and poison an average
-- without anyone noticing which trip caused it.

SELECT
    trip_id,
    service,
    year,
    month,
    pickup_ts,
    pu_location_id,
    pu_borough,
    do_borough,
    trip_miles,
    trip_seconds,
    total_amount,
    driver_pay,

    total_amount / nullif(trip_miles, 0)              AS fare_per_mile,
    total_amount / nullif(trip_seconds / 60.0, 0)     AS fare_per_minute,
    tips / nullif(base_fare, 0)                       AS tip_rate,

    -- Business question 3: what share of an fhvhv passenger fare reaches the
    -- driver? NULL for yellow/green by construction — they publish no driver_pay,
    -- and inventing a 0 here would drag the published share towards zero.
    driver_pay / nullif(total_amount, 0)              AS driver_pay_share,

    trip_miles / nullif(trip_seconds / 3600.0, 0)     AS avg_mph
FROM {{ ref('int_trips_enriched') }}
