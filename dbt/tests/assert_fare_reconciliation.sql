-- Singular test: for yellow and green, the published components must reconcile to
-- the published total within two cents, for at least 55% of rows.
--
-- The bound is 55% rather than 100% because the TLC feed measurably does NOT
-- reconcile: the smoke-scope measurement is a 37.2955% failure rate. The test
-- exists to catch a REGRESSION in the conform arithmetic (which would push the
-- rate far higher), not to assert something about the city that is false.
-- Publishing the real rate is the finding; this test protects it.

WITH checked AS (
    SELECT
        count(*) AS rows_total,
        count(*) FILTER (
            WHERE abs(
                coalesce(base_fare, 0) + coalesce(tips, 0) + coalesce(tolls, 0)
                + coalesce(surcharges, 0) + coalesce(cbd_congestion_fee, 0)
                - total_amount
            ) <= 0.02
        ) AS rows_ok
    FROM {{ ref('fct_trip') }}
    WHERE service IN ('yellow', 'green')
)

SELECT rows_total, rows_ok
FROM checked
WHERE rows_total > 0 AND rows_ok * 1.0 / rows_total < 0.55
