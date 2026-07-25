{{ config(materialized = 'view', tags = ['intermediate']) }}

-- Trips joined to their pickup and dropoff zones, plus the derived attributes
-- every mart needs. Defined ONCE here rather than copy-pasted into each mart —
-- a reference repo in this portfolio pastes one score formula into four dashboard
-- tabs, and they have since drifted apart.

WITH trips AS (
    SELECT * FROM {{ ref('stg_trips') }}
),

zones AS (
    SELECT * FROM {{ ref('stg_zones') }}
)

SELECT
    t.*,
    pu.borough        AS pu_borough,
    pu.zone_name      AS pu_zone,
    pu.service_zone   AS pu_service_zone,
    pu.is_manhattan   AS pu_is_manhattan,
    pu.is_airport     AS pu_is_airport,
    do_.borough       AS do_borough,
    do_.zone_name     AS do_zone,
    do_.is_manhattan  AS do_is_manhattan,
    do_.is_airport    AS do_is_airport,

    -- The CBD congestion charge applies to trips ENTERING the Manhattan central
    -- business district. The zone dimension has no sub-60th-Street flag, so a
    -- nonzero fee is used as the observable signal and the limitation is stated
    -- in reports/RESULTS.md rather than hidden in a comment.
    coalesce(t.cbd_congestion_fee, 0) > 0        AS charged_cbd_fee,
    t.pickup_ts >= DATE '{{ var("cbd_effective_date") }}' AS is_post_cbd,

    date_trunc('day', t.pickup_ts)               AS pickup_date,
    extract('hour' FROM t.pickup_ts)             AS pickup_hour,
    extract('dow' FROM t.pickup_ts)              AS pickup_dow,
    extract('dow' FROM t.pickup_ts) * 24
      + extract('hour' FROM t.pickup_ts)         AS hour_of_week
FROM trips t
LEFT JOIN zones pu  ON pu.location_id  = t.pu_location_id
LEFT JOIN zones do_ ON do_.location_id = t.do_location_id
