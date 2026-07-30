-- Q9 wide projection: the SAME aggregate shape as Q10 but touching all 13 numeric
-- columns. Q9/Q10 exist as a MATCHED PAIR for ablation A5: comparing two
-- differently-shaped queries (a scan-aggregate against a high-cardinality group-by)
-- measures the group-by, not the projection. That mistake was made first, produced
-- a REGRESSION verdict, and is written up in reports/RESULTS.md.
SELECT
    count(*)              AS trips,
    sum(CAST(total_amount AS DECIMAL(18, 6))) AS c1,
    sum(CAST(trip_miles AS DECIMAL(18, 6))) AS c2,
    sum(CAST(trip_seconds AS DECIMAL(18, 6))) AS c3,
    sum(CAST(base_fare AS DECIMAL(18, 6))) AS c4,
    sum(CAST(tips AS DECIMAL(18, 6))) AS c5,
    sum(CAST(tolls AS DECIMAL(18, 6))) AS c6,
    sum(CAST(surcharges AS DECIMAL(18, 6))) AS c7,
    sum(CAST(cbd_congestion_fee AS DECIMAL(18, 6))) AS c8,
    sum(CAST(driver_pay AS DECIMAL(18, 6))) AS c9,
    sum(CAST(passenger_count AS DECIMAL(18, 6))) AS c10,
    sum(pu_location_id)   AS c11,
    sum(do_location_id)   AS c12
FROM {{backend_ref}}
