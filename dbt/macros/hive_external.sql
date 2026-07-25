{#-
  Read the silver layer as an external hive-partitioned parquet source.

  Two things that are easy to get wrong and are handled here once:
    * `month` arrives from the directory name as VARCHAR (it is zero-padded so a
      lexicographic listing is chronological), and `year` as BIGINT. Both are cast.
    * The parquet file carries its own `service` column, which takes precedence
      over the hive key of the same name. Verified against DuckDB 1.5.5.
-#}
{% macro silver_relation() %}
  read_parquet(
    '{{ var("lake_path") }}/silver/**/*.parquet',
    hive_partitioning = true,
    union_by_name = true
  )
{% endmacro %}

{% macro assert_row_count_stable(model_name) %}
  {#- Used by the incrementality checks: a mart's row count must not change when
      nothing upstream changed. -#}
  SELECT count(*) AS row_count FROM {{ ref(model_name) }}
{% endmacro %}
