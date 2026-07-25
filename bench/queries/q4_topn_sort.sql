-- Q4 top-N sort: the 50 highest-revenue pickup zones.
-- Aggregation followed by a small sort; tests whether the engine can keep the
-- top-N in a heap rather than sorting the whole grouped set.
SELECT pu_location_id, sum(total_amount) AS revenue, count(*) AS trips
FROM {{backend_ref}}
GROUP BY 1
ORDER BY revenue DESC
LIMIT 50
