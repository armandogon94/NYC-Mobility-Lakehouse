-- ─────────────────────────────────────────────────────────────────────────────
-- Four schemas, four responsibilities. Executed by 00_bootstrap.py, idempotent.
--
--   meta    control plane. Ingest manifest and run log. NOT data.
--   bronze  byte-faithful landing + lineage columns. Never cleaned.
--   silver  UNIFIED_TRIP_SCHEMA across three drifting services.
--   gold    dbt marts, the data-quality fact table, and the quarantine.
--
-- The medallion layers exist as directories of Parquet on disk as well; these
-- schemas are the catalogue views over them plus the tables that genuinely need
-- transactional update (the manifest, the DQ fact table).
-- ─────────────────────────────────────────────────────────────────────────────
CREATE SCHEMA IF NOT EXISTS meta;
CREATE SCHEMA IF NOT EXISTS bronze;
CREATE SCHEMA IF NOT EXISTS silver;
CREATE SCHEMA IF NOT EXISTS gold;
