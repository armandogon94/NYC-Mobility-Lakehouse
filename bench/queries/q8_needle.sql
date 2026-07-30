-- Q8 needle in a haystack: a highly selective predicate returning a handful of
-- rows. This is the query row-group min/max statistics exist for, and the one
-- ablation A3 (row-group size) is expected to move if it moves anything at all.
SELECT trip_id, service, pickup_ts, pu_location_id, do_location_id, total_amount
FROM {{backend_ref}}
WHERE total_amount > 5000
  AND trip_miles BETWEEN 0.1 AND 2.0
ORDER BY total_amount DESC, trip_id
LIMIT 20
