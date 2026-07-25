# Data notice

The MIT licence in [`LICENSE`](LICENSE) covers this repository's code and
documentation, not the datasets it reads or the data files it commits.

## Publisher and terms

The publisher is the NYC Taxi & Limousine Commission (TLC), an agency of the
City of New York.

The controlling instruments for NYC open data are **NYC Administrative Code
§ 23-502** (the Open Data Law) and the NYC Open Data Terms of Use. This
repository's reading of those terms is that the datasets are published for
public use, and that the City may require republishers to identify the source,
the version or retrieval date, and any modifications made.

The statutory citation and terms above were not re-fetched when this file was written; confirm them against the current NYC Open Data terms before relying on them commercially.

## Committed trip-record sample

Retrieval/access date recorded in `data/sample/MANIFEST.json`: **2026-07-25**.

| Source partition | Source URL | Rows | Bytes | SHA-256 |
|---|---|---:|---:|---|
| `yellow/2025-06` | <https://d37ci6vzurychx.cloudfront.net/trip-data/yellow_tripdata_2025-06.parquet> | 1,000 | 27,356 | `3cf20932a04140e88a7da7e0a942c76b043a94e15eacd2c7e0ea94ec903f2c63` |
| `green/2025-06` | <https://d37ci6vzurychx.cloudfront.net/trip-data/green_tripdata_2025-06.parquet> | 1,000 | 26,909 | `ee4f393119ee6b5d42cc692fbf18327833f5c3998817b1f93383cc62833483f7` |
| `fhvhv/2025-06` | <https://d37ci6vzurychx.cloudfront.net/trip-data/fhvhv_tripdata_2025-06.parquet> | 1,000 | 44,194 | `6b47249200d6868603f6fc70a9ff04f62bba2678d9fa7ae52b9bad49c3855eac` |

These three files contain 3,000 rows and 98,459 bytes in total. They are derived
by `scripts/make_sample.py` from the already-landed bronze partitions. For each
service, rows matching that script's dirty-row predicates are selected first,
then clean rows fill the file to 1,000 rows. The dropped lineage columns are
`_source_file`, `_ingested_at`, and `_source_etag`.

## Committed taxi-zone seed

`dbt/seeds/taxi_zones.csv` contains 265 data rows from TLC's
<https://d37ci6vzurychx.cloudfront.net/misc/taxi_zone_lookup.csv>. The committed
file is 12,331 bytes with SHA-256
`1a99e105092230f8620f301edcca7f80d3080642ff404d28ed957d3fa222c8ed`.
`ingestion/zones.py` writes the checksum-pinned response bytes to the seed path;
it does not transform the rows.

## Data not redistributed

The derived lake under `data/lake/` is gitignored and never redistributed. That
includes bronze, silver, and gold Parquet, the DuckDB catalogue, benchmark
copies, and dbt backup relations.
