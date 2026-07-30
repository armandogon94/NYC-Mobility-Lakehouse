-- Q1 full scan aggregate: count and total revenue over the whole scope.
-- No predicate, so partition pruning cannot help. This is the backend's raw
-- scan-and-aggregate throughput.
SELECT
    count(*) AS trips,
    sum(CAST(total_amount AS DECIMAL(18, 6))) AS revenue
FROM {{backend_ref}}
