-- Q3 high-cardinality group by: pickup zone x hour of week, up to 265 x 168.
-- Narrow projection (3 columns of 16), so this is where projection pushdown shows
-- up in the bytes-read column.
SELECT
    pu_location_id,
    CAST(extract('dow' FROM pickup_ts) * 24 + extract('hour' FROM pickup_ts) AS INTEGER)
      AS hour_of_week,
    count(*) AS trips
FROM {{backend_ref}}
GROUP BY 1, 2
