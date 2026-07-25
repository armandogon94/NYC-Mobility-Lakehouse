-- Q9 wide projection: the SAME aggregate shape as Q10 but touching all 13 numeric
-- columns. Q9/Q10 exist as a MATCHED PAIR for ablation A5: comparing two
-- differently-shaped queries (a scan-aggregate against a high-cardinality group-by)
-- measures the group-by, not the projection. That mistake was made first, produced
-- a REGRESSION verdict, and is written up in reports/RESULTS.md.
SELECT
    count(*)              AS trips,
    sum(total_amount)     AS c1,
    sum(trip_miles)       AS c2,
    sum(trip_seconds)     AS c3,
    sum(base_fare)        AS c4,
    sum(tips)             AS c5,
    sum(tolls)            AS c6,
    sum(surcharges)       AS c7,
    sum(cbd_congestion_fee) AS c8,
    sum(driver_pay)       AS c9,
    sum(passenger_count)  AS c10,
    sum(pu_location_id)   AS c11,
    sum(do_location_id)   AS c12
FROM {{backend_ref}}
