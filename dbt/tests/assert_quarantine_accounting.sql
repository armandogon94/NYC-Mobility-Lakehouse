-- Return a row only when the scoped silver accounting invariant is violated.
-- dbt singular tests pass on an empty result set.

WITH silver_count AS (

    SELECT count(*) AS rows
    FROM {{ silver_relation() }}

),

clean_count AS (

    SELECT count(*) AS rows
    FROM {{ ref('fct_trip') }}

),

quarantine_count AS (

    SELECT count(*) AS rows
    FROM gold.quarantine_trip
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

SELECT
    silver_count.rows AS silver_rows,
    clean_count.rows AS clean_rows,
    quarantine_count.rows AS quarantine_rows
FROM silver_count, clean_count, quarantine_count
WHERE silver_count.rows != clean_count.rows + quarantine_count.rows
