-- Q7 origin-destination flows for one borough pair.
-- A selective two-sided predicate through the dimension, which is the shape that
-- benefits most from a late-materialised join.
SELECT
    t.pu_location_id,
    t.do_location_id,
    count(*)            AS trips,
    sum(CAST(t.trip_miles AS DECIMAL(18, 6)))
      / nullif(count(t.trip_miles), 0) AS avg_miles,
    sum(CAST(t.total_amount AS DECIMAL(18, 6)))
      / nullif(count(t.total_amount), 0) AS avg_fare
FROM {{backend_ref}} t
JOIN gold.dim_zone pu ON pu.location_id = t.pu_location_id
JOIN gold.dim_zone dz ON dz.location_id = t.do_location_id
WHERE pu.borough = 'Manhattan' AND dz.borough = 'Brooklyn'
GROUP BY 1, 2
