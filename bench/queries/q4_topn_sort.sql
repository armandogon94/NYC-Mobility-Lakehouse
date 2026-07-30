-- Q4 top-N sort: the 50 highest-revenue pickup zones.
-- Aggregation followed by a small sort; tests whether the engine can keep the
-- top-N in a heap rather than sorting the whole grouped set.
SELECT
    pu_location_id,
    sum(CAST(total_amount AS DECIMAL(18, 6))) AS revenue,
    count(*) AS trips
FROM {{backend_ref}}
GROUP BY 1
ORDER BY revenue DESC
LIMIT 50
