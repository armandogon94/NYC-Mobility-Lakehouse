-- Q10 narrow projection: identical aggregate shape to Q9, but only 2 of the 16
-- columns are referenced. Parquet is columnar, so the engine should read a small
-- fraction of the bytes. Whether wall time follows is the actual question.
SELECT
    count(*)          AS trips,
    sum(total_amount) AS c1
FROM {{backend_ref}}
