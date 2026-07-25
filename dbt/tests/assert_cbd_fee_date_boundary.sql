-- Singular test: no trip picked up before the CBD congestion charge existed may
-- carry a nonzero CBD fee. This is DQ rule 11 restated at the mart boundary, so
-- the contract holds even if someone materialises fct_trip by another route.

SELECT trip_id, service, pickup_ts, cbd_congestion_fee
FROM {{ ref('fct_trip') }}
WHERE coalesce(cbd_congestion_fee, 0) > 0
  AND pickup_ts < DATE '{{ var("cbd_effective_date") }}'
