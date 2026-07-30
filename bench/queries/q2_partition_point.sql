-- Q2 partition point lookup: one service, one month.
-- The query partition pruning exists for. With hive keys DuckDB should read one
-- partition; with a flat layout it must open every file to find out.
SELECT
    count(*) AS trips,
    sum(CAST(total_amount AS DECIMAL(18, 6))) AS revenue
FROM {{backend_ref}}
WHERE service = 'fhvhv' AND year = 2025 AND month = 6
