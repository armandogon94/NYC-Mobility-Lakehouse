{{ config(materialized = 'table', tags = ['mart', 'dimension']) }}

-- 265 rows. Small enough to be a table, stable enough never to be incremental.
SELECT
    location_id,
    borough,
    zone_name,
    service_zone,
    is_manhattan,
    is_airport,
    is_unknown_zone
FROM {{ ref('stg_zones') }}
