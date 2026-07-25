-- Q6 window function: 7-day trailing average trips per zone.
-- Requires a sort within partition, so it stresses the operator that spills first.
WITH daily AS (
    SELECT
        pu_location_id,
        CAST(date_trunc('day', pickup_ts) AS DATE) AS day,
        count(*) AS trips
    FROM {{backend_ref}}
    GROUP BY 1, 2
)
SELECT
    pu_location_id,
    day,
    trips,
    avg(trips) OVER (
        PARTITION BY pu_location_id ORDER BY day
        RANGE BETWEEN INTERVAL 6 DAY PRECEDING AND CURRENT ROW
    ) AS trailing_7d_avg
FROM daily
