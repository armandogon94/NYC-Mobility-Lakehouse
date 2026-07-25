-- Q2 partition point lookup: one service, one month.
-- The query partition pruning exists for. With hive keys DuckDB should read one
-- partition; with a flat layout it must open every file to find out.
SELECT count(*) AS trips, sum(total_amount) AS revenue
FROM {{backend_ref}}
WHERE service = 'fhvhv' AND year = 2025 AND month = 6
