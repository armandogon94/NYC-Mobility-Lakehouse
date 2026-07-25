{{ config(materialized = 'view', tags = ['staging']) }}

-- The 265-row TLC zone dimension, renamed to the repo's snake_case convention.
-- Zones 264 and 265 are the city's documented "unknown" sentinels and are kept:
-- dropping them would silently discard every trip that ends somewhere the meter
-- could not resolve, which is exactly the kind of quiet deletion this repo argues
-- against.

SELECT
    CAST("LocationID" AS INTEGER)  AS location_id,
    "Borough"                      AS borough,
    "Zone"                         AS zone_name,
    service_zone,
    "Borough" = 'Manhattan'        AS is_manhattan,
    service_zone = 'Airports'      AS is_airport,
    "LocationID" IN (264, 265)     AS is_unknown_zone
FROM {{ ref('taxi_zones') }}
