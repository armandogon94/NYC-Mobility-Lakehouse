{#-
  Read the silver layer as an external hive-partitioned parquet source.

  Two things that are easy to get wrong and are handled here once:
    * `month` arrives from the directory name as VARCHAR (it is zero-padded so a
      lexicographic listing is chronological), and `year` as BIGINT. Both are cast.
    * The parquet file carries its own `service` column, which takes precedence
      over the hive key of the same name. Verified against DuckDB 1.5.5.
-#}
{% macro silver_relation() %}
  (
    SELECT *
    FROM read_parquet(
      '{{ var("lake_path") }}/silver/**/*.parquet',
      hive_partitioning = true,
      union_by_name = true
    )
    WHERE service IN (
      {%- for service in var("scope_services") -%}
        '{{ service }}'{% if not loop.last %}, {% endif %}
      {%- endfor -%}
    )
      AND (
        {%- for value in var("scope_months") -%}
          (
            CAST(year AS INTEGER) = {{ value[0:4] | int }}
            AND CAST(month AS INTEGER) = {{ value[5:7] | int }}
          ){% if not loop.last %} OR {% endif %}
        {%- endfor -%}
      )
  )
{% endmacro %}

{% macro assert_row_count_stable(model_name) %}
  {#- Used by the incrementality checks: a mart's row count must not change when
      nothing upstream changed. -#}
  SELECT count(*) AS row_count FROM {{ ref(model_name) }}
{% endmacro %}
