-- ─────────────────────────────────────────────────────────────────────────────
-- meta._ingest_manifest — THE incrementality core.
--
-- Incrementality is *state*, not a flag. This table is the only authority on
-- what has landed: a resumed session reads it, not the filesystem and not the
-- agent's memory. One row per (service, year, month), upserted.
--
-- State machine (see docs/diagrams/ingest-state-machine.mmd):
--
--   DISCOVERED -> SKIPPED_UNCHANGED   etag matches the recorded etag
--   DISCOVERED -> CLAIMED             new partition, or etag changed upstream
--   CLAIMED    -> LANDED              COPY TO <path>.tmp then atomic os.replace
--   CLAIMED    -> FAILED              HTTP 403 (CloudFront WAF) or a read error
--   FAILED     -> CLAIMED             bounded retry, attempts < http_max_attempts
--   LANDED     -> VERIFIED            row_count(bronze) == count measured remotely
--   LANDED     -> FAILED              row count mismatch
--   VERIFIED   -> CLAIMED             etag changed upstream (city restatement)
--
-- `etag` is the incrementality primitive: unchanged etag means byte-identical
-- upstream, which is what makes a third consecutive run write ZERO rows.
-- ─────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS meta._ingest_manifest (
    service         VARCHAR   NOT NULL,
    year            INTEGER   NOT NULL,
    month           INTEGER   NOT NULL,
    url             VARCHAR   NOT NULL,
    etag            VARCHAR,
    content_length  BIGINT,
    state           VARCHAR   NOT NULL,
    rows_expected   BIGINT,
    rows_landed     BIGINT,
    bytes_written   BIGINT,
    attempts        INTEGER   NOT NULL DEFAULT 0,
    first_seen_at   TIMESTAMP NOT NULL,
    landed_at       TIMESTAMP,
    error           VARCHAR,
    run_id          VARCHAR,
    git_sha         VARCHAR,
    PRIMARY KEY (service, year, month)
);

-- meta._run_log — one row per stage invocation. Makes "when did this number
-- change, and which commit produced it" answerable with a query rather than
-- with git archaeology.
CREATE TABLE IF NOT EXISTS meta._run_log (
    run_id        VARCHAR   NOT NULL,
    stage         VARCHAR   NOT NULL,
    scope         VARCHAR   NOT NULL,
    git_sha       VARCHAR,
    started_at    TIMESTAMP NOT NULL,
    finished_at   TIMESTAMP,
    wall_seconds  DOUBLE,
    peak_rss_gb   DOUBLE,
    rows_written  BIGINT,
    partitions    INTEGER,
    status        VARCHAR,
    detail        VARCHAR
);
