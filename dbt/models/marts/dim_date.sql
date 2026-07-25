{{ config(materialized = 'table', tags = ['mart', 'dimension']) }}

-- Generated from the trips actually present, not from a hardcoded calendar: a
-- date dimension that spans years the lake does not contain invites joins that
-- silently produce empty rows.

WITH bounds AS (
    SELECT min(date_trunc('day', pickup_ts)) AS d0,
           max(date_trunc('day', pickup_ts)) AS d1
    FROM {{ ref('stg_trips') }}
    WHERE pickup_ts IS NOT NULL
),

days AS (
    SELECT unnest(generate_series(d0, d1, INTERVAL 1 DAY)) AS date_day
    FROM bounds
)

SELECT
    CAST(date_day AS DATE)                       AS date_day,
    extract('year'  FROM date_day)               AS year,
    extract('month' FROM date_day)               AS month,
    extract('day'   FROM date_day)               AS day_of_month,
    extract('dow'   FROM date_day)               AS day_of_week,
    extract('dow' FROM date_day) IN (0, 6)       AS is_weekend,
    date_day >= DATE '{{ var("cbd_effective_date") }}' AS is_post_cbd
FROM days
