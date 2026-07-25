{{ config(materialized = 'table', tags = ['mart', 'headline']) }}

-- Business question 2: what changed when the Manhattan CBD congestion charge took
-- effect on 2025-01-05?
--
-- THIS MART IS DESCRIPTIVE, NOT CAUSAL, AND THAT IS NOT A HEDGE.
-- There is no control group, no seasonality adjustment, and 2025 also carries
-- post-pandemic recovery, weather, and fare-schedule changes. A credible causal
-- estimate would need a comparison area or a synthetic control that this dataset
-- alone cannot supply. The `caveat` column below travels WITH the data so that a
-- consumer who reads only the mart, and never the README, still cannot mistake
-- these rows for an effect estimate.

SELECT
    service,
    year,
    month,
    is_post_cbd,
    charged_cbd_fee,
    pu_borough,
    count(*)                                   AS trips,
    sum(total_amount)                          AS revenue,
    avg(total_amount)                          AS avg_fare,
    avg(cbd_congestion_fee)                    AS avg_cbd_fee,
    sum(cbd_congestion_fee)                    AS cbd_fee_collected,
    avg(trip_miles)                            AS avg_miles,
    avg(trip_seconds) / 60.0                   AS avg_minutes,
    count(*) FILTER (WHERE charged_cbd_fee)    AS trips_charged_cbd,
    'descriptive pre/post difference; no control group, no seasonality adjustment; NOT a causal estimate'
                                               AS caveat
FROM {{ ref('int_trips_enriched') }}
WHERE pickup_ts IS NOT NULL
GROUP BY 1, 2, 3, 4, 5, 6
