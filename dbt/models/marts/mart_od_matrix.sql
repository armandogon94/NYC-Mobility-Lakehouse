{{ config(materialized = 'table', tags = ['mart']) }}

-- Business question 1b: origin -> destination flows, bucketed by time of day.
SELECT
    pu_location_id,
    do_location_id,
    pu_borough,
    do_borough,
    service,
    CASE
        WHEN pickup_hour BETWEEN 6  AND 9  THEN 'am_peak'
        WHEN pickup_hour BETWEEN 10 AND 15 THEN 'midday'
        WHEN pickup_hour BETWEEN 16 AND 19 THEN 'pm_peak'
        WHEN pickup_hour BETWEEN 20 AND 23 THEN 'evening'
        ELSE 'overnight'
    END                                 AS hour_bucket,
    count(*)                            AS trips,
    sum(total_amount)                   AS revenue,
    avg(trip_miles)                     AS avg_miles,
    avg(trip_seconds) / 60.0            AS avg_minutes
FROM {{ ref('int_trips_enriched') }}
WHERE pickup_ts IS NOT NULL
GROUP BY 1, 2, 3, 4, 5, 6
