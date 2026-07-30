{{ config(materialized = 'table', tags = ['mart']) }}

-- Business question 1: where and when is demand, by zone and hour?
SELECT
    pu_location_id,
    pu_borough,
    pu_zone,
    service,
    year,
    month,
    hour_of_week,
    pickup_hour,
    pickup_dow,
    count(*)                            AS trips,
    sum(total_amount)                   AS revenue,
    avg(total_amount)                   AS avg_fare,
    avg(trip_miles)                     AS avg_miles,
    avg(trip_seconds) / 60.0            AS avg_minutes,
    median(total_amount)                AS median_fare
FROM {{ ref('int_trips_enriched') }}
WHERE pickup_ts IS NOT NULL
GROUP BY 1, 2, 3, 4, 5, 6, 7, 8, 9
