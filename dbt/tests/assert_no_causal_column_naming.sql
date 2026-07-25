-- Singular test: the congestion mart must keep its caveat column populated on
-- every row. AC-12 forbids a causal overclaim, and the cheapest way to guarantee
-- the caveat survives a refactor is to make its absence fail the build.

SELECT service, year, month
FROM {{ ref('mart_congestion_pricing_impact') }}
WHERE caveat IS NULL OR length(caveat) < 20
