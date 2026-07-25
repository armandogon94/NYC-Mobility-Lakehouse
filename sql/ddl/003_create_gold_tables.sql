-- ─────────────────────────────────────────────────────────────────────────────
-- gold.fct_data_quality — a FACT TABLE, not a log.
--
-- This is the difference between "I cleaned the data" (a claim) and "0.0041 % of
-- 2025-03 yellow rows carry a pickup timestamp outside the file's declared
-- month, here is the query, here is the trend" (evidence).
--
-- Grain: one row per (rule_id, service, year, month, run_id). Because the run_id
-- and git_sha are part of the row, fail rates are trendable across months AND
-- across code versions — a threshold change is visible in the data, not only in
-- the git history.
-- ─────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS gold.fct_data_quality (
    rule_id       VARCHAR   NOT NULL,
    service       VARCHAR   NOT NULL,
    year          INTEGER   NOT NULL,
    month         INTEGER   NOT NULL,
    rows_checked  BIGINT    NOT NULL,
    rows_failed   BIGINT    NOT NULL,
    fail_rate     DOUBLE    NOT NULL,
    severity      VARCHAR   NOT NULL,
    threshold     DOUBLE    NOT NULL,
    breached      BOOLEAN   NOT NULL,
    run_id        VARCHAR   NOT NULL,
    git_sha       VARCHAR,
    evaluated_at  TIMESTAMP NOT NULL
);

-- gold.quarantine_trip — rows that failed an ERROR-severity rule.
--
-- Routed here, NEVER deleted. The accounting invariant asserted in tests is
--     count(fct_trip) + count(quarantine_trip) == count(silver)
-- which is what stops a builder from quietly dropping inconvenient rows to make
-- a metric look better.
CREATE TABLE IF NOT EXISTS gold.quarantine_trip (
    trip_id             VARCHAR,
    service             VARCHAR NOT NULL,
    year                INTEGER NOT NULL,
    month               INTEGER NOT NULL,
    pickup_ts           TIMESTAMP,
    dropoff_ts          TIMESTAMP,
    pu_location_id      INTEGER,
    do_location_id      INTEGER,
    trip_miles          DOUBLE,
    trip_seconds        BIGINT,
    base_fare           DOUBLE,
    tips                DOUBLE,
    tolls               DOUBLE,
    surcharges          DOUBLE,
    cbd_congestion_fee  DOUBLE,
    total_amount        DOUBLE,
    driver_pay          DOUBLE,
    passenger_count     BIGINT,
    failed_rules        VARCHAR NOT NULL,
    run_id              VARCHAR NOT NULL,
    quarantined_at      TIMESTAMP NOT NULL
);
