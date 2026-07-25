-- Q5 dimension join: trips joined to the 265-row zone dimension, rolled up by
-- borough. A small broadcast-style join on top of a large scan.
SELECT
    z.borough,
    count(*)          AS trips,
    sum(t.total_amount) AS revenue,
    avg(t.trip_miles) AS avg_miles
FROM {{backend_ref}} t
LEFT JOIN gold.dim_zone z ON z.location_id = t.pu_location_id
GROUP BY 1
ORDER BY trips DESC
