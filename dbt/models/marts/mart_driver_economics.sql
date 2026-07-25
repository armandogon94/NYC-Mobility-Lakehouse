{{ config(materialized = 'table', tags = ['mart']) }}

-- Business question 3: what share of an fhvhv passenger fare reaches the driver?
--
-- fhvhv only, on purpose. yellow and green publish no driver_pay column at all,
-- so a row for them here would be a fabricated zero rather than a measurement.
-- DQ rule 14 (null_by_construction_contract) asserts that the conform layer never
-- invents that value, and this WHERE clause is the read-side half of the same
-- discipline.

SELECT
    service,
    year,
    month,
    pu_borough,
    count(*)                        AS trips,
    sum(total_amount)               AS passenger_revenue,
    sum(driver_pay)                 AS driver_payout,
    sum(driver_pay) / nullif(sum(total_amount), 0) AS driver_pay_share,
    avg(driver_pay_share)           AS avg_trip_driver_pay_share,
    median(driver_pay_share)        AS median_trip_driver_pay_share,
    avg(fare_per_mile)              AS avg_fare_per_mile,
    avg(avg_mph)                    AS avg_mph
FROM {{ ref('int_trip_economics') }}
WHERE service = 'fhvhv' AND driver_pay IS NOT NULL
GROUP BY 1, 2, 3, 4
