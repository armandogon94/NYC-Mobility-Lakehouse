{{ config(materialized = 'table', tags = ['mart']) }}

-- Business question 1c: yellow vs green vs fhvhv share, month by month.
WITH by_month AS (
    SELECT
        service,
        year,
        month,
        count(*)          AS trips,
        sum(total_amount) AS revenue,
        avg(total_amount) AS avg_fare,
        sum(trip_miles)   AS total_miles
    FROM {{ ref('int_trips_enriched') }}
    GROUP BY 1, 2, 3
)

SELECT
    *,
    trips   * 1.0 / sum(trips)   OVER (PARTITION BY year, month) AS trip_share,
    revenue * 1.0 / nullif(sum(revenue) OVER (PARTITION BY year, month), 0) AS revenue_share
FROM by_month
